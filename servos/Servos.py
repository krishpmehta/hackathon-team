"""Servos.py - moves the owl's wings and neck for the current mood.

Listens on MQTT (see docs/architecture.md):
  robot/mood    "idle" | "happy" | "focused" | "angry"   (retained, on change)
  robot/target  {"x": -1..1} or null   x = where the person is, 0 = image centre, + = right

Each mood plays a one-time entry gesture, then loops its steady motion.
A new mood interrupts whatever is playing.

Or follows the face (--face): the eye daemon announces what the eyes show,
and face_mood() turns that into one of the four moods, so wings and neck
always match the eyes.

Run:
  python Servos.py --test          type moods by hand, no MQTT needed (laptop)
  python Servos.py --demo          plays every mood once, then exits
  python Servos.py                 normal mode: MQTT broker on localhost
  python Servos.py --face --port /dev/ttyACM0   (on the Pi) follow the eyes
  python Servos.py --port /dev/ttyACM0   (on the Pi)
"""
import argparse
import json
import os
import random
import signal
import socket
import threading
import time

from scservo_sdk import PortHandler, PacketHandler, GroupSyncWrite, COMM_SUCCESS

# ---------------------------------------------------------------- settings --
PORT = "COM7"             # laptop. On the Pi: /dev/ttyACM0
BAUD = 1000000
MQTT_HOST = "localhost"

LEFT_WING, NECK, RIGHT_WING = 2, 3, 4
RIGHT_WING_DIR = -1       # right wing is mirrored
NECK_DIR = +1             # flip to -1 if the head turns the wrong way when following

WING_MIN = 5              # deg, rest
WING_MAX = 26             # deg, full flap
NECK_LIMIT = 45           # deg each side of centre
FOCUSED_FLAP_MAX = 12     # deg, small flaps while focused
FOCUSED_NECK_LIMIT = 20   # deg, neck stays near centre while focused
FOCUSED_FLAPS = 6        # small flaps when focused starts, then the wings rest
CAMERA_HALF_FOV = 34.5    # deg, OAK-D Lite colour camera (69 deg wide)

SPEED_FAST = 3000         # steps/s
SPEED_NORMAL = 1600
SPEED_SLOW = 420          # idle look-around and neck following
FLAP_SPEED_HAPPY = 2900   # steps/s
FLAP_SPEED_FOCUSED = 650  # steps/s
ANGRY_RISE_ACC = 55       # low acc = speed visibly builds up linearly on the big angry flap
PAUSE = 0.8               # multiply all pauses between moves (lower = snappier)
ACC_FAST = 150          # acceleration register (x100 steps/s^2)
ACC_NORMAL = 50
ACC_SLOW = 20

MID = 2048
STEPS_PER_DEG = 4096 / 360
ADDR_TORQUE_ENABLE = 40
ADDR_ACC = 41             # acc(1) pos(2) time(2) speed(2)
MOODS = ("idle", "happy", "focused", "angry")
# ---------------------------------------------------------------------------


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


class Bus:
    """Talks to the Waveshare board. All moves in one call start together."""

    def __init__(self, port):
        self.port = PortHandler(port)
        if not self.port.openPort() or not self.port.setBaudRate(BAUD):
            raise SystemExit(f"Could not open {port}. Is the board plugged in and no other servo program running?")
        self.pkt = PacketHandler(0)
        self.sync = GroupSyncWrite(self.port, self.pkt, ADDR_ACC, 7)
        self.lock = threading.Lock()
        for sid in (LEFT_WING, NECK, RIGHT_WING):
            if self.pkt.ping(self.port, sid)[1] != COMM_SUCCESS:
                print(f"WARNING: servo ID {sid} not answering")
            self.pkt.write1ByteTxRx(self.port, sid, ADDR_TORQUE_ENABLE, 1)

    def write(self, positions, speed, acc):
        with self.lock:
            self.sync.clearParam()
            for sid, pos in positions.items():
                pos = int(clamp(pos, 0, 4095))
                self.sync.addParam(sid, [acc, pos & 0xFF, pos >> 8, 0, 0, speed & 0xFF, speed >> 8])
            self.sync.txPacket()

    def close(self):
        with self.lock:
            for sid in (LEFT_WING, NECK, RIGHT_WING):
                self.pkt.write1ByteTxRx(self.port, sid, ADDR_TORQUE_ENABLE, 0)
            self.port.closePort()


def wing_pos(deg):
    deg = clamp(deg, WING_MIN, WING_MAX)
    return {LEFT_WING: MID + deg * STEPS_PER_DEG,
            RIGHT_WING: MID + RIGHT_WING_DIR * deg * STEPS_PER_DEG}


def neck_pos(deg):
    return {NECK: MID + NECK_DIR * clamp(deg, -NECK_LIMIT, NECK_LIMIT) * STEPS_PER_DEG}


def travel_time(deg_from, deg_to, speed, acc=0):
    """Seconds a move takes. acc is the servo's acceleration register
    (x100 steps/s^2): speed ramps up and down linearly at that rate."""
    d = abs(deg_to - deg_from) * STEPS_PER_DEG
    a = acc * 100
    if a <= 0:
        return d / speed + 0.08
    ramp = speed * speed / a              # distance to speed up and slow down
    if d <= ramp:                         # never reaches top speed
        return 2 * (d / a) ** 0.5 + 0.08
    return speed / a + d / speed + 0.08


class Interrupted(Exception):
    pass


class MoodPlayer(threading.Thread):
    """Plays the entry gesture, then loops the steady motion of the current mood."""

    def __init__(self, bus):
        super().__init__(daemon=True)
        self.bus = bus
        self.mood = "idle"
        self.version = 0           # bumps on every mood change
        self.target_x = None       # -1..1 or None
        self.neck_deg = 0.0
        self.wing_deg = WING_MIN
        self.changed = threading.Event()
        self.running = True

    # -- inputs (called from MQTT or the keyboard) --
    def set_mood(self, mood):
        mood = mood.strip().lower()
        if mood not in MOODS:
            print(f"ignored unknown mood: {mood!r}")
            return
        if mood != self.mood:
            self.mood = mood
            self.version += 1
            self.changed.set()
            print(f"mood -> {mood}")

    def set_target(self, x):
        self.target_x = None if x is None else clamp(float(x), -1.0, 1.0)

    def stop(self):
        self.running = False
        self.version += 1
        self.changed.set()

    # -- helpers --
    def wait(self, seconds, version):
        """Sleep, but stop at once if the mood changes."""
        end = time.time() + seconds
        while time.time() < end:
            if version != self.version:
                raise Interrupted
            time.sleep(0.02)

    def wings(self, deg, speed, acc, version):
        self.bus.write(wing_pos(deg), speed, acc)
        start, self.wing_deg = self.wing_deg, deg   # the servo heads there even if interrupted
        self.wait(travel_time(start, deg, speed, acc), version)

    def neck(self, deg, speed, acc):
        self.neck_deg = clamp(deg, -NECK_LIMIT, NECK_LIMIT)
        self.bus.write(neck_pos(self.neck_deg), speed, acc)

    def rest(self):
        self.bus.write({**wing_pos(WING_MIN), **neck_pos(0)}, SPEED_SLOW * 2, ACC_NORMAL)
        self.wing_deg, self.neck_deg = WING_MIN, 0.0

    # -- moods --
    def angry(self, v):
        # 1. seething: two small quick twitches near rest
        for _ in range(2):
            self.wings(WING_MIN + 4, SPEED_FAST, ACC_FAST, v)
            self.wings(WING_MIN, SPEED_FAST, ACC_FAST, v)
        self.wait(0.15 * PAUSE, v)
        # 2. the big flap: speed builds up linearly all the way to the top
        self.wings(WING_MAX, SPEED_FAST, ANGRY_RISE_ACC, v)
        # 3. shudder at the top
        for _ in range(2):
            self.wings(WING_MAX - 4, SPEED_FAST, ACC_FAST, v)
            self.wings(WING_MAX, SPEED_FAST, ACC_FAST, v)
        self.wait(0.2 * PAUSE, v)
        # 4. slam down at full acceleration, then hold still
        self.wings(WING_MIN, SPEED_FAST, ACC_FAST, v)
        while True:
            self.wait(1.0, v)

    def happy(self, v):
        # three bouncy flaps, then hold still
        for _ in range(3):
            self.wings(WING_MAX, FLAP_SPEED_HAPPY, ACC_NORMAL * 2, v)
            self.wings(WING_MIN, FLAP_SPEED_HAPPY, ACC_NORMAL * 2, v)
        while True:
            self.wait(1.0, v)

    def focused(self, v):
        # a few small slow flaps, then wings rest; neck keeps gently following the target
        flap_up = True
        next_flap = 0.0
        moves_left = FOCUSED_FLAPS * 2      # each flap = up + down
        while True:
            now = time.time()
            if moves_left > 0 and now >= next_flap:
                moves_left -= 1
                deg = FOCUSED_FLAP_MAX if flap_up else WING_MIN
                self.bus.write(wing_pos(deg), FLAP_SPEED_FOCUSED, ACC_SLOW * 2)
                next_flap = now + travel_time(WING_MIN, FOCUSED_FLAP_MAX, FLAP_SPEED_FOCUSED) + 0.25 * PAUSE
                flap_up = not flap_up
            x = self.target_x
            if x is not None and abs(x) > 0.08:              # dead zone near centre
                step = clamp(x * CAMERA_HALF_FOV * 0.15, -2.0, 2.0)   # max 2 deg per tick
                new = clamp(self.neck_deg + step, -FOCUSED_NECK_LIMIT, FOCUSED_NECK_LIMIT)
                self.neck(new, SPEED_SLOW * 2, ACC_SLOW)
            self.wait(0.05, v)

    def idle(self, v):
        # wings rest, head slowly looks around
        self.wings(WING_MIN, SPEED_SLOW * 2, ACC_NORMAL, v)
        while True:
            self.neck(random.uniform(-30, 30), SPEED_SLOW, ACC_SLOW)
            self.wait(random.uniform(2.5, 4.5) * PAUSE, v)

    def run(self):
        self.rest()
        time.sleep(1.0)
        while self.running:
            v = self.version
            self.changed.clear()
            try:
                getattr(self, self.mood)(v)
            except Interrupted:
                pass


# ------------------------------------------------------------------ inputs --
def run_mqtt(player):
    import paho.mqtt.client as mqtt

    def on_connect(client, userdata, flags, rc, *args):
        print("MQTT connected")
        client.subscribe([("robot/mood", 0), ("robot/target", 0)])

    def on_message(client, userdata, msg):
        text = msg.payload.decode("utf-8", "replace").strip()
        try:
            if msg.topic == "robot/mood":
                player.set_mood(text.strip('"'))
            elif msg.topic == "robot/target":
                data = json.loads(text) if text else None
                player.set_target(None if data is None else data.get("x"))
        except (ValueError, AttributeError, TypeError):
            print(f"bad message on {msg.topic}: {text!r}")

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:          # paho-mqtt 1.x
        client = mqtt.Client()
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_HOST, 1883)
    client.loop_forever()


def run_keyboard(player):
    print("Type a mood (idle, happy, focused, angry), 'x 0.4' to set the target, 'x none', or 'q'.")
    while True:
        line = input("> ").strip().lower()
        if line in ("q", "quit", "exit"):
            return
        if line.startswith("x "):
            arg = line[2:].strip()
            try:
                player.set_target(None if arg == "none" else float(arg))
            except ValueError:
                print("x needs a number from -1 to 1, or 'none'")
        elif line:
            player.set_mood(line)


# Face situation (eyes/behavior.py mode) -> servo mood. The eyes decide; the servos follow.
FACE_MOODS = {
    "idle": "idle",
    "happy": "happy",          # pat: happy crescents
    "angry": "angry",          # phone glare
    "greet": "focused",        # someone arrived: the eyes widen, the neck turns to them
    "tracking": "focused",
    "listening": "focused",
    "thinking": "focused",
    "speaking": "focused",
}
REPLY_MOODS = {"happy": "happy", "annoyed": "angry",
               "curious": "focused", "sad": "focused", "neutral": "focused"}
DRIVE_MOODS = {"angry": "angry", "excited": "happy", "focused": "focused"}
FACE_STALE_S = 2.0         # no word from the eyes this long -> idle


def face_mood(mode):
    """Map what the eyes show to one of MOODS."""
    mode = str(mode or "").strip().lower()
    kind, _, detail = mode.partition(" ")
    if kind == "drive":
        return DRIVE_MOODS.get(detail, "idle")
    if kind in ("speaking", "after") and detail:
        return REPLY_MOODS.get(detail, "focused")
    return FACE_MOODS.get(mode, "idle")


def face_socket_path():
    if os.environ.get("OWL_SERVOS_SOCK"):
        return os.environ["OWL_SERVOS_SOCK"]
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, "owl-servos.sock")
    return f"/tmp/owl-servos-{os.getuid()}.sock"


def handle_face(player, data):
    """One datagram from the eyes: {"type": "face", "mode": "tracking", "x": 0.3 | null}."""
    try:
        event = json.loads(data)
        if not isinstance(event, dict) or event.get("type") != "face":
            return False
        player.set_mood(face_mood(event.get("mode")))
        player.set_target(event.get("x"))
        return True
    except (ValueError, TypeError):
        print(f"bad face event: {data[:80]!r}")
        return False


def run_face(player, path=None):
    path = path or face_socket_path()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock.bind(path)
    os.chmod(path, 0o600)
    sock.settimeout(0.5)
    print(f"following the face on {path}")
    last = time.monotonic()
    try:
        while True:
            try:
                if handle_face(player, sock.recv(4096)):
                    last = time.monotonic()
            except socket.timeout:
                pass
            if time.monotonic() - last > FACE_STALE_S:
                player.set_mood("idle")          # the eyes went quiet: settle down
                player.set_target(None)
    finally:
        sock.close()
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def run_demo(player):
    for mood, seconds in (("happy", 6), ("angry", 3), ("focused", 4), ("idle", 6)):
        player.set_mood(mood)
        if mood == "focused":
            for x in (0.5, 0.5, 0.0, -0.5):
                player.set_target(x)
                time.sleep(seconds / 4)
            player.set_target(None)
        else:
            time.sleep(seconds)


def main():
    global MQTT_HOST
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default=PORT)
    ap.add_argument("--host", default=MQTT_HOST)
    ap.add_argument("--test", action="store_true", help="type moods by hand, no MQTT")
    ap.add_argument("--demo", action="store_true", help="play every mood once")
    ap.add_argument("--face", action="store_true", help="follow the eye daemon instead of MQTT")
    args = ap.parse_args()
    MQTT_HOST = args.host

    def on_term(*_):
        raise KeyboardInterrupt          # systemd stop: still rest the servos and turn torque off
    signal.signal(signal.SIGTERM, on_term)

    bus = Bus(args.port)
    player = MoodPlayer(bus)
    player.start()
    try:
        if args.test:
            run_keyboard(player)
        elif args.demo:
            run_demo(player)
        elif args.face:
            run_face(player)
        else:
            run_mqtt(player)
    except KeyboardInterrupt:
        pass
    finally:
        player.stop()
        player.join(timeout=2)
        bus.write({**wing_pos(WING_MIN), **neck_pos(0)}, SPEED_SLOW * 2, ACC_NORMAL)
        time.sleep(1.0)
        bus.close()
        print("Servos at rest and off.")


if __name__ == "__main__":
    main()

"""Feetech STS3215 bus servos on the Waveshare serial bus servo driver.

Only headd.py opens the bus (exclusively), so no other program can send
conflicting moves. In the control loop it uses broadcast SYNC WRITE, which gets
no reply, so a tick never waits on the servos.

    python3 servo.py read 1 2          # print present positions (to find centres)
    python3 servo.py --port /dev/ttyUSB0 read 1
    python3 servo.py relax 1 2         # torque off, to move the head by hand
"""
import argparse
import time

INST_PING, INST_READ, INST_WRITE, INST_SYNC_WRITE = 0x01, 0x02, 0x03, 0x83
BROADCAST = 0xFE
REG_TORQUE = 40          # 1 byte
REG_ACC = 41             # 1 byte, unit 100 steps/s^2; followed by goal position, time, speed
REG_PRESENT_POS = 56     # 2 bytes, little-endian
STEPS = 4096             # steps per turn
DEG_PER_STEP = 360 / STEPS
ACC_UNIT_DPS2 = 100 * DEG_PER_STEP      # about 8.8 deg/s^2 per register unit


def packet(sid, inst, params=()):
    body = [sid, len(params) + 2, inst, *params]
    return bytes([0xFF, 0xFF, *body, (~sum(body)) & 0xFF])


def goal_params(sid, steps, speed_dps, accel_dps2):
    """Seven bytes from REG_ACC: acceleration, goal position, goal time (0), goal speed."""
    steps = max(0, min(STEPS - 1, int(round(steps))))
    speed = max(0, min(32767, int(round(speed_dps / DEG_PER_STEP))))
    acc = max(1, min(254, int(round(accel_dps2 / ACC_UNIT_DPS2))))
    return [sid, acc, steps & 0xFF, steps >> 8, 0, 0, speed & 0xFF, speed >> 8]


def sync_goal_packet(goals):
    """goals: list of goal_params() rows -> one broadcast packet for all servos."""
    params = [REG_ACC, 7]
    for row in goals:
        params += row
    return packet(BROADCAST, INST_SYNC_WRITE, params)


class StsBus:
    def __init__(self, port, baud=1_000_000):
        import serial                                   # python3-serial on the Pi
        self.ser = serial.Serial(port, baud, timeout=0.02, write_timeout=0.05, exclusive=True)

    def send_goals(self, goals):
        self.ser.write(sync_goal_packet(goals))

    def _request(self, sid, inst, params, reply_len):
        self.ser.reset_input_buffer()
        self.ser.write(packet(sid, inst, params))
        want = 6 + reply_len
        data = b""
        deadline = time.monotonic() + 0.05
        while time.monotonic() < deadline:
            data += self.ser.read(64)
            i = data.find(bytes([0xFF, 0xFF, sid]))
            if i >= 0 and len(data) - i >= want:
                reply = data[i:i + want]
                if (~sum(reply[2:-1])) & 0xFF == reply[-1]:
                    return reply[5:-1]
        return None

    def read_position(self, sid):
        """Present position in steps, or None if the servo did not answer."""
        reply = self._request(sid, INST_READ, [REG_PRESENT_POS, 2], 2)
        if reply is None:
            return None
        value = reply[0] | reply[1] << 8
        return -(value & 0x7FFF) if value & 0x8000 else value

    def torque(self, sid, on):
        return self._request(sid, INST_WRITE, [REG_TORQUE, 1 if on else 0], 0) is not None

    def close(self):
        self.ser.close()


class SimBus:
    """Stands in for the servos: remembers the last goals, answers reads from them."""
    def __init__(self, start=None):
        self.positions = dict(start or {})
        self.sent = 0

    def send_goals(self, goals):
        for row in goals:
            self.positions[row[0]] = row[2] | row[3] << 8
        self.sent += 1

    def read_position(self, sid):
        return self.positions.get(sid)

    def torque(self, sid, on):
        return True

    def close(self):
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default="/dev/ttyACM0")
    ap.add_argument("--baud", type=int, default=1_000_000)
    ap.add_argument("command", choices=("read", "relax", "hold"))
    ap.add_argument("ids", type=int, nargs="+")
    a = ap.parse_args()
    bus = StsBus(a.port, a.baud)
    try:
        for sid in a.ids:
            if a.command == "read":
                pos = bus.read_position(sid)
                print(f"servo {sid}: " + ("no answer" if pos is None else f"{pos} steps ({pos * DEG_PER_STEP:.1f} deg)"))
            else:
                ok = bus.torque(sid, a.command == "hold")
                print(f"servo {sid}: torque {'on' if a.command == 'hold' else 'off'}" + ("" if ok else " (no answer)"))
    finally:
        bus.close()


if __name__ == "__main__":
    main()

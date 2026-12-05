"""Local sockets: the head daemon's inbox and the eye daemon's. Never blocks, never raises.

    from link import send, HEAD
    send({"type": "robot_mood", "mood": "excited"}, HEAD)
"""
import json
import os
import socket

HEAD, EYES = "owl-head", "owl-eyes"


def socket_path(name):
    env = "OWL_HEAD_SOCK" if name == HEAD else "OWL_EYES_SOCK"
    if os.environ.get(env):
        return os.environ[env]
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, name + ".sock")
    return f"/tmp/{name}-{os.getuid()}.sock"


def send(event, name=HEAD, path=None):
    """Return True if the datagram was handed to a running daemon."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.sendto(json.dumps(event).encode(), path or socket_path(name))
        return True
    except (OSError, TypeError, ValueError):
        return False


def open_socket(path):
    """Bind the daemon's socket; refuse to start if another daemon already owns it."""
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        probe.connect(path)
        raise SystemExit(f"head: another head daemon is already listening on {path}")
    except (FileNotFoundError, ConnectionRefusedError):
        pass
    finally:
        probe.close()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock.bind(path)
    os.chmod(path, 0o600)
    sock.setblocking(False)
    return sock


def drain(sock, handle, limit=256):
    """Pass every waiting JSON event to handle(event); bad datagrams are skipped."""
    for _ in range(limit):
        try:
            data = sock.recv(4096)
        except BlockingIOError:
            return
        try:
            event = json.loads(data)
            if isinstance(event, dict):
                handle(event)
        except Exception as exc:                      # a bad producer must not stop the head
            print("head: ignored event:", exc, flush=True)

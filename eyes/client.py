"""Send an event to the eye daemon. Never blocks and never raises.

    from client import send
    send({"type": "person", "present": True, "x": 0.3, "y": 0.0})
    send({"type": "phone", "seen": True})
    send({"type": "pat"})
    send({"type": "voice", "state": "speaking", "for_s": 8})
"""
import json
import os
import socket


def socket_path():
    if os.environ.get("OWL_EYES_SOCK"):
        return os.environ["OWL_EYES_SOCK"]
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, "owl-eyes.sock")
    return f"/tmp/owl-eyes-{os.getuid()}.sock"


def send(event, path=None):
    """Return True if the datagram was handed to a running daemon."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.sendto(json.dumps(event).encode(), path or socket_path())
        return True
    except (OSError, TypeError, ValueError):
        return False


if __name__ == "__main__":
    import sys
    print("sent" if send(json.loads(sys.argv[1])) else "eye daemon not running")

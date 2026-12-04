import socket
import struct

from django.conf import settings

CHUNK = 64 * 1024


class ScannerUnavailable(Exception):
    pass


def scan(fileobj):
    """Stream a file to clamd with INSTREAM. Returns None when clean, else the signature name."""
    conf = settings.CLAMAV
    try:
        with socket.create_connection((conf["HOST"], conf["PORT"]), timeout=conf["TIMEOUT"]) as sock:
            sock.sendall(b"zINSTREAM\0")
            fileobj.seek(0)
            while chunk := fileobj.read(CHUNK):
                sock.sendall(struct.pack("!L", len(chunk)) + chunk)
            sock.sendall(struct.pack("!L", 0))
            reply = b""
            while not reply.endswith(b"\0"):
                part = sock.recv(4096)
                if not part:
                    break
                reply += part
    except OSError as exc:
        raise ScannerUnavailable(str(exc)) from exc
    finally:
        fileobj.seek(0)

    result = reply.rstrip(b"\0").decode(errors="replace")
    if result.endswith("OK"):
        return None
    if result.endswith("FOUND"):
        return result.split(":", 1)[-1].removesuffix("FOUND").strip()
    raise ScannerUnavailable(result or "empty reply")

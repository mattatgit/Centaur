"""Start an authenticated disposable X server and wait for its readiness message."""

import contextlib
import os
import re
import secrets
import select
import socket
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def authority(path, cookie, family=65535, address=b"", number=b""):
    # FamilyWild and an empty display number allow the server to allocate its
    # own number atomically. Only this private file holds the random cookie.
    fields = (address, number, b"MIT-MAGIC-COOKIE-1", cookie)
    with path.open("xb") as file:
        file.write(struct.pack(">H", family))
        for field in fields:
            file.write(struct.pack(">H", len(field)) + field)


@contextlib.contextmanager
def private_display(xvfb, screen="800x600x24"):
    with tempfile.TemporaryDirectory(prefix="centaur-display-") as directory:
        auth = Path(directory) / "authority"
        cookie = secrets.token_bytes(16)
        authority(auth, cookie)
        read, write = os.pipe()
        try:
            server = subprocess.Popen(
                [
                    xvfb,
                    "-displayfd",
                    str(write),
                    "-auth",
                    str(auth),
                    "-screen",
                    "0",
                    screen,
                    "-nolisten",
                    "tcp",
                ],
                pass_fds=(write,),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )
        except BaseException:
            os.close(read)
            raise
        finally:
            os.close(write)
        try:
            if not select.select([read], [], [], 5)[0]:
                raise TimeoutError("The private display did not become ready.")
            number = os.read(read, 32)
            if not re.fullmatch(rb"[0-9]{1,6}\n", number) or server.poll() is not None:
                raise RuntimeError("Private display startup failed.")
            client = Path(directory) / "client-authority"
            authority(
                client, cookie, 256, socket.gethostname().encode(), number.strip()
            )
            yield dict(
                os.environ,
                DISPLAY=":" + number.strip().decode("ascii"),
                XAUTHORITY=str(client),
            )
        finally:
            os.close(read)
            server.terminate()
            try:
                server.wait(timeout=1)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    os.umask(0o077)
    with private_display(sys.argv[1]) as environment:
        sys.exit(subprocess.call(sys.argv[2:], env=environment))

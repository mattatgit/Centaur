"""Exercise the released Iroh helper between two disposable VMs. Only release 2 can be offered."""
import contextlib
import json
import os
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time

import release


def exact(stream, count):
    data = bytearray()
    while len(data) < count:
        chunk = stream.read(count - len(data))
        if not chunk:
            raise EOFError("Transfer interrupted")
        data.extend(chunk)
    return bytes(data)


def write_json(path, value):
    release.atomic_write(path, json.dumps(value).encode())


@contextlib.contextmanager
def endpoint(work, executable):
    with tempfile.TemporaryDirectory(dir=work) as temp:
        process = subprocess.Popen([executable, "--state-dir", temp], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env=dict(HOME=temp, CENTAUR_IROH_LOCAL="1"))
        try:
            path = Path(temp) / "iroh.sock"
            deadline = time.monotonic() + 12
            while not path.exists():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("Iroh endpoint was unavailable")
                time.sleep(.05)
            with socket.socket(socket.AF_UNIX) as control:
                control.settimeout(45)
                control.connect(str(path))
                with control.makefile("rwb", buffering=0) as io:
                    ready = json.loads(io.readline(16384))
                    def command(**fields):
                        io.write(json.dumps(fields).encode()+b"\n")
                        return json.loads(io.readline(16384))
                    yield ready, command
        finally:
            process.terminate()
            process.wait(timeout=5)


def peer(work, role, executable):
    offer = json.loads((work/"offers.json").read_bytes())["2"]
    (work/"peer").mkdir(exist_ok=True, mode=0o700)
    files = work/"peer"
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if role == "host" else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    other = "guest" if role == "host" else "host"
    ctx.load_verify_locations(str(files/(other+".crt")))
    ctx.load_cert_chain(str(files/(role+".crt")), str(files/(role+".key")))
    ctx.verify_mode = ssl.CERT_REQUIRED
    with endpoint(files, executable) as (ready, command):
        if role == "host":
            with socket.socket() as listener:
                listener.bind(("127.0.0.1",0))
                listener.listen(1)
                listener.settimeout(100)
                ready = command(op="listen",port=listener.getsockname()[1])
                assert ready["addresses"] and not ready["relay"]
                write_json(files/"ready.json", {"node":ready["node"], "addresses":ready["addresses"]})
                raw, _ = listener.accept()
                with raw, ctx.wrap_socket(raw, server_side=True) as channel, channel.makefile("rb") as incoming:
                    channel.settimeout(20)
                    if exact(incoming,64).decode() != offer["digest"]:
                        raise ValueError("Unexpected release requested")
                    for name in ("v2.release","v2.release.sig"):
                        data = release.checked_bytes(work/"offers"/name, release.MAX_PACKAGE)
                        channel.sendall(struct.pack(">I",len(data)) + data)
                    assert exact(incoming,2) == b"OK"
            return
        remote = json.loads((files/"ready.json").read_bytes())
        target = int((files/"wire-port").read_text())
        tunnel = command(op="connect",node=remote["node"],addresses=[f"127.0.0.1:{target}"],request=1)
        if tunnel.get("event") != "tunnel":
            raise RuntimeError("Iroh release tunnel unavailable")
        with socket.create_connection(("127.0.0.1", tunnel["port"]),timeout=15) as tcp:
            with ctx.wrap_socket(tcp, server_hostname="host") as channel, channel.makefile("rb") as stream:
                channel.sendall(offer["digest"].encode())
                with tempfile.TemporaryDirectory(dir=files) as temp:
                    package = Path(temp)/"v2.release"
                    signature = Path(temp)/"v2.release.sig"
                    for path, limit in [(package,release.MAX_PACKAGE),(signature,8192)]:
                        size, = struct.unpack(">I",exact(stream,4))
                        if not 0 < size <= limit:
                            raise ValueError("Incoming file exceeds transfer limit")
                        path.write_bytes(exact(stream,size))
                    received = package.stat().st_size
                    release.verify(package,signature,work/"publisher",offer)
                    channel.sendall(b"OK")
                    data_home = files / "recipient-data"
                    assert not (data_home/"applications").exists()
                    # Explicit engineering approval for this device and one verified offer.
                    release.install(data_home, work/"runtime", package, signature, work/"publisher", offer)
                write_json(files/"transfer-result.json", dict(transport="released Centaur Iroh + TLS 1.3",
                           carrier="private datagram link over two SSH connections", relayDiscovery=False,
                           bytes=received, sha256=offer["digest"], signatureVerified=True,
                           separateRecipientApproval=True, recipientInstalled=True))


def wire(work, role):
    """Test NIC for guests on overlapping private NATs. Carries opaque Iroh datagrams over stdio."""
    folder = work/"peer"
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1",0))
        destination = None
        if role == "host":
            port = int(json.loads((folder/"ready.json").read_bytes())["addresses"][0].rsplit(":",1)[1])
            destination = ("127.0.0.1",port)
        else:
            (folder/"wire-port").write_text(str(udp.getsockname()[1]))
        def forward():
            nonlocal destination
            while True:
                data, address = udp.recvfrom(65535)
                if destination is None:
                    destination = address
                if address == destination:
                    sys.stdout.buffer.write(struct.pack(">H",len(data)) + data)
                    sys.stdout.buffer.flush()
        threading.Thread(target=forward,daemon=True).start()
        try:
            while True:
                size, = struct.unpack(">H",exact(sys.stdin.buffer,2))
                data = exact(sys.stdin.buffer,size)
                if destination:
                    udp.sendto(data,destination)
        except EOFError:
            return


if __name__ == "__main__":
    mode, role, folder, *extra = sys.argv[1:]
    if role not in {"host","guest"}:
        raise ValueError("Unknown test role")
    if mode == "wire":
        wire(Path(folder),role)
    elif mode == "peer":
        peer(Path(folder),role,extra[0])
    else:
        raise ValueError("Unknown test operation")

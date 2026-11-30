"""Run the proposed guide block against temporary HTTPS assets in a pilot guest."""
import argparse
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import ssl
import subprocess
import tempfile
import threading

RELEASE_URL = "https://github.com/mattatgit/Centaur/releases/download/omp-19.3.0-r1/install-centaur-omp.sh"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    p = argparse.ArgumentParser()
    for name in ("public", "stage", "patch", "openssl"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    assert Path("/etc/NIXOS").is_file() and os.getuid() != 0
    patch = "\n".join(line[1:] for line in args.patch.read_text().splitlines()
                      if line.startswith((" ", "+")) and not line.startswith("+++ "))
    command = next(text.split("```")[0] for text in patch.split("```sh\n")[1:] if RELEASE_URL in text.split("```")[0])
    pubhash = hashlib.sha256(args.public.read_bytes()).hexdigest()
    assert command.count(pubhash) == 1 and command.count(RELEASE_URL) == 1
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        web = root / "www"
        web.mkdir()
        cert, key = root / "cert.pem", root / "key.pem"
        subprocess.run([args.openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", key, "-out", cert], capture_output=True, check=True)
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=web)) as server:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            local = f"https://127.0.0.1:{server.server_port}/install.sh"
            try:
                checks = exercise(args, root, command.replace(RELEASE_URL, local), pubhash)
            finally:
                server.shutdown()
        print(json.dumps(dict(system=platform.machine(), installerSHA256=pubhash, **checks)))


def exercise(args, root, command, pubhash):
    home = root / "home"
    home.mkdir()
    path = home / ".local/bin/omp"
    profile = home / ".local/state/nix/profiles/centaur-omp"
    env = dict(HOME=str(home), PATH=f"{path.parent}:/run/current-system/sw/bin",
               CURL_CA_BUNDLE=str(root / "cert.pem"))
    def run(block, *, expected=0, extra=None):
        r = subprocess.run(["bash", "-c", block], cwd=home, env={**env, **(extra or {})},
                           capture_output=True, text=True, timeout=240)
        if expected == 0 and r.returncode != 0:
            raise RuntimeError(r.stderr[-900:])
        if expected != 0 and r.returncode == 0:
            raise RuntimeError("A failing installer unexpectedly succeeded")
        return r
    asset = root / "www/install.sh"
    asset.write_bytes(args.public.read_bytes())
    result = run(command, expected=1)
    assert "The signed download could not be verified" in result.stderr and not path.is_symlink() and not profile.exists()
    stage = args.stage.read_bytes()
    asset.write_bytes(stage)
    run(command, expected=1)
    assert not path.is_symlink() and not profile.exists()
    staged = command.replace(pubhash, hashlib.sha256(stage).hexdigest())
    assert "runtime is ready" in run(staged).stdout
    assert path.is_symlink() and path.resolve() == (profile / "bin/omp").resolve()
    assert run("omp --version").stdout.strip() == "omp/19.3.0"
    gen = profile.readlink()
    run(staged)
    assert gen == profile.readlink()
    external = root / "external"
    external.mkdir()
    (external / "omp").symlink_to(profile / "bin/omp")
    assert "existing OMP" in run(staged, extra={"PATH": f"{external}:{env['PATH']}"}).stdout
    assert "configured agent" in run(staged, extra={"CENTAUR_AGENT": str(external / "omp")}).stdout
    # A new profile must never replace someone's existing broken shortcut.
    other = root / "other"
    shortcut = other / ".local/bin/omp"
    shortcut.parent.mkdir(parents=True)
    shortcut.symlink_to(other / "missing")
    result = run(staged, expected=1, extra={"HOME": str(other), "PATH": "/run/current-system/sw/bin"})
    assert "shortcut" in result.stderr and shortcut.readlink() == other / "missing"
    assert not (other / ".local/state/nix/profiles/centaur-omp").exists()
    return dict(httpsDownload=True, changedInstallerRejected=True, publicCacheMissingStopped=True,
                stagedInstall=True, existingExternalPreserved=True, explicitRuntimePreserved=True,
                brokenShortcutPreserved=True, repeatGenerationStable=True, version="omp/19.3.0")


if __name__ == "__main__":
    main()

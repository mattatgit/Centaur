"""Experimental Host cache installer. The reviewed receipt is shipped separately from the cache."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

SOURCE = "828ffec8b1250c7da95df78d6ce27857ae9a8df7"
SYSTEMS = {"aarch64": "aarch64-linux", "x86_64": "x86_64-linux"}
STORE_PATH = re.compile(r"/nix/store/[0-9a-df-np-sv-z]{32}-[A-Za-z0-9+._?=-]+")
NO_BUILD = ["--option", "max-jobs", "0", "--option", "builders", "", "--option", "fallback", "false",
            "--option", "substituters", "", "--option", "require-sigs", "true"]


def discovered(role, configured, search_path, profile):
    if role == "guest":
        return "guest", None
    if role != "host":
        raise ValueError("Select a Host project first")
    if configured:
        valid = Path(configured).is_file() and os.access(configured, os.X_OK)
        return ("configured" if valid else "configured-unavailable"), configured
    existing = shutil.which("omp", path=search_path)
    if existing:
        return "external", existing
    managed = profile / "bin/omp"
    return ("managed", str(managed)) if os.access(managed, os.X_OK) else ("missing", None)


def command(argv, *, timeout=180, env=None):
    return subprocess.run(argv, check=True, stdout=subprocess.PIPE, text=True, timeout=timeout, env=env).stdout


def nix(*args):
    return command(["nix", "--extra-experimental-features", "nix-command", *NO_BUILD, *args], timeout=600)


def read_receipt(path, sha256):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError("Unexpected pilot receipt")
    r = json.loads(raw)
    target = r["root"]
    if (platform.system() != "Linux" or r["system"] != SYSTEMS.get(platform.machine())
            or r["version"] != "19.3.0" or r["upstream"] != SOURCE
            or not STORE_PATH.fullmatch(target) or not target.endswith("-omp-19.3.0")
            or target not in r["paths"] or not all(STORE_PATH.fullmatch(p) for p in r["paths"])):
        raise ValueError("Unexpected pilot build or platform")
    return r


def check_inventory(receipt, store=None):
    query = ["path-info", "--json", "--recursive"]
    if store:
        query += ["--store", store]
    records = json.loads(nix(*query, receipt["root"]))
    if store:
        signer = receipt["publicKey"].split(":", 1)[0] + ":"
        if any(not any(sig.startswith(signer) for sig in v.get("signatures", [])) for v in records.values()):
            raise ValueError("Missing pilot signature")
    actual = {p: (v["narHash"], v["narSize"], sorted(v["references"])) for p, v in records.items()}
    expected = {p: (v["narHash"], v["narBytes"], v["refs"]) for p, v in receipt["paths"].items()}
    if actual != expected:
        raise ValueError("Runtime contents differ from the reviewed closure")


def verify_local(receipt):
    check_inventory(receipt)
    nix("store", "verify", "--no-trust", "--recursive", receipt["root"])
    # Signatures were checked at the source. Equal local shared paths can already
    # have their original distribution's signature. Compare and rehash their bytes.


@contextlib.contextmanager
def exclusive(profile):
    profile.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (profile.parent / "install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def generation(profile):
    if not profile.is_symlink():
        return None
    link = Path(os.readlink(profile)).name
    match = re.fullmatch(re.escape(profile.name) + r"-(\d+)-link", link)
    if not match:
        raise ValueError("Unexpected managed profile")
    return int(match[1])


def set_profile(profile, *args):
    command(["nix-env", *NO_BUILD, "--option", "substitute", "false", "--profile", str(profile), *args])


def install(role, configured, search_path, profile, receipt, cache):
    state, _ = discovered(role, configured, search_path, profile)
    if state not in ("missing", "managed"):
        return state
    with exclusive(profile):
        state, _ = discovered(role, configured, search_path, profile)
        if state not in ("missing", "managed"):
            return state
        if profile.resolve() == Path(receipt["root"]):
            verify_local(receipt)
            return "already-installed"
        # Do not let a cache supply its own trust anchor. The receipt hash is
        # pinned out of band. Enrollment in the test daemon precedes this call.
        nix("store", "verify", "--store", cache, "--recursive", "--no-contents",
            "--sigs-needed", "1", "--option", "trusted-public-keys", receipt["publicKey"], receipt["root"])
        check_inventory(receipt, cache)
        with tempfile.TemporaryDirectory(dir=profile.parent) as stage:
            # A literal store path and a single copy source have no recipe to build.
            nix("copy", "--from", cache, receipt["root"])
            command(["nix-store", *NO_BUILD, "--option", "substitute", "false", "--add-root",
                     str(Path(stage) / "omp"), "--indirect", "--realise", receipt["root"]])
            verify_local(receipt)
            probe_home = Path(stage) / "home"
            probe_home.mkdir(mode=0o700)
            version = command([receipt["root"] + "/bin/omp", "--version"], timeout=60,
                              env={"HOME": str(probe_home), "PATH": os.defpath,
                                   "PI_OFFLINE": "1", "DISABLE_AUTOUPDATER": "1"}).strip()
            if version.removeprefix("omp/") != receipt["version"]:
                raise ValueError("Unexpected runtime version")
            state, _ = discovered(role, configured, search_path, profile)
            if state not in ("missing", "managed"):
                return state
            set_profile(profile, "--set", receipt["root"])
        return "installed"


def rollback(role, configured, search_path, profile, previous_generation, previous_root, previous_hash):
    # The caller supplies the recorded previous generation from this pilot.
    state, _ = discovered(role, configured, search_path, profile)
    if state != "managed":
        return state
    with exclusive(profile):
        state, _ = discovered(role, configured, search_path, profile)
        if state != "managed":
            return state
        current = generation(profile)
        if current is None or not 0 < previous_generation < current or not STORE_PATH.fullmatch(previous_root):
            raise ValueError("Unknown previous runtime generation")
        old = profile.with_name(f"{profile.name}-{previous_generation}-link")
        if not old.exists() or str(old.resolve()) != previous_root:
            raise ValueError("Previous runtime is unavailable")
        info = json.loads(nix("path-info", "--json", previous_root))
        if info[previous_root]["narHash"] != previous_hash:
            raise ValueError("Previous runtime hash changed")
        nix("store", "verify", "--recursive", previous_root)
        set_profile(profile, "--switch-generation", str(previous_generation))
        return "rolled-back"

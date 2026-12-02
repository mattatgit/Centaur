"""Launch a disposable Deploy study. Only newly installed test apps register with GNOME."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

INKPAD = "44ee77597c39eb2634478d7d5c4dddfc32fb76e91c562b097b2d74ec00e3f96d"


def saved_editor(explicit):
    if explicit:
        source = explicit.resolve(strict=True)
        if source.name != "App.gtk.json" or source.stat().st_size > 256000:
            raise ValueError("Choose the saved editor’s App.gtk.json file.")
        return source.read_bytes()
    roots = [Path.home()/".local/share/Centaur/GTK4"]
    desktop = Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config"))/"centaur-gtk4/desktop.json"
    if desktop.is_file():
        setting = json.loads(desktop.read_bytes()).get("dataDir")
        if isinstance(setting, str) and Path(setting).is_absolute():
            roots.append(Path(setting))
    for root in roots:
        for source in (root/"projects").glob("*/App.gtk.json"):
            if source.stat().st_size > 256000:
                continue
            raw = source.read_bytes()
            if hashlib.sha256(raw).hexdigest() == INKPAD:
                return raw
    raise ValueError("The accepted Inkpad copy was not found. Run again with host and the path to the editor’s App.gtk.json.")


def seed(package, profile, raw):
    from deploy_check import Client
    from omp_test_fixture import build_app_fixture
    build_app_fixture(Path(os.environ["CENTAUR_AGENT"]),json.loads(raw))
    client = Client(package, profile)
    try:
        client.wait(lambda state: state.get("snapshotReady"), "Disposable coordinator")
        client.send("create", name="Inkpad Deploy Test", description="Recreate the saved editor", generate=True)
        client.wait(lambda state: state.get("project",{}).get("revision")==2, "Disposable saved editor")
        source = Path(client.snapshot["sourcePath"])
        if source.parent.parent != profile/"projects" or source.name != "App.gtk.json":
            raise ValueError("The coordinator did not return a disposable project.")
        if source.read_bytes()!=raw:
            source.write_bytes(raw)
            subprocess.run(["git","-C",str(source.parent),"add","--","App.gtk.json"], check=True)
            subprocess.run(["git","-C",str(source.parent),"-c","user.name=Centaur Acceptance",
                            "-c","user.email=acceptance@invalid","commit","-qm","Copy saved editor for Deploy acceptance"], check=True)
        return source
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["host","guest"])
    parser.add_argument("editor", nargs="?", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    package = Path(os.environ["CENTAUR_ACCEPTANCE_PACKAGE"])
    sys.path.insert(0, str(package/"share/centaur-gtk4-test"))
    from deploy_release import atomic_file
    from omp_test_fixture import CONFIGURED_SETTINGS
    work = Path(os.environ.get("XDG_STATE_HOME", Path.home()/".local/state"))/"centaur-deploy-acceptance"/args.role
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    profile = work/"workspace"
    marker = work/"source-path"
    public_runtime = Path(os.environ["CENTAUR_ACCEPTANCE_RUNTIME"])
    manifest = json.loads((package/"share/centaur-gtk4-test/deploy-runtime-v1.json").read_bytes())
    if public_runtime != Path(manifest["runtime"]) or not (public_runtime/"bin/standalone-launch").is_file():
        raise ValueError("The candidate's native runtime is missing.")
    registry = os.environ.get("XDG_DATA_HOME", str(Path.home()/".local/share"))
    with (work/"seed.lock").open("ab") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        raw = saved_editor(args.editor) if args.role == "host" and not marker.exists() else None
        # Keep the real desktop registry so an explicitly installed test app can be opened
        # from GNOME after Centaur quits. Centaur settings, identity and projects live here.
        for key, name in [("HOME","home"),("XDG_STATE_HOME","state"),("XDG_CONFIG_HOME","config"),("XDG_CACHE_HOME","cache")]:
            target = work/name
            target.mkdir(mode=0o700, exist_ok=True)
            os.environ[key] = str(target)
        os.environ.update(XDG_DATA_HOME=registry, CENTAUR_PORT="0", CENTAUR_AUTHOR="Deploy "+args.role.title(),
                          CENTAUR_AGENT=str(work/"width-fixture"))
        os.environ.setdefault("GSK_RENDERER", "cairo")
        if raw is not None:
            source = seed(package, profile, raw)
            atomic_file(marker, os.fsencode(source))
        if args.role == "host":
            # This private acceptance profile has one deterministic Build action. The product
            # still validates the proposed change normally. No provider account is required.
            source = Path(os.fsdecode(marker.read_bytes()))
            if source.parent.parent != profile/"projects" or not source.is_file():
                raise ValueError("The disposable test editor is missing.")
            fixture = Path(os.environ["CENTAUR_AGENT"])
            program = ("#!"+sys.executable+" -I\n"+CONFIGURED_SETTINGS+"import hashlib,json\nfrom pathlib import Path\n"
                       +"raw=Path("+repr(str(source))+").read_bytes()\n"
                       +"print(json.dumps(dict(kind='patch',message='Widened the test editor by 20 pixels.',conflict=None,"
                       +"baseSha256=hashlib.sha256(raw).hexdigest(),edits=[],windowSize={'width':json.loads(raw)['width']+20})))\n")
            atomic_file(fixture, program.encode())
            fixture.chmod(0o700)
    print("Opening the disposable Deploy workspace. Each Build request here widens the test editor by 20 pixels.",flush=True)
    launcher = package/"bin/centaur-gtk4"
    os.execv(launcher,[str(launcher),"--data-dir",str(profile)])


if __name__ == "__main__":
    try:
        main()
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        sys.exit(str(exc))

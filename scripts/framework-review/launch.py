"""Launch the reviewed Centaur with a disposable workspace and the owner's OMP."""
import configparser
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

REV = "4437bdb"
XDG = {"XDG_CONFIG_HOME": ".config", "XDG_DATA_HOME": ".local/share",
       "XDG_STATE_HOME": ".local/state", "XDG_CACHE_HOME": ".cache"}


def runtime(env, home, state):
    managed = state / "nix/profiles/centaur-omp/bin/omp"
    override = env.get("CENTAUR_AGENT")
    if override:
        found = shutil.which(override, path=env["PATH"])
        paths = [Path(found)] if found else []
    else:
        paths = [Path(d) / "omp" for d in env["PATH"].split(os.pathsep) if os.path.isabs(d)]
        paths = [p for p in paths if p.resolve() != managed.resolve()] + [managed]
    for path in dict.fromkeys(paths):
        if not path.is_file() or not os.access(path, os.X_OK):
            continue
        try:
            probe = subprocess.run([path, "--version"], env=env, cwd="/", timeout=3.5,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            continue
        version = re.fullmatch(rb"omp/(\d+)\.(\d+)\.(\d+)(?:[-+][\w.+-]+)?", probe.stdout[:128].strip())
        if probe.returncode == 0 and version and tuple(map(int, version.groups())) >= (18, 12, 3):
            return path.absolute()
    raise ValueError("Centaur’s configured OMP could not be found. Close this test and report this to Installer.")


def prepare(original):
    home = Path(original["HOME"])
    state = Path(original.get("XDG_STATE_HOME", home / XDG["XDG_STATE_HOME"]))
    config = Path(original.get("XDG_CONFIG_HOME", home / XDG["XDG_CONFIG_HOME"]))
    settings = config / "centaur-gtk4/desktop.json"
    desktop = json.loads(settings.read_text()) if settings.exists() else {}
    saved_root = desktop.get("dataDir", "")
    regular = (Path(saved_root) if saved_root and Path(saved_root).is_absolute()
               else home / ".local/share/Centaur/GTK4")
    owner = dict(original)
    for name in ("GSK_RENDERER", "GDK_BACKEND", "LIBGL_ALWAYS_SOFTWARE", "CENTAUR_AGENT"):
        if name in desktop.get("environment", {}):
            owner[name] = desktop["environment"][name]
    owner["PATH"] = str(home / ".local/bin") + os.pathsep + owner["PATH"]
    omp = runtime(owner, home, state)
    study = (state / "centaur-acceptance" / ("phase1-" + REV)).resolve()
    if study == regular.resolve() or regular.resolve() in study.parents or study in regular.resolve().parents:
        raise ValueError("The acceptance folder overlaps your normal project folder.")
    workspace = study / "workspace"
    private_home = study / "home"
    for folder in (workspace, private_home):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    prefs = configparser.ConfigParser(interpolation=None, strict=False)
    regular_prefs = regular / "preferences.ini"
    if regular_prefs.exists():
        with regular_prefs.open() as f:
            prefs.read_file(f)
    model = prefs.get("agent", "model", fallback="") or owner.get("CENTAUR_MODEL", "")
    if model and not re.fullmatch(r"[A-Za-z0-9_./:-]{1,300}", model):
        raise ValueError("Could not safely identify the selected model. Report this to Installer.")
    # Leave the original preferences untouched. Both the bridge and host read
    # the agent/model preference from the new workspace.
    dest = workspace / "preferences.ini"
    if model and not dest.exists():
        with dest.open("x") as f:
            f.write("[agent]\nmodel=" + model + "\n")
    # Only OMP gets its normal home and XDG paths back. It performs its
    # normal authentication and refresh, with no export or copy of credentials.
    cmd = ["/usr/bin/env"] if Path("/usr/bin/env").exists() else [shutil.which("env")]
    for name in XDG:
        if name not in owner:
            cmd.extend(["-u", name])
    cmd.extend(k + "=" + owner[k] for k in ("HOME", "PATH", *XDG) if k in owner)
    wrapper = study / "configured-omp"
    with tempfile.NamedTemporaryFile(mode="w", dir=study, delete=False) as f:
        f.write("#!/bin/sh\nexec " + shlex.join(cmd + [str(omp)]) + ' "$@"\n')
        temporary = Path(f.name)
    temporary.chmod(0o700)
    temporary.replace(wrapper)
    env = dict(owner, HOME=str(private_home), CENTAUR_AGENT=str(wrapper), CENTAUR_PORT="0")
    for name, suffix in XDG.items():
        env[name] = str(private_home / suffix)
    if model:
        env["CENTAUR_MODEL"] = model
    return workspace, env


def self_test(package):
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "original home"
        regular = home / "custom project root"
        regular.mkdir(parents=True)
        settings = home / ".config/centaur-gtk4/desktop.json"
        settings.parent.mkdir(parents=True)
        fake = home / "configured omp"
        fake.write_text('#!/bin/sh\ncase "$1" in --version) echo omp/19.3.0;; *) echo "$HOME";; esac\n')
        fake.chmod(0o700)
        settings.write_text(json.dumps({"dataDir": str(regular), "environment": {"CENTAUR_AGENT": str(fake)}}))
        prefs = "[agent]\nmodel=fixture/selected\n[other]\nprivate=true\n"
        (regular / "preferences.ini").write_text(prefs)
        (regular / "project-sentinel").touch()
        owner = {k: v for k, v in os.environ.items() if k not in XDG}
        workspace, env = prepare(dict(owner, HOME=str(home)))
        assert env["HOME"] != str(home)
        assert workspace != regular and not (workspace / "project-sentinel").exists()
        assert (workspace / "preferences.ini").read_text() == "[agent]\nmodel=fixture/selected\n"
        assert subprocess.check_output([env["CENTAUR_AGENT"], "home"], env=env, text=True).strip() == str(home)
        assert (regular / "preferences.ini").read_text() == prefs
        assert subprocess.check_output([package / "bin/centaur-gtk4", "--version"], env=env, text=True).strip() == "Centaur GTK4 0.4.1+4437bdb"
        print("Isolated workspace, configured OMP home, selected model and packaged version verified.")


if __name__ == "__main__":
    os.umask(0o077)
    package = Path(sys.argv[-1])
    if sys.argv[1:2] == ["--self-test"]:
        self_test(package)
    else:
        try:
            workspace, env = prepare(os.environ)
        except (OSError, ValueError, configparser.Error) as error:
            sys.exit(str(error))
        print("Phase 1 workspace:", workspace, flush=True)
        print("Configured model:", env.get("CENTAUR_MODEL") or "existing OMP default", flush=True)
        binary = package / "bin/centaur-gtk4"
        os.execve(binary, [str(binary), "--data-dir", str(workspace)], env)

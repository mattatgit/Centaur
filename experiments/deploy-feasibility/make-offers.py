"""Create disposable, privately signed offers from the exact Inkpad copy on the test Host."""
import json
import os
from pathlib import Path
import subprocess
import sys

import release

EDITOR = "44ee77597c39eb2634478d7d5c4dddfc32fb76e91c562b097b2d74ec00e3f96d"
PROJECT = "aa658053-189a-4eda-bb19-e71b29802942"


def main():
    work, editor = map(Path, sys.argv[1:])
    os.umask(0o077)
    source = editor.read_bytes()
    assert release.digest(source) == EDITOR
    repo = work / "disposable-project"
    repo.mkdir()
    public = work / "offers"
    public.mkdir()
    key = work / "test-release-key"
    app = release.identity(PROJECT)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    (work / "publisher").write_text(app + " " + key.with_suffix(".pub").read_text())
    icon = (work / "assets/branding/Centaur_App_Icon.png").read_bytes()

    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args])

    git("init", "-q")
    git("config", "user.name", "Phase A fixture")
    git("config", "user.email", "inkpad@example.invalid")
    accepted = {}
    for version in (1, 2):
        if version == 2:
            bundle = json.loads(source)
            bundle["width"] = 620
            source = (json.dumps(bundle, ensure_ascii=False, separators=(",", ":"))+"\n").encode()
        source_path = repo / "App.gtk.json"
        source_path.write_bytes(source)
        release.validate((work / "runtime").resolve(), app, source_path)
        git("add", "App.gtk.json")
        git("commit", "-qm", f"Accepted disposable Inkpad revision {version}")
        revision = git("rev-parse", "HEAD").decode().strip()
        frozen = git("show", revision+":App.gtk.json")
        assert frozen == source
        raw = release.package(PROJECT, version, revision, frozen, icon)
        assert raw == release.package(PROJECT, version, revision, frozen, icon)
        artifact = public / f"v{version}.release"
        artifact.write_bytes(raw)
        subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", key, "-n", "centaur-app-release-v1", artifact], check=True)
        accepted[str(version)] = dict(id=app, version=version, revision=revision, digest=release.digest(raw),
                                      placeholderSHA256=release.digest(icon), sourceSHA256=release.digest(frozen))
    (work / "offers.json").write_text(json.dumps(accepted, indent=2))
    print("Validated and froze two independent Inkpad releases", flush=True)


if __name__ == "__main__":
    main()

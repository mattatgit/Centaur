"""Offline font witnesses and independent rerenders of the retained Framework bundles."""

import argparse
import hashlib
import json
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops


# This instrumentation is appended only to disposable witness bundles. The
# pixel comparisons below run separately on the original, uninstrumented files.
WITNESS = """
original_create_window = create_window

def create_window(builder):
    import os
    from gi.repository import GLib
    window = original_create_window(builder)
    box = window.get_child()
    title = box.get_first_child()
    subtitle = title.get_next_sibling()
    editor = builder.get_object('editor')
    editor.get_buffer().set_text('Markdown acceptance')
    def measure(clock, *args):
        faces = {k: painted_fonts(w) for k, w in
                 [('title', title), ('subtitle', subtitle), ('editor', editor)]}
        if all(faces.values()):
            print(json.dumps({"display": window.get_display().__gtype__.name, "faces": faces}), flush=True)
            os._exit(0)
    def mapped(*args):
        window.get_frame_clock().connect('after-paint', measure)
    window.connect('map', mapped)
    return window
"""


def difference(original, current):
    with Image.open(original) as old, Image.open(current) as new:
        assert old.size == new.size
        delta = ImageChops.difference(old.convert("RGB"), new.convert("RGB"))
        return sum(pixel != (0, 0, 0) for pixel in delta.get_flattened_data())


def main():
    p = argparse.ArgumentParser()
    for key in ("source", "preview", "view", "render", "out", "xvfb", "inspection", "benchmark", "systemd"):
        p.add_argument("--" + key, type=Path, required=True)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    scripts = args.source / "scripts/controlled-tools"
    sys.path.insert(0, str(args.source / "gtk4/embedding"))
    from private_display import private_display
    fonts = {f.name: hashlib.sha256(f.read_bytes()).hexdigest()
             for f in (args.source / "assets/fonts").rglob("*.ttf")}
    probe = (scripts / "painted_fonts.py").read_text()
    archive = args.source / "docs/evidence/private-inspection/framework"
    names = ("before", "without-inspection", "with-inspection")
    results = {}
    scope = [args.systemd, "--user", "--scope", "--collect", "--quiet", "-p", "MemoryMax=768M",
             "-p", "TasksMax=96", "-p", "CPUQuota=100%", "-p", "RuntimeMaxSec=15s"]
    with tempfile.TemporaryDirectory() as tmp, private_display(args.xvfb) as env:
        env.update(XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}", GDK_BACKEND="x11", GTK_A11Y="none",
                   GSK_RENDERER="cairo", DBUS_SESSION_BUS_ADDRESS=f"unix:path=/run/user/{os.getuid()}/bus")
        new = runpy.run_path(str(scripts / "visual_fixture.py"))["notebook"](
            json.loads((args.source / "tests/fixtures/prompts/editor.json").read_bytes()))
        template_python = new["files"]["app.py"]
        for name in (*names, "new-fixture"):
            bundle = new if name == "new-fixture" else json.loads((archive / name / "bundle.json").read_bytes())
            directory = args.out / name
            directory.mkdir(exist_ok=True)
            witness = Path(tmp) / "witness.json"
            result = results[name] = {}
            reference = archive / ("before" if name == "new-fixture" else name)
            source = reference / "bundle.json"
            if name == "new-fixture":
                source = Path(tmp) / "explicit-font-notebook.json"
                source.write_text(json.dumps(new))
            subprocess.run([args.render, "--source", source, "--out", directory], check=True, timeout=30)
            result["changedPixels"] = {frame: difference(reference / frame, directory / frame)
                                       for frame in ("initial.png", "typed.png")}
            assert bundle["files"]["app.py"] == template_python, "Preview witness needs the reviewed notebook implementation"
            bundle["files"]["app.py"] += "\n" + probe + WITNESS
            witness.write_text(json.dumps(bundle))
            paths = {"preview": [args.view, "--embedded-font-check", args.preview.resolve(), witness]}
            for role, runtime in (("inspection", args.inspection), ("benchmark", args.benchmark)):
                paths[role] = [*scope, runtime / "bin/standalone-launch", "validate",
                               "org.centaur.App" + "0" * 32, witness]
            for role, command in paths.items():
                output = subprocess.check_output(command, env=env, timeout=20)
                observation = json.loads(output)
                display = observation["display"]
                assert ("Wayland" if role == "preview" else "X11") in display, (role, display)
                result.setdefault("displays", {})[role] = display
                widgets = observation["faces"]
                result[role] = widgets
                for widget, faces in widgets.items():
                    for face in faces:
                        if name == "before" and widget in ("title", "subtitle"):
                            continue  # These two labels had no specified family.
                        tight = widget == "title"
                        assert face["family"] == ("Inter Tight" if tight else "Inter"), (role, name, widget, face)
                        assert face["weight"] == (700 if tight and name in names[1:] else 400), (role, name, widget, face)
                        expected = "InterTight-Variable.ttf" if tight else "Inter-Regular.ttf"
                        assert (face["file"], face["sha256"]) == (expected, fonts[expected]), (role, name, widget, face)
        accepted = args.out.parent / "live-draft-canvas/simple/accepted-bundle.json"
        framed = json.loads(accepted.read_bytes())
        assert framed["designSystem"] == "centaur-window-v1"
        framed["files"]["app.py"] += "\n" + probe + "\n" + (scripts / "window_probe.py").read_text()
        witness.write_text(json.dumps(framed))
        frames = results["window-frame"] = {}
        for role, command in (
            ("embedded", [args.view, "--embedded-font-check", args.preview.resolve(), witness]),
            ("private", [*scope, args.inspection / "bin/standalone-launch", "validate", "org.centaur.App"+"0"*32, witness]),
        ):
            row = json.loads(subprocess.check_output(command, env=env, timeout=20))
            assert row["size"] == [framed["width"], framed["height"]], row
            assert row["right"] == row["top"] == 4 and row["closeRole"] == "button" and row["contentBelowControl"], row
            for widget, faces in row["faces"].items():
                assert faces and all(face["sha256"] == fonts["InterTight-Variable.ttf" if widget == "title" else "Inter-Regular.ttf"]
                                     for face in faces), (role, widget, faces)
            frames[role] = row
        assert frames["private"]["faces"] == frames["embedded"]["faces"]
    (args.out / "resolved.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()

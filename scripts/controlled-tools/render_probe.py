"""Observe a disposable app from outside the generated process, on its private display."""

import argparse
import hashlib
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from PIL import Image, ImageChops
from Xlib import X, display


def record(options):
    sys.path.insert(0, options.modules)
    from private_display import private_display

    with private_display(options.xvfb, "800x900x24") as env:
        proc = subprocess.Popen(
            [
                options.runtime + "/bin/standalone-launch",
                "validate",
                "org.centaur.App" + uuid.uuid4().hex,
                options.source,
            ],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            os.environ["XAUTHORITY"] = env["XAUTHORITY"]
            connection = display.Display(env["DISPLAY"])
            root = connection.screen().root
            end = time.monotonic() + 10

            def frame():
                data = root.get_image(0, 0, 800, 900, X.ZPixmap, 0xFFFFFFFF)
                return Image.frombytes("RGB", (800, 900), data.data, "raw", "BGRX")

            def stable(previous=None):
                last, same = None, 0
                while time.monotonic() < end and proc.poll() is None:
                    image = frame()
                    digest = hashlib.sha256(image.tobytes()).digest()
                    same = same + 1 if digest == last else 0
                    if same >= 3 and (
                        previous is None
                        or ImageChops.difference(previous, image).getbbox()
                    ):
                        return image
                    last = digest
                    time.sleep(0.07)
                raise RuntimeError(
                    "The private GTK frame did not settle or respond to typing."
                )

            while time.monotonic() < end and proc.poll() is None:
                windows = [
                    w
                    for w in root.query_tree().children
                    if w.get_attributes().map_state == X.IsViewable
                    and w.get_geometry().width >= 120
                    and w.get_geometry().height >= 120
                ]
                if windows:
                    break
                time.sleep(0.03)
            else:
                raise RuntimeError("The fixture did not map a private GTK window.")
            subprocess.run(
                [options.xdotool, "windowfocus", "--sync", str(windows[-1].id)],
                env=env,
                check=True,
                timeout=2,
            )
            first = stable()
            subprocess.run(
                [options.xdotool, "type", "--clearmodifiers", " Typed in the editor."],
                env=env,
                check=True,
                timeout=2,
            )
            while time.monotonic() < end and proc.poll() is None:
                title = windows[-1].get_full_property(
                    connection.intern_atom("_NET_WM_NAME"),
                    connection.intern_atom("UTF8_STRING"),
                )
                if title and bytes(title.value) == b"Centaur fixture input verified":
                    break
                time.sleep(0.03)
            else:
                raise RuntimeError("The editor did not receive the expected text.")
            second = stable(first)
            first.save(options.out / "initial.png")
            second.save(options.out / "typed.png")
            connection.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for key in ("modules", "runtime", "xvfb", "xdotool", "source"):
        p.add_argument("--" + key, required=True)
    p.add_argument("--out", type=Path, required=True)
    record(p.parse_args())

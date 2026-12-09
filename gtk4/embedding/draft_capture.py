"""Capture one mapped window on a newly created private display."""

import hashlib
import io
import os
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image
from Xlib import X, display

WIDTH, HEIGHT = 1280, 1024
PNG_LIMIT = 192 * 1024


def capture(xvfb, runtime, identity, source):
    from private_display import private_display

    with private_display(xvfb, f"{WIDTH}x{HEIGHT}x24") as env:
        # Never connect to an inherited display, even when capture fails.
        os.environ["XAUTHORITY"] = env["XAUTHORITY"]
        connection = display.Display(env["DISPLAY"])
        root = connection.screen().root
        # Advertise composition on this single-use display so GTK selects an
        # ARGB visual. Read the window itself, before any desktop compositing.
        root.set_selection_owner(connection.intern_atom("_NET_WM_CM_S0"), X.CurrentTime)
        connection.sync()
        try:
            with subprocess.Popen(
                [runtime + "/bin/standalone-launch", "validate", identity, str(source)],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ) as worker:
                try:
                    deadline = time.monotonic() + 5
                    previous = None
                    stable = 0
                    while time.monotonic() < deadline and worker.poll() is None:
                        windows = []
                        for w in root.query_tree().children:
                            if w.get_attributes().map_state == X.IsViewable:
                                g = w.get_geometry()
                                if g.width >= 120 and g.height >= 120:
                                    windows.append((w, g))
                        if len(windows) > 1:
                            raise ValueError("Ambiguous draft window")
                        if windows:
                            w, g = windows[0]
                            if g.depth != 24 and g.depth != 32:
                                raise ValueError("Unsupported private window depth")
                            if (
                                g.x < 0
                                or g.y < 0
                                or g.x + g.width > WIDTH
                                or g.y + g.height > HEIGHT
                            ):
                                raise ValueError("Window exceeds private viewport")
                            pixels = w.get_image(
                                0, 0, g.width, g.height, X.ZPixmap, 0xFFFFFFFF
                            ).data
                            key = (
                                w.id,
                                g.width,
                                g.height,
                                hashlib.sha256(pixels).digest(),
                            )
                            stable = stable + 1 if key == previous else 0
                            previous = key
                            if stable >= 3:
                                if g.depth == 32:
                                    image = Image.frombytes(
                                        "RGBa",
                                        (g.width, g.height),
                                        pixels,
                                        "raw",
                                        "BGRa",
                                    ).convert("RGBA")
                                else:
                                    image = Image.frombytes(
                                        "RGB",
                                        (g.width, g.height),
                                        pixels,
                                        "raw",
                                        "BGRX",
                                    ).convert("RGBA")
                                png = io.BytesIO()
                                image.save(png, format="PNG")
                                if png.tell() > PNG_LIMIT:
                                    raise ValueError(
                                        "Encoded image exceeds the capture limit"
                                    )
                                return png.getvalue()
                        else:
                            previous, stable = None, 0
                        time.sleep(0.06)
                    raise TimeoutError("No stable private window")
                finally:
                    worker.kill()
        finally:
            connection.close()


if __name__ == "__main__":
    modules, xvfb, runtime, action, identity, path = sys.argv[1:]
    if action != "validate":
        sys.exit(2)
    sys.path.insert(0, modules)
    sys.stdout.buffer.write(capture(xvfb, runtime, identity, Path(path)))

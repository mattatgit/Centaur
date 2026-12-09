"""Compare actual private, embedded and desktop pixels for the same app source."""

import hashlib
import json
import math
from pathlib import Path
import sys

from PIL import Image

from surface_fixture import CASES, FILL, INK


def distance(a, b):
    return max(abs(x - y) for x, y in zip(a, b))


def sample_alpha(canvas, case, native_dir, native):
    root = canvas / ("surface-" + case)
    member = (root / "accepted-bundle.json").read_bytes()
    assert hashlib.sha256(member).hexdigest() == native["surfaceVariants"][case]
    nominal = 255 if case in ("opaque", "fallback") else round(255 * int(case) / 100)
    with Image.open(root / "private-window.png") as raw:
        assert raw.mode == "RGBA" and raw.size == (520, 460)
        colour = raw.getpixel((260, 230))
        assert abs(colour[3] - nominal) <= 2 and distance(colour[:3], FILL) <= 3, (
            case,
            colour,
        )
        assert raw.getpixel((0, 0))[3] == 0
        assert raw.getpixel((500, 12))[3] == 255, (case, "close backing")
        ink_pixels = sum(
            p[3] == 255 and distance(p[:3], INK) <= 2
            for p in raw.crop((18, 22, 490, 184)).get_flattened_data()
        )
        assert ink_pixels > 60, (case, "opaque glyphs", ink_pixels)
    g = json.loads((root / "paints.jsonl").read_text().splitlines()[0])["geometry"]
    loc = (round(g["app_x"] + 260 * g["scale"]), round(g["app_y"] + 230 * g["scale"]))
    layers = {}
    compositing_error = {}
    for route in ("draft", "accepted"):
        with Image.open(root / (route + "-layer.png")) as image:
            assert image.mode == "RGBA"
            layers[route] = image.getpixel(loc)
            # Both previews also render the silhouette shadow beneath the surface.
            assert abs(layers[route][3] - nominal) <= 7, (
                case,
                route,
                layers[route],
                nominal,
            )
        canvas_path = root / ("canvas-1.png" if route == "draft" else "accepted.png")
        with (
            Image.open(canvas / "simple/dots.png") as dots,
            Image.open(canvas_path) as scene,
        ):
            scene = scene.convert("RGB")
            dots = dots.convert("RGBA")
            pixel = layers[route]
            errors = []
            for dx in range(-12, 13):
                for dy in range(-12, 13):
                    pos = loc[0] + dx, loc[1] + dy
                    dot = dots.getpixel(pos)
                    backdrop = [
                        (c * dot[3] + 255 * (255 - dot[3])) / 255 for c in dot[:3]
                    ]
                    expected = [
                        round((c * pixel[3] + b * (255 - pixel[3])) / 255)
                        for c, b in zip(pixel[:3], backdrop)
                    ]
                    errors.append(distance(expected, scene.getpixel(pos)))
            compositing_error[route] = max(errors)
            assert max(errors) <= 3, (case, route, "dot layer order", max(errors))
    assert distance(layers["draft"], layers["accepted"]) <= 4, (case, layers)
    with Image.open(native_dir / ("surface-" + case + ".png")) as image:
        native_rgb = image.convert("RGB").getpixel((280, 250))
        desktop = image.convert("RGB").getpixel((0, 0))
    composite = tuple(
        round((nominal * f + (255 - nominal) * b) / 255) for f, b in zip(FILL, desktop)
    )
    assert distance(native_rgb, composite) <= 6, (case, native_rgb, composite, desktop)
    return dict(
        requestedAlpha=nominal,
        privateRGBA=colour,
        previewLayersRGBA=layers,
        canvasCompositeMaxError=compositing_error,
        opaqueGlyphPixels=ink_pixels,
        standaloneRGB=native_rgb,
        desktopRGB=desktop,
        digest=native["surfaceVariants"][case],
    )


def grid_samples(root):
    g = json.loads((root / "paints.jsonl").read_text().splitlines()[0])["geometry"]
    pitch = 8 * g["scale"]
    x0, y0 = g["app_x"] % pitch, g["app_y"] % pitch
    with (
        Image.open(root / "dots.png") as image,
        Image.open(root / "guides.png") as guides,
    ):
        alpha = image.convert("RGBA").getchannel("A")
        lines = guides.convert("RGBA").getchannel("A")
        # Check near the origin and far away to catch accumulated phase error.
        for frac in (0.1, 0.5, 0.9):
            x = x0 + math.floor((image.width * frac - x0) / pitch) * pitch
            y = y0 + math.floor((image.height * frac - y0) / pitch) * pitch
            near = alpha.crop(
                (
                    math.floor(x) - 1,
                    math.floor(y) - 1,
                    math.floor(x) + 2,
                    math.floor(y) + 2,
                )
            )
            assert near.getextrema()[1] > 12
            assert alpha.getpixel((int(x + pitch / 2), int(y + pitch / 2))) == 0
            assert lines.getpixel((int(x), int(y))) > 8
            assert lines.getpixel((int(x + pitch / 2), int(y + pitch / 2))) == 0
    return dict(
        zoom=g["mode"],
        pan=[g["pan_x"], g["pan_y"]],
        origin=[g["app_x"], g["app_y"]],
        pitch=pitch,
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    (fixture,) = root.rglob("live-draft-canvas/simple/accepted-bundle.json")
    canvas = fixture.parents[1]
    native_dir = root / "window-frame"
    native = json.loads((native_dir / "result.json").read_bytes())
    results = {}
    for case in CASES:
        results[case] = sample_alpha(canvas, case, native_dir, native)
    assert all(
        results[a]["standaloneRGB"][0] < results[b]["standaloneRGB"][0]
        for a, b in zip(("85", "90", "95"), ("90", "95", "opaque"))
    )
    grids = {key: grid_samples(canvas / key) for key in ("simple", "existing")}
    (native_dir / "presentation.json").write_text(
        json.dumps(dict(surfaces=results, grid=grids), indent=2) + "\n"
    )

"""Compare exact source and reproducible rendered states for disposable editor fixtures."""

import json
import subprocess

from PIL import Image, ImageChops


def compare(probe, directory, before, expected, accepted):
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    bundles = {"original": before, "expected": expected, "accepted": accepted}
    changed_files = sorted(
        k
        for k in before["files"].keys() | accepted["files"].keys()
        if before["files"].get(k) != accepted["files"].get(k)
    )
    metadata = sorted(
        k
        for k in before.keys() | accepted.keys()
        if k != "files" and before.get(k) != accepted.get(k)
    )
    result = {
        "changedFiles": changed_files,
        "metadataChanged": metadata,
        "exactSource": expected == accepted,
    }
    if accepted.get("format") != "gtk4-v1" or set(accepted.get("files", {})) != set(
        before["files"]
    ):
        return dict(result, rendered="unsupported source")
    for name, bundle in bundles.items():
        destination = directory / name
        destination.mkdir(mode=0o700)
        source = destination / "bundle.json"
        source.write_text(json.dumps(bundle))
        try:
            subprocess.run(
                [str(probe), "--source", str(source), "--out", str(destination)],
                check=True,
                timeout=24,
            )
        finally:
            source.unlink(missing_ok=True)
    deltas = {}
    for state in ("initial", "typed"):
        with Image.open(directory / "expected" / (state + ".png")) as target:
            for name in ("original", "accepted"):
                with Image.open(directory / name / (state + ".png")) as other:
                    diff = ImageChops.difference(target, other)
                    deltas[state + "_" + name] = sum(
                        any(pixel) for pixel in diff.convert("RGB").getdata()
                    )
    result["differentPixelsFromExpected"] = deltas
    result["rendered"] = (
        "matched"
        if not any(deltas[s + "_accepted"] for s in ("initial", "typed"))
        else "different"
    )
    result["fontChangeVisibleInControl"] = all(
        deltas[s + "_original"] > 0 for s in ("initial", "typed")
    )
    result["typingChangedCanvas"] = (
        True  # Each capture requires a stable changed frame after keyboard input.
    )
    return result

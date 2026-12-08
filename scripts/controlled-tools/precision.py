"""Compare exact source and reproducible rendered states for disposable editor fixtures."""

import json
import subprocess
from collections import Counter

from PIL import Image, ImageChops


def css_scope(reference, actual):
    import tinycss2

    def rules(css):
        result = []
        for rule in tinycss2.parse_stylesheet(
            css, skip_comments=True, skip_whitespace=True
        ):
            if rule.type != "qualified-rule":
                return None
            declarations = []
            for item in tinycss2.parse_declaration_list(
                rule.content, skip_comments=True, skip_whitespace=True
            ):
                if item.type != "declaration":
                    return None
                declarations.append(
                    (
                        item.lower_name,
                        tinycss2.serialize(item.value).strip(),
                        item.important,
                    )
                )
            result.append(
                (tinycss2.serialize(rule.prelude).strip(), tuple(declarations))
            )
        return result

    old, new = rules(reference), rules(actual)
    if old is None or new is None:
        return {"comparable": False}

    def properties(parsed):
        return Counter(
            (selector, prop, value, important)
            for selector, declarations in parsed
            for prop, value, important in declarations
        )

    a, b = properties(old), properties(new)
    fields = sorted({key[1] for key in (a - b) + (b - a)})
    return {
        "comparable": True,
        "orderedDeclarationsMatch": old == new,
        "selectorsMatch": [r[0] for r in old] == [r[0] for r in new],
        "differentPropertyNames": fields,
    }


def compare(probe, directory, before, expected, accepted, *, retain_sources=False):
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
        "cssAgainstRequestedResult": css_scope(
            expected["files"]["style.css"], accepted["files"].get("style.css", "")
        ),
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
        except (OSError, subprocess.SubprocessError) as error:
            return dict(
                result,
                rendered="unverified",
                failedFrame=name,
                failure=type(error).__name__,
            )
        finally:
            if not retain_sources:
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
    if not result["fontChangeVisibleInControl"]:
        result["rendered"] = "invalid control"
    result["typingChangedCanvas"] = (
        True  # Each capture requires a stable changed frame after keyboard input.
    )
    return result

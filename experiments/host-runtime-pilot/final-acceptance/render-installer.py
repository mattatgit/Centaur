"""Render the same standalone command with either the private pilot or proposed public offer."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex

HERE = Path(__file__).resolve().parent
PILOT = HERE.parent
CACHE = "https://mattatgit-centaur.cachix.org"
KEY = "mattatgit-centaur.cachix.org-1:ouvsfGud6lFrvNNxpE1S5yGkNFm9J2WKtnIm38OSQ58="


def render(pilot_cache):
    pins = json.loads((PILOT / "pins.json").read_bytes())
    lines = ["#!/usr/bin/env bash", 'case "$(uname -m)" in']
    for system in ("aarch64-linux", "x86_64-linux"):
        pin = pins[system]
        raw = (PILOT / "evidence" / (system + "-receipt.json")).read_bytes()
        if hashlib.sha256(raw).hexdigest() != pin["receiptSHA256"]:
            raise ValueError("Receipt differs from accepted pilot")
        receipt = json.loads(raw)
        records = {p: [v["narHash"], v["narBytes"], sorted(v["refs"])] for p, v in receipt["paths"].items()}
        digest = hashlib.sha256(json.dumps(records, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        arch = system.split("-")[0]
        lines.append("  " + arch + ")")
        for key, value in dict(root=pin["root"], closure_digest=digest, cache=pilot_cache or CACHE,
                               signer=pin["publicKey"] if pilot_cache else KEY).items():
            lines.append("    " + key + "=" + shlex.quote(value))
        lines.append("    ;;")
    lines.extend(['  *) echo "This runtime supports ARM64 and x86-64 NixOS." >&2; exit 1 ;;', "esac"])
    return "\n".join(lines) + "\n" + (HERE / "installer-body.sh").read_text()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot-cache", choices=["file:///tmp/centaur-accept/offer/cache"])
    args = parser.parse_args()
    print(render(args.pilot_cache), end="")

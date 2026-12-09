"""Check the packaged frontend, bridge and its connected Host before opening an experimental window."""
import json
import os
from pathlib import Path
import subprocess
import sys


def check(root):
    package = Path(__file__).resolve().parents[2]
    result = dict(ready=False, frontendPackage=str(package), frontendEntry=str(Path(sys.argv[0]).resolve()),
                  frontendExe=sys.executable, frontendPid=os.getpid(), profile=str(root))
    try:
        manifest = json.loads((package / "share/centaur-gtk4-test/runtime-components.json").read_bytes())
        result["frontendBuild"] = manifest["buildId"]
        bridge = Path(os.environ["CENTAUR_GTK_BRIDGE"]).resolve(strict=True)
        if (Path(os.environ["CENTAUR_EXPECTED_FRONTEND"]) != package or
                bridge != (Path(manifest["services"]) / "bin/centaur-gtk4-bridge").resolve(strict=True) or
                Path(os.environ["CENTAUR_HOST"]).resolve(strict=True) != (Path(manifest["services"]) / "bin/centaur-host").resolve(strict=True)):
            raise ValueError("The frontend or configured service paths differ from the pinned package.")
        proc = subprocess.run([bridge, "--data-dir", root, "--runtime-preflight"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
        reply = json.loads(proc.stdout)
        if not isinstance(reply,dict):
            raise ValueError("The bridge did not return its identity.")
        result.update(reply)
        if proc.returncode != 0:
            result["ready"] = False
    except (OSError, KeyError, ValueError, subprocess.TimeoutExpired) as exc:
        result.update(ready=False, message=f"Could not verify the pinned local runtime ({type(exc).__name__}).")
    return result

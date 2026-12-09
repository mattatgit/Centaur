"""Provider-free checks against a surviving real Host in disposable Linux profiles."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import inspect_framework_runtime as audit


def run(candidate, old, launcher, omp, out):
    manifest = json.loads((candidate / "share/centaur-gtk4-test/runtime-components.json").read_bytes())
    with tempfile.TemporaryDirectory() as work:
        base = Path(work)
        env = dict(os.environ, HOME=work, XDG_CONFIG_HOME=str(base / "config"), XDG_DATA_HOME=str(base / "data"),
                   XDG_CACHE_HOME=str(base / "cache"), CENTAUR_AGENT=str(omp), CENTAUR_IROH_LOCAL="1")

        def profile(case):
            env["XDG_STATE_HOME"] = str(base / case)
            return base / case / "centaur-acceptance" / ("live-draft-canvas-" + manifest["buildId"])

        def preflight():
            job = subprocess.run([launcher, "--preflight"], env=env, stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True, timeout=40)
            report = json.loads(job.stdout)
            assert (job.returncode == 0) == report["ready"], (job.returncode,report)
            return report

        legacy = profile("survivor")
        # The old bridge starts its own detached Host and exits on EOF, just like
        # closing the older frontend. A second window remains open through refusal.
        subprocess.run([old / "bin/centaur-gtk4-bridge", "--data-dir", legacy], env=env,
                       input=b"", stdout=subprocess.DEVNULL, timeout=12, check=True)
        lock = legacy / "session.lock"
        old_pid = int(lock.read_text().splitlines()[0])
        old_image = os.readlink(f"/proc/{old_pid}/exe")
        marker = legacy / "projects/preserved.txt"
        marker.write_bytes(b"previous workspace")
        try:
            audit.PROFILE = legacy.resolve()
            observed_runtime = audit.host_runtime(old_pid)
            assert isinstance(observed_runtime, dict) and observed_runtime["version"] == "19.3.0", observed_runtime
            with subprocess.Popen([old / "bin/centaur-gtk4-bridge", "--data-dir", legacy], env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as window:
                try:
                    rejected = preflight()
                    assert not rejected["ready"] and "incompatible" in rejected["message"], rejected
                    assert window.poll() is None and int(lock.read_text().splitlines()[0]) == old_pid
                    assert os.readlink(f"/proc/{old_pid}/exe") == old_image
                    assert marker.read_bytes() == b"previous workspace" and not (legacy/"diagnostics").exists()
                finally:
                    window.stdin.close()
                    window.wait(timeout=10)
        finally:
            subprocess.run([old / "bin/centaur-host", "--data-dir", legacy, "--stop"], env=env,
                           check=True, timeout=10, stdout=subprocess.DEVNULL)

        wrong_flags = profile("same-package-wrong-mode")
        with subprocess.Popen([candidate / "bin/centaur-host", "--data-dir", wrong_flags], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as other:
            try:
                deadline=time.monotonic()+8
                while not (wrong_flags/"session.lock").exists():
                    if other.poll() is not None or time.monotonic()>deadline:
                        raise RuntimeError("Test Host did not start")
                    time.sleep(.05)
                rejected_flags=preflight()
                assert not rejected_flags["ready"] and "incompatible" in rejected_flags["message"]
                assert other.poll() is None and not (wrong_flags/"diagnostics").exists()
            finally:
                other.terminate()
                other.wait(timeout=5)

        fresh = profile("matching")
        try:
            accepted = preflight()
            assert accepted["ready"] and accepted["frontendBuild"]==manifest["buildId"], accepted
            assert Path(accepted["frontendPackage"])==candidate and Path(accepted["frontendEntry"]).is_relative_to(candidate)
            services = Path(manifest["services"])/"bin"
            host = accepted["host"]
            assert Path(host["exe"]).parent==services and Path(accepted["bridgeExe"]).parent==services
            assert Path(host["profile"])==fresh and Path(accepted["timingDirectory"])==fresh/"diagnostics/creations"
            assert os.readlink(f"/proc/{host['pid']}/exe")==host["exe"]
            assert accepted["journalWritable"] and not list((fresh/"diagnostics/creations").iterdir())
            assert host["liveCanvas"] and host["checkerExecutable"] and accepted["omp"]["version"]=="19.3.0"
            again = preflight()
            assert again["ready"] and again["host"]["pid"]==host["pid"]
            assert not list((fresh/"projects").iterdir())
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_text(json.dumps(dict(legacyHostSurvived=True, oldHost=old_image, refused=rejected["message"],
                                           verifiedOldHostOMP=observed_runtime, wrongHostFlagsRefused=True,
                                           reusedMatchingHost=True, preflight=accepted),indent=2)+"\n")
            print("Existing older Host refused and preserved. Matched frontend, bridge and Host passed twice.")
        finally:
            subprocess.run([candidate / "bin/centaur-host", "--data-dir", fresh, "--stop"], env=env,
                           check=True, timeout=10, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    run(*(Path(arg).resolve() for arg in sys.argv[1:]))

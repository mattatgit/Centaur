"""Run on a disposable NixOS guest. Measure the actual download and test rollback as a normal user."""
import argparse
import collections
from functools import partial
import hashlib
import http.server
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading

import runtime


class Meter(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def copyfile(self, stream, output):
        kind = "nar" if self.path.startswith("/nar/") else "metadata"
        total = 0
        while block := stream.read(256 * 1024):
            output.write(block)
            total += len(block)
        with self.server.count_lock:
            self.server.counts[kind] += total
            if kind == "nar":
                self.server.nars.append(self.path)


def require_failure(fn):
    try:
        fn()
    except (ValueError, subprocess.CalledProcessError):
        return
    raise AssertionError("An expected failure completed successfully")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cache_dir", type=Path)
    p.add_argument("receipt", type=Path)
    p.add_argument("receipt_hash")
    p.add_argument("previous_root")
    p.add_argument("out", type=Path)
    args = p.parse_args()
    receipt = runtime.read_receipt(args.receipt, args.receipt_hash)
    prior = args.previous_root
    result = {"system":receipt["system"], "root":receipt["root"], "narHash":receipt["paths"][receipt["root"]]["narHash"]}
    require_failure(lambda: runtime.read_receipt(args.receipt, "0"*64))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        state = work / "managed/profile"
        invalid = work / "no-cache"
        invalid.mkdir()
        # Representative isolated preferences and OMP configuration. Treat these as opaque.
        settings = work / "centaur-settings.json"
        account = work / "omp-agent"
        account.mkdir(mode=0o700)
        settings.write_text('{"model":"fixture/keep-this-model"}')
        (account/"models.yml").write_text('{"providers":{}}')
        os.environ["PI_CODING_AGENT_DIR"] = str(account)
        def snapshot():
            return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in [settings, *sorted(account.glob("*"))] if p.is_file()}
        untouched = snapshot()
        def setup(role="host", configured=None, search="", cache=invalid.as_uri(), candidate=receipt):
            return runtime.install(role, configured, search, state, candidate, cache)

        assert setup("guest") == "guest" and not state.parent.exists()
        assert setup(configured=prior+"/bin/omp") == "configured"
        assert setup(search=prior+"/bin") == "external"
        assert setup(configured="/missing/existing/override") == "configured-unavailable"
        assert not state.parent.exists()
        require_failure(setup)
        assert not state.is_symlink()
        # Simulate an existing managed installation with the genuine previous upstream version
        # supplied by NixOS's signed binary cache. This is a test fixture only.
        runtime.set_profile(state, "--set", prior)
        old_generation = runtime.generation(state)
        old_hash = json.loads(runtime.nix("path-info", "--json", prior))[prior]["narHash"]
        assert "19.2.1" in runtime.command([str(state / "bin/omp"), "--version"])
        require_failure(setup)
        assert str(state.resolve()) == prior
        server = http.server.ThreadingHTTPServer(("127.0.0.1",0), partial(Meter, directory=args.cache_dir))
        server.counts, server.nars, server.count_lock = collections.Counter(), [], threading.Lock()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            # Same signature name, wrong public key bytes.
            bad_key = receipt["publicKey"].split(":")[0] + ":AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
            require_failure(lambda: setup(cache=url, candidate={**receipt, "publicKey":bad_key}))
            assert str(state.resolve()) == prior
            wrong_content = dict(receipt["paths"][receipt["root"]], narBytes=1)
            require_failure(lambda: setup(cache=url, candidate=dict(receipt, paths={**receipt["paths"], receipt["root"]:wrong_content})))
            roots_before = set(runtime.nix("path-info", "--all").splitlines())
            missing_paths = sorted(set(receipt["paths"]) - roots_before)
            missing = [receipt["paths"][path] for path in missing_paths]
            assert receipt["root"] not in roots_before
            with server.count_lock:
                server.counts.clear()
                server.nars.clear()
            assert setup(cache=url) == "installed"
            assert str(state.resolve()) == receipt["root"]
            with server.count_lock:
                result.update(downloadedNARBytes=server.counts["nar"], downloadedMetadataBytes=server.counts["metadata"],
                              narRequests=len(server.nars), uniqueNARs=len(set(server.nars)))
            result.update(addedStoreBytes=sum(r["narBytes"] for r in missing),
                          expectedNARBytes=sum(r["compressedBytes"] for r in missing),
                          fullStoreBytes=receipt["narBytes"], fullDownloadBytes=receipt["compressedBytes"])
            assert result["downloadedNARBytes"] == result["expectedNARBytes"] > 0
            allocated = runtime.command(["du", "-s", "-c", "-B1", "--", *missing_paths])
            result["addedPathAllocatedBytes"]=int(allocated.splitlines()[-1].split()[0])
            current_generation = runtime.generation(state)
            assert setup() == "already-installed" and runtime.generation(state) == current_generation
            assert runtime.rollback("guest", None, "", state, old_generation, prior, old_hash) == "guest"
            require_failure(lambda: runtime.rollback("host", None, "", state, old_generation, prior, "wrong"))
            assert runtime.generation(state) == current_generation
            assert runtime.rollback("host", None, "", state, old_generation, prior, old_hash) == "rolled-back"
            assert str(state.resolve()) == prior and "19.2.1" in runtime.command([str(state/"bin/omp"), "--version"])
            assert setup(cache=url) == "installed" and str(state.resolve()) == receipt["root"]
            fresh = work / "fresh/profile"
            assert runtime.discovered("host", None, "", fresh)[0] == "missing"
            assert runtime.install("host", None, "", fresh, receipt, url) == "installed"
            assert str(fresh.resolve()) == receipt["root"]
            # Independent empty store, so even already-shared libraries must cross the wire.
            with server.count_lock:
                server.counts.clear()
            cold = work / "cold-store"
            runtime.nix("copy", "--from", url, "--to", str(cold),
                        "--option", "trusted-public-keys", receipt["publicKey"], receipt["root"])
            runtime.nix("store", "verify", "--store", str(cold), "--recursive", "--sigs-needed", "1",
                        "--option", "trusted-public-keys", receipt["publicKey"], receipt["root"])
            with server.count_lock:
                result["emptyStoreDownloadNARBytes"]=server.counts["nar"]
            assert result["emptyStoreDownloadNARBytes"] == receipt["compressedBytes"]
            assert snapshot() == untouched
            result.update(disposableConfigPreserved=True, freshHostInstalled=True, rollbackFrom="19.3.0", rollbackTo="19.2.1", reapplied=True,
                          guestSkipped=True, existingDiscovered=True, cacheMissPreservedProfile=True,
                          wrongSignerRejected=True, wrongContentRejected=True, repeatKeptGeneration=True)
        finally:
            server.shutdown()
            thread.join()
            server.server_close()
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True)+"\n")


if __name__ == "__main__":
    main()

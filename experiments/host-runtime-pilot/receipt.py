"""Inventory the complete signed export, recording the exact content and upstream notices."""
import hashlib
import json
import os
from pathlib import Path
import sys

out, info, root = map(Path, sys.argv[1:4])
system = sys.argv[4]
def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()

public_key = (out / "public-key.txt").read_text().strip()
signer = public_key.split(":")[0]
paths = json.loads(info.read_text())
closure = {}
for path, original in sorted(paths.items()):
    narinfo = out / "cache" / (Path(path).name.split("-")[0] + ".narinfo")
    fields = {}
    for line in narinfo.read_text().splitlines():
        name, value = line.split(": ", 1)
        fields.setdefault(name, []).append(value)
    assert fields["StorePath"] == [path]
    assert any(sig.startswith(signer + ":") for sig in fields["Sig"])
    nar = out / "cache" / fields["URL"][0]
    assert nar.is_file() and nar.stat().st_size == int(fields["FileSize"][0])
    closure[path] = dict(narHash=original["narHash"], narBytes=original["narSize"],
                         compressedBytes=nar.stat().st_size, refs=sorted(original["references"]))
receipt = dict(version="19.3.0", system=system, upstream="828ffec8b1250c7da95df78d6ce27857ae9a8df7",
               run=int(os.environ["GITHUB_RUN_ID"]), attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),
               builder=os.environ["GITHUB_SHA"], root=str(root), publicKey=public_key,
               executableSHA256=digest(root / "bin/.omp-wrapped"), launcherSHA256=digest(root / "bin/omp"),
               notices={p.name:digest(p) for p in sorted((out / "notices").iterdir())},
               paths=closure, narBytes=sum(p["narBytes"] for p in closure.values()),
               compressedBytes=sum(p["compressedBytes"] for p in closure.values()))
(out / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
print(system, root, closure[str(root)]["narHash"], receipt["compressedBytes"])

"""Measure realised Nix outputs. Transfer uses local zstd NARs, not file lengths."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument("root", type=Path)
parser.add_argument("binary")
parser.add_argument("--baseline", type=Path, action="append", default=[])
parser.add_argument("--out", type=Path, required=True)
args = parser.parse_args()
root = args.root.resolve()

def closure(path):
    result = subprocess.check_output(["nix", "path-info", "--recursive", "--json", str(path)])
    return {name: meta["narSize"] for name, meta in json.loads(result).items()}

sizes = closure(root)
baselines = {str(path): set(closure(path)) for path in args.baseline}
with tempfile.TemporaryDirectory() as folder:
    subprocess.run(["nix", "copy", "--to", f"file://{folder}?compression=zstd", str(root)], check=True)
    compressed = {}
    for info in Path(folder).glob("*.narinfo"):
        fields = dict(line.split(": ", 1) for line in info.read_text().splitlines() if ": " in line)
        compressed[fields["StorePath"]] = int(fields["FileSize"])
    if sizes.keys() != compressed.keys():
        raise ValueError("Incomplete closure export")

def totals(paths):
    return dict(paths=len(paths), narBytes=sum(sizes[p] for p in paths),
                zstdBytes=sum(compressed[p] for p in paths))

data = dict(root=str(root), executableBytes=(root / args.binary).stat().st_size,
            closure=totals(sizes), package=totals([str(root)]),
            incremental={base: totals(sizes.keys() - paths) for base, paths in baselines.items()},
            dependencies={p: dict(narBytes=n, zstdBytes=compressed[p]) for p, n in sizes.items()})
args.out.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
print(json.dumps({k:v for k,v in data.items() if k != "dependencies"}))

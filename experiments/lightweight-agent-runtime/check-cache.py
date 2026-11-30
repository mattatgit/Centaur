"""Independently reproduce the Hydra and GNOME closure comparison from public cache metadata."""
import concurrent.futures
import json
from pathlib import Path
from urllib.request import urlopen

evidence = json.loads((Path(__file__).parent / "evidence/nixos-distribution.json").read_text())
graph = {}

def metadata(path):
    hash_part = Path(path).name.split("-", 1)[0]
    with urlopen(f"https://cache.nixos.org/{hash_part}.narinfo", timeout=45) as response:
        fields = dict(line.split(": ", 1) for line in response.read().decode().splitlines() if ": " in line)
    if fields["StorePath"] != path:
        raise ValueError("Unexpected store path")
    return path, (int(fields["NarSize"]), int(fields["FileSize"]),
                  ["/nix/store/" + name for name in fields.get("References", "").split()])

def closure(roots):
    result = set()
    pending = set(roots)
    while pending:
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            graph.update(pool.map(metadata, pending - graph.keys()))
        result.update(pending)
        pending = {ref for p in pending for ref in graph[p][2]} - result
    return result

def totals(paths):
    return {"paths": len(paths), "narBytes": sum(graph[p][0] for p in paths),
            "cacheFileBytes": sum(graph[p][1] for p in paths)}

for architecture, measured in evidence.items():
    roots = measured["desktopRoots"]
    desktop = closure([p for name, p in roots.items() if name != "omp"])
    package = closure([roots["omp"]])
    for key, paths in [("closure", package), ("aboveMatchedDesktop", package - desktop)]:
        result = totals(paths)
        if result != measured[key]:
            raise ValueError((architecture, key, result, measured[key]))
        print(architecture, key, result)

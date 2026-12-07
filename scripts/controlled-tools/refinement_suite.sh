#!/usr/bin/env bash
set -eu -o pipefail
python=$1 scripts=$2 candidate=$3 omp=$4 checker=$5 baseline=$6 checks=$7 render=$8 output=$9
"$checks" --out "$output/isolation-and-timing.json"
for fixture in small large; do
    "$python" -I "$scripts/compare.py" --refinement "$fixture" --baseline "$baseline" \
        --candidate "$candidate" --omp "$omp" --checker "$checker" --out "$output/$fixture.jsonl"
done
"$python" -I - "$scripts" "$render" "$output" <<'PY'
import copy,json,runpy,sys
from pathlib import Path
scripts, render, output = map(Path, sys.argv[1:])
compare=runpy.run_path(str(scripts/'precision.py'))['compare']
small=json.loads((scripts.parents[1]/'tests/fixtures/prompts/editor.json').read_bytes())
large=runpy.run_path(str(scripts/'editor_fixture.py'))['larger_editor'](small)
for name, original in [('small',small),('large',large)]:
    target=copy.deepcopy(original)
    target['files']['style.css']=target['files']['style.css'].replace('14px','16px')
    result=compare(render,output/('frames-'+name),original,target,target)
    print(name, result, flush=True)
    assert result['fontChangeVisibleInControl'] and result['rendered']=='matched'
PY

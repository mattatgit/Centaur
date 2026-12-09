#!/usr/bin/env bash
set -eu -o pipefail
python=$1 scripts=$2 candidate=$3 omp=$4 checker=$5 baseline=$6 checks=$7 render=$8 output=$9
"$python" -I -m unittest discover -s "$scripts/../../tests" -p test_benchmark_model_identity.py
"$python" -I "$scripts/canvas_gate.py" --bin-dir "$candidate" --omp "$omp" --checker "$checker" --view "${10}" --full-host "${11}" --out "$output/live-draft-canvas"
"$checks" --font-fidelity --view "${10}" --preview "$candidate/centaur-gtk4-preview" --render "$render" --out "$output/font-fidelity"
"$python" -I "$scripts/inspection_gate.py" --bin-dir "$candidate" --omp "$omp" --checker "$checker" --view "${10}" --out "$output/private-inspection"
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
live=runpy.run_path(str(scripts/'live.py'))['live_fixture']
fixtures=scripts.parents[1]/'tests/fixtures/prompts'
small=json.loads((fixtures/'editor.json').read_bytes())
row=next(row for row in json.loads((fixtures/'requests.json').read_bytes()) if row['name']=='correction')
large=runpy.run_path(str(scripts/'editor_fixture.py'))['larger_editor'](small)
for name, original in [('small',small),('large',large)]:
    fixture=live('correction',row,original,{})
    accepted=copy.deepcopy(original)
    accepted['files']['style.css']=accepted['files']['style.css'].replace('14px','16px')
    result=compare(render,output/('frames-'+name),original,fixture['expected'],accepted)
    print(name, result, flush=True)
    assert result['exactSource'] and result['fontChangeVisibleInControl'] and result['rendered']=='matched'
PY

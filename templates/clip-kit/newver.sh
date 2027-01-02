# rebuild + record the next plan version, then refresh briefs and bundles. Usage: newver.sh <version> "<note>" [clips for bundles, default all]
export PYTHONPATH=tools PYTHONUTF8=1; PY=.venv/Scripts/python.exe; N=__PROJECT__; D=projects/$N/derived
sed -i "s/^PLAN_VERSION = [0-9]*/PLAN_VERSION = $1/" $D/plan/build_plan.py; rm -f projects/$N/plan/briefs/SEG*.md
bash $D/plan/run.sh | tail -4; $PY -m studio plan compile $N > $D/log/compile.txt
$PY -m studio plan record-version $N --note "$2"; $PY -m studio plan validate $N --record | tail -1; $PY -m studio continuity check $N | tail -2 | head -1
for i in ${3:-1 2 3 4 5 6 7 8}; do $PY tools/segment_bundle.py $N $i >/dev/null & done; wait
$PY -c "import sys,json;sys.path.insert(0,'tools');from studio.planning.state import plan_fingerprint as f;print('PLAN_SHA',f(json.load(open('projects/$N/plan/shot-plan.json',encoding='utf-8'))))"

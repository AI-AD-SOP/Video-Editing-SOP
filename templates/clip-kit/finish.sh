# record the observed ending, present the segment, approve it under the delegation. Usage: finish.sh <n> <facts.json>
export PYTHONPATH=tools PYTHONUTF8=1; P=__PROJECT__; n=$1; PY=.venv/Scripts/python.exe
$PY -m studio continuity draft-observation $P $n --extract-frame | tail -1 | cut -c1-120
f=$($PY projects/$P/derived/observe.py $n $2) || exit 1
$PY -m studio continuity observe $P --file "$f" 2>&1 | tail -12 | cut -c1-400
$PY -m studio review present-segment $P $n 2>&1 | tail -14 | cut -c1-500
$PY -m studio review approve $P --delegated 2>&1 | tail -8 | cut -c1-500

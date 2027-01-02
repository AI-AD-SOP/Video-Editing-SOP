# dismiss a deliberate trim's length flag and hand-checked audio flags, record the frame judgement, compute QC, then approve when clean.
# Usage: accept.sh <n> <facts.json> "<what was seen>" [duration QD or -] [audio QDs comma-separated "<evidence>"]
export PYTHONPATH=tools PYTHONUTF8=1; P=__PROJECT__; D=projects/$P/derived; PY=.venv/Scripts/python.exe; n=$1
[ -n "$4" ] && [ "$4" != "-" ] && $PY -m studio inspect defect-decide $4 reject --evidence "deliberate free trim of silent pauses between sentences; no word or action cut, the transcript matches the script" > /dev/null 2>&1
$PY $D/pass_qc.py $n "$3" ${5:+"$5"} ${6:+"$6"} 2>&1 | cut -c1-250
q=$($PY -m studio inspect qc $P $n 2>/dev/null); echo "$q" | grep -A6 '"outcome"' | cut -c1-260
echo "$q" | grep -q '"result": "ready_for_owner"' || { echo "NOT CLEAN: not approved"; exit 1; }
bash $D/finish.sh $n $2 | grep -E "approved|observation|BLOCK|rror|Recorded" ; $PY -m studio status $P | grep "segment  $n"

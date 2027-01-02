# VOICE=1 in front = the shot has a talking face: edited with new speech, never picture-only.
# RETAKE=1 in front = film the shot again from the plan (no edit instruction used); the way to go for a talking face.
# One flawed shot: record + confirm the flaw, plan a picture-only single-shot edit, run it. Usage: fix_shot.sh <n> <from> <to> <shot> "<what is wrong>" "<edit instruction>" [max credits, default 400]
export PYTHONUTF8=1 PYTHONPATH=tools; P=__PROJECT__; F=projects/$P/derived; PY=.venv/Scripts/python.exe; n=$1; nn=$(printf %02d $n)
V=$(ls projects/$P/footage/seg-$nn/v*.mp4 | sort -V | tail -1 | grep -oE '[0-9]+\.mp4' | tr -dc '0-9\n' | sed 's/4$//')
ls -d $F/inspection/seg-$nn-v$V-* >/dev/null 2>&1 || $PY -m studio inspect segment $P $n > $F/log/insp$nn-$V.txt 2>&1
J=$F/log/find-$nn-$V-$4.json; $PY - "$J" "$2" "$3" "$4" "$5" <<'Q'
import json,sys
json.dump([{"description":sys.argv[5],"start":float(sys.argv[2]),"end":float(sys.argv[3]),"shot_ids":[sys.argv[4]],"severity":"major","confidence":"high"}],open(sys.argv[1],"w",encoding="utf-8"))
Q
Q=$($PY $F/qc_fail.py $n $V visual_artifacts $J "seen in the frames of v$V, $2-$3 s: $5" | grep -oE 'QD-[0-9]+' | tail -1); echo "v$V defect $Q"
$PY -m studio inspect qc $P $n > $F/log/qc$nn-$V.txt 2>&1; grep -m1 outcome $F/log/qc$nn-$V.txt
O=$F/log/rp-$nn-$Q.json; $PY -m studio inspect repair-plan $P $n --defects $Q $([ -z "$VOICE$RETAKE" ] && echo --picture-only) --single-shot > $O; grep -E '"(level|status|estimated_credits|interval|generate_seconds|blockers)"' -A2 $O | tr -d '\n ' | cut -c1-500; echo
grep -q '"proposed"' $O || { echo "plan not usable"; cat $O | head -40; exit 2; }
C=$(grep -oE '"(estimate_credits|credits)": [0-9.]+' $O | head -1 | grep -oE '[0-9.]+$'); [ -n "$C" ] && [ ${C%.*} -gt ${7:-400} ] && { echo "too expensive: $C"; exit 3; }
if [ -n "$RETAKE" ]; then $PY $F/repair_segment.py $n $(grep -oE 'RP-[0-9]+' $O | head -1) > $F/log/edit-$nn-$Q.txt 2>&1; else $PY $F/edit_segment.py $n $(grep -oE 'RP-[0-9]+' $O | head -1) "$6" ${VOICE:+"$VOICE"} > $F/log/edit-$nn-$Q.txt 2>&1; fi; tail -25 $F/log/edit-$nn-$Q.txt | cut -c1-500

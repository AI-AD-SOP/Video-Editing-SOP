# record + confirm a flaw on the newest version so a repair may start. Usage: flaw.sh <n> <from> <to> <shot> "<what is wrong>"
export PYTHONUTF8=1 PYTHONPATH=tools; P=__PROJECT__; F=projects/$P/derived; PY=.venv/Scripts/python.exe; n=$1; nn=$(printf %02d $n)
V=$(basename $(ls projects/$P/footage/seg-$nn/v*.mp4 | sort -V | tail -1) .mp4); V=${V#v}
ls -d $F/inspection/seg-$nn-v$V-* >/dev/null 2>&1 || $PY -m studio inspect segment $P $n > $F/log/insp$nn-$V.txt 2>&1
J=$F/log/find-$nn-$V-$4.json; $PY -c "import json,sys;a=sys.argv;json.dump([{'description':a[5],'start':float(a[2]),'end':float(a[3]),'shot_ids':[a[4]],'severity':'major','confidence':'high'}],open(a[1],'w',encoding='utf-8'))" $J "$2" "$3" "$4" "$5"
$PY $F/qc_fail.py $n $V visual_artifacts $J "seen in v$V, $2-$3 s: $5"
$PY -m studio inspect qc $P $n > $F/log/qc$nn-$V.txt 2>&1; grep -m1 outcome $F/log/qc$nn-$V.txt

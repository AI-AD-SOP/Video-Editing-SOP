# Film one stretch of a clip again (any number of shots). Usage: retake.sh <n> <from> <to> '<["S065","S066"]>' "<what is wrong / how it must look>" <max credits> <name>
export PYTHONUTF8=1 PYTHONPATH=tools; P=projects/__PROJECT__; D=$P/derived; PY=.venv/Scripts/python.exe; n=$1; nn=$(printf %02d $n); W=$D/work/c$n; mkdir -p $W
V=$(ls $P/footage/seg-$nn/v*.mp4 | sort -V | tail -1 | grep -oE '[0-9]+\.mp4' | tr -dc '0-9\n' | sed 's/4$//'); J=$D/log/find-$nn-$7.json
$PY -c "import json,sys;json.dump([{'description':sys.argv[1],'start':float(sys.argv[2]),'end':float(sys.argv[3]),'shot_ids':json.loads(sys.argv[4]),'severity':'major','confidence':'high'}],open(sys.argv[5],'w',encoding='utf-8'))" "$5" $2 $3 "$4" $J
ls -d $D/inspection/seg-$nn-v$V-* >/dev/null 2>&1 || $PY -m studio inspect segment __PROJECT__ $n > $D/log/insp$nn-$V.txt 2>&1
Q=$($PY $D/qc_fail.py $n $V visual_artifacts $J "seen in full-size frames of v$V" | grep -oE 'QD-[0-9]+' | tail -1); $PY -m studio inspect qc __PROJECT__ $n > $D/log/qc$nn-$V.txt 2>&1
O=$D/log/rp$nn-$7.json; $PY -m studio inspect repair-plan __PROJECT__ $n --defects $Q > $O; tr -d '\n ' < $O | cut -c1-260; echo
C=$(grep -oE '"estimate_credits": [0-9]+' $O | grep -oE '[0-9]+$'); R=$(grep -oE 'RP-[0-9]+' $O | head -1); [ -n "$C" ] && [ "$C" -le $6 ] || { echo "stopped at price $C"; exit 3; }
$PY $D/repair_segment.py $n $R ${8:+"$8"} > $D/log/rep$nn-$7.txt 2>&1; f=$(ls $D/repairs/$R/replacement-v*.mp4 2>/dev/null | tail -1); [ -n "$f" ] || { echo "not made"; tail -1 $D/log/rep$nn-$7.txt | cut -c1-400; exit 4; }
echo "$7 $f"; ffmpeg -v error -y -i $f -ac 1 -ar 16000 $W/$7.wav; $PY $D/voice.py $W/$7.wav | tail -3 | cut -c1-700; ffmpeg -v error -y -i $f -vf "fps=3,scale=300:-2,tile=6x4" -frames:v 1 $W/$7.png; ffmpeg -hide_banner -i $f -vf "select='gt(scene,0.2)',showinfo" -f null - 2>&1 | grep -oE "pts_time:[0-9.]+"

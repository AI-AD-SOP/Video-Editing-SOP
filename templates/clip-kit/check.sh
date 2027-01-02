# all checks on the newest version of one clip, side by side (about a minute). Usage: check.sh <n> [fps]
P=__PROJECT__; n=$1; nn=$(printf %02d $n); fps=${2:-4}; export PYTHONPATH=tools PYTHONUTF8=1; PY=.venv/Scripts/python.exe
f=$(ls projects/$P/footage/seg-$nn/v*.mp4 | sort -V | tail -1); echo "FILE $f"
O=projects/$P/derived/check/$nn; mkdir -p $O; rm -f $O/s_*.jpg
ffmpeg -v error -y -i "$f" -ac 1 -ar 16000 $O/a.wav
ffmpeg -v error -y -i "$f" -vf "fps=$fps,scale=240:-2,drawtext=text='%{pts\:hms}':fontsize=20:fontcolor=yellow:box=1:boxcolor=black:x=4:y=4:fontfile='C\:/Windows/Fonts/arial.ttf',tile=8x3" $O/s_%02d.jpg &
( $PY projects/$P/derived/voice.py $O/a.wav > $O/voice.txt 2>&1 ) &
( $PY -m studio inspect segment $P $n > $O/inspect.txt 2>&1 ) &
( ~/.earshot-venv/Scripts/python.exe - $O/a.wav > $O/ear.txt 2>/dev/null <<'Q'
import sys
from earshot import api
r=api.match(sys.argv[1],["a man talking","a woman talking","background music","a loud bang or crash","a high-pitched squeal","static hiss","a censor beep tone","an echoing room","factory machine hum","running water"])
print(r["summary"].split("Evidence")[0])
Q
) &
wait; ffprobe -v error -show_entries stream=codec_name,width,height,duration,r_frame_rate -of csv=p=0 "$f"
ffmpeg -hide_banner -i "$f" -vf "select='gt(scene,0.25)',showinfo" -an -f null - 2>&1 | grep -oE "pts_time:[0-9.]+" | cut -d: -f2 | tr '\n' ' '; echo "<- cuts"
ls $O; cat $O/voice.txt | tail -6; cut -c1-700 $O/ear.txt; grep -E '"severity"|"description"|outcome' $O/inspect.txt | head -30 | cut -c1-260

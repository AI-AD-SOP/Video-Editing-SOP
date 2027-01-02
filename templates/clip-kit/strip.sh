# contact strip of a stretch of a file. Usage: strip.sh <file> <from> <to> <fps> <out.jpg> [cols] [width]
ffmpeg -v error -y -ss $2 -t $(awk "BEGIN{print $3-$2}") -i "$1" -vf "fps=$4,scale=${7:-300}:-2,drawtext=text='%{pts\:hms\:$2}':fontsize=18:fontcolor=yellow:box=1:boxcolor=black:x=4:y=4:fontfile='C\:/Windows/Fonts/arial.ttf',tile=${6:-8}x3" -frames:v 1 "$5"

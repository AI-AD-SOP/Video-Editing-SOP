# reviews -> ready -> brief -> prompt -> generate (the pipeline's own gate blocks it when a review did not pass) -> all checks. Usage: go.sh <plan version> <clip>
export PYTHONPATH=tools PYTHONUTF8=1; D=projects/__PROJECT__/derived; nn=$(printf %02d $2)
[ -n "$READY" ] || bash $D/nextclip.sh $1 $2 > $D/log/next$nn.txt 2>&1; grep -E "issues|fail|BLOCK|refine" $D/log/next$nn.txt | head -8 | cut -c1-300
grep -q '^installed SEG'$nn $D/log/next$nn.txt || { echo 'NOT SENT: prompt not installed'; tail -5 $D/log/next$nn.txt; exit 1; }
.venv/Scripts/python.exe $D/gen_segment.py $2 > $D/log/gen$nn.txt 2>&1; tail -2 $D/log/gen$nn.txt | cut -c1-600
grep -q "^VERSION" $D/log/gen$nn.txt && bash $D/check.sh $2 2>&1 | grep -v 'severity\|\.jpg\|\.png\|\.wav$\|\.txt$' | cut -c1-2500

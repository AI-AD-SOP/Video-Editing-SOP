# After a plan version is reviewed: record reviews, mark ready, brief for the real model, prompt, show the gate. Usage: nextclip.sh <plan version> <clip>
export PYTHONPATH=tools PYTHONUTF8=1; P=__PROJECT__; D=projects/$P/derived; R=projects/$P/reviews; PY=.venv/Scripts/python.exe; v=$1; n=$2
$PY -m studio continuity brief $P 1 --provider revana | head -1   # record_reviews.sh reads the plan hash from clip 1's brief
for i in $(seq 1500); do [ -s $R/review-v$v-all.json ] && [ -s $R/continuity-v$v.json ] && break; sleep 1; done; sleep 10
bash $D/record_reviews.sh $v | grep -E "pass|fail|refine|revise|block" ; $PY -m studio plan ready $P 2>&1 | tail -3
$PY -m studio continuity brief $P $n --provider revana | head -6; $PY $D/claude_prompt.py $n 2>&1 | tail -3 | cut -c1-600
$PY -m studio continuity ready $P $n 2>&1 | grep -v "  pass\|not_applicable"

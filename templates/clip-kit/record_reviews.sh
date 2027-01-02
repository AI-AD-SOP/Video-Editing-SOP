# record the reviewers' result files for plan version $1 (their own verdicts, unchanged). Usage: record_reviews.sh <v>
export PYTHONPATH=tools PYTHONUTF8=1; P=__PROJECT__; R=projects/$P/reviews; PY=.venv/Scripts/python.exe; v=$1
for p in B C D E F G; do
  res=$($PY -c "import json;d=json.load(open('$R/review-v$v-all.json',encoding='utf-8'))['passes']['$p'];json.dump({'findings':d['findings']},open('$R/v$v-$p.json','w'));print(d['result'])")
  $PY -m studio plan review-record $P --pass $p --reviewer-type ai_independent --reviewer plan-reviewer --result $res --file $R/v$v-$p.json | tail -1; echo "$p $res"; rm $R/v$v-$p.json; done
sha=$($PY -c "import json;print(json.load(open('projects/$P/plan/briefs/SEG01.continuity.json',encoding='utf-8'))['sources']['plan_sha256'])")
res=$($PY -c "import json;print(json.load(open('$R/continuity-v$v.json',encoding='utf-8'))['result'])")
$PY -m studio continuity review-record $P --subject plan-v$v --subject-sha $sha --reviewer-type ai_independent --reviewer continuity-reviewer --result $res --file $R/continuity-v$v.json | tail -1; echo "continuity $res"

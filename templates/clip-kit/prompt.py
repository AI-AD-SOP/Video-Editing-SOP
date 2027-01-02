"""Print a segment's accepted prompt (from the first shot on). Usage: prompt.py <n> [full]"""
import json, sys
p = json.load(open(f"projects/__PROJECT__/plan/briefs/SEG{int(sys.argv[1]):02d}.prompt-override.json", encoding="utf-8"))["prompt"]
print(p if len(sys.argv) > 2 else p[:p.find("ALWAYS:")])

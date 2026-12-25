"""Report the scores a test wrote down for each graded commit, one per repeat."""
import json
import os
import sys

case = json.loads(sys.argv[1])[os.environ["HILL_CLIMBER_CANDIDATE"]]
if isinstance(case, list):
    case = {"scores": case}
repeat = int(os.environ["HILL_CLIMBER_SEED"]) % len(case["scores"])
print(json.dumps({"score": case["scores"][repeat], "gates": case.get("gates", {"tests": True})}))

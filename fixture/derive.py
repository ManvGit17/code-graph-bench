"""Fill in expected.json's per-function answers from its hand-written edge list.

Edit `functions` and `calls` in expected.json by hand, then run: python fixture/derive.py
"""
import json
from pathlib import Path

PATH = Path(__file__).with_name("expected.json")


def derive(lang):
    funcs, calls = lang["functions"], lang["calls"]
    for edge in calls:
        assert edge["from"] in funcs and edge["to"] in funcs, edge
    callers = {f: {e["from"] for e in calls if e["to"] == f} for f in funcs}
    callees = {f: {e["to"] for e in calls if e["from"] == f} for f in funcs}

    def reaches(start, target, seen=frozenset()):
        return any(c == target or (c not in seen and reaches(c, target, seen | {c}))
                   for c in callees[start])

    answers = {}
    for f in funcs:
        depth2 = callers[f] | {g for c in callers[f] for g in callers[c]}
        answers[f] = {
            "callers": sorted(callers[f]),
            "callees": sorted(callees[f]),
            "impact_depth2": sorted(depth2 - {f}),
            "tests_covering": sorted(t for t in lang["tests"] if reaches(t, f)),
        }
    return answers


data = json.loads(PATH.read_text(encoding="utf-8"))
for lang in data["languages"].values():
    lang["answers"] = derive(lang)
PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
print("wrote", PATH)

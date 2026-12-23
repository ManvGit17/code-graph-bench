"""Draw the 50 symbols to check by hand: fixed seed, spread over repos and symbol kinds.

15 are drawn from symbols where static and runtime truth list different callers, because
that is where errors hide. Test files are left out: nothing calls a test function.
The user re-checks 10 of the 50, also picked here.

Writes handcheck_symbols.csv. It deliberately does not show what either key says, so the
true callers can be listed from the source without being led by them.
"""
import csv
import random
import sys
from pathlib import Path

import common

HERE = Path(__file__).resolve().parent
SYMBOLS = HERE / "handcheck_symbols.csv"
TOTAL, FROM_DISAGREEMENTS, USER_CHECKS, SEED = 50, 15, 10, 20261218


def is_test_file(symbol_id):
    parts = symbol_id.split("::")[0].split("/")
    return any(p in ("tests", "testing") for p in parts) or parts[-1].startswith(("test_", "conftest"))


def callers(edges):
    result = {}
    for e in edges:
        result.setdefault(e["to"], set()).add(e["from"])
    return result


def draw(pool, count, chosen, rng):
    """Take `count` symbols, one (repo, kind) group at a time so every group gets some."""
    groups = {}
    for item in pool:
        if item[:2] not in chosen:
            groups.setdefault((item[0], item[2]), []).append(item)
    order = sorted(groups)
    for key in order:
        rng.shuffle(groups[key])
    taken = []
    while len(taken) < count and any(groups.values()):
        rng.shuffle(order)
        for key in order:
            if groups[key] and len(taken) < count:
                item = groups[key].pop()
                taken.append(item)
                chosen.add(item[:2])
    return taken


def main():
    if SYMBOLS.exists() and "--force" not in sys.argv:
        raise SystemExit(f"{SYMBOLS.name} exists; redrawing would discard the user's checks (--force)")
    everything, disagree = [], []
    for name in common.load_corpus():
        folder = common.TRUTH_DIR / name
        static = callers(common.read_jsonl(folder / "static.jsonl"))
        runtime = callers(common.read_jsonl(folder / "runtime.jsonl"))
        for s in common.read_jsonl(folder / "symbols.jsonl"):
            if is_test_file(s["id"]):
                continue
            item = (name, s["id"], s["kind"], s["line"])
            everything.append(item)
            if static.get(s["id"], set()) != runtime.get(s["id"], set()):
                disagree.append(item)
    rng, chosen = random.Random(SEED), set()
    rows = [(*i, "disagreement") for i in draw(disagree, FROM_DISAGREEMENTS, chosen, rng)]
    rows += [(*i, "any") for i in draw(everything, TOTAL - len(rows), chosen, rng)]
    user = set(rng.sample(range(len(rows)), min(USER_CHECKS, len(rows))))
    with open(SYMBOLS, "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["repo", "symbol", "kind", "line", "stratum", "user_check", "user_agrees", "user_notes"])
        for i, row in enumerate(sorted(rows)):
            out.writerow([*row, "yes" if i in user else "", "", ""])
    print(f"{len(rows)} symbols written to {SYMBOLS}")


if __name__ == "__main__":
    main()

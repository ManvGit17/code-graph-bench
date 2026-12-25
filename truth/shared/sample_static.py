"""Draw the 25 symbols of one language to check by hand (TypeScript, then Java).

As for Python: fixed seed, spread over repos and symbol kinds, test files left out, and a
share drawn from where errors hide. Runtime truth does not exist yet, so those 8 come from
symbols where static truth and a plain name search point at different files.
The user re-checks 5.

Writes truth/<language>/handcheck_symbols.csv. It deliberately shows neither the key's answer
nor which way the name search disagrees, so callers can be listed from the source.

    python truth/shared/sample_static.py typescript
    python truth/shared/sample_static.py java          (seed 20261224)
"""
import csv
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "python")]

import pipeline  # noqa: E402
from sample import callers, draw  # noqa: E402  (the Python sampler's drawing rules)

TOTAL, FROM_DISAGREEMENTS, USER_CHECKS = 25, 8, 5
SEEDS = {"typescript": 20261220, "java": 20261224}
SOURCES = {"typescript": (".ts", ".tsx", ".mts", ".cts"), "java": (".java",)}
TEST_FOLDERS = {"test", "tests", "__tests__", "runtime-tests"}


def is_test_file(symbol_id):
    parts = symbol_id.split("::")[0].split("/")
    name = parts[-1]
    return any(p in TEST_FOLDERS for p in parts[:-1]) or ".test." in name or ".spec." in name


def read_sources(root, suffixes):
    skip = {".git", "node_modules", "dist", "build", "coverage", "target"}
    texts = {}
    for path in sorted(Path(root).rglob("*")):
        rel = path.relative_to(root)
        if path.suffix in suffixes and path.is_file() and not skip & set(rel.parts):
            texts[rel.as_posix()] = path.read_text(encoding="utf-8-sig", errors="replace")
    return texts


def files_naming(symbol_id, texts, own_lines):
    """Files with something that looks like a call of this name, outside its own first line."""
    path, qualname = symbol_id.split("::")
    parts = re.sub(r"\(.*\)$", "", qualname).split(".")  # Java: `Lib.over(int)`
    name = parts[-2] if parts[-1] in ("constructor", "<init>") and len(parts) > 1 else parts[-1]
    call = re.compile(rf"(?<![\w$#]){re.escape(name)}\s*(\?\.)?\s*(<[^()\n]*>)?\(")
    return {rel for rel, text in texts.items()
            if any(call.search(line) for number, line in enumerate(text.split("\n"), 1)
                   if not (rel == path and number == own_lines))}


def main(language):
    target = HERE.parent / language / "handcheck_symbols.csv"
    if target.exists() and "--force" not in sys.argv:
        raise SystemExit(f"{target} exists; redrawing would discard the user's checks (--force)")
    everything, disagree = [], []
    for name, repo in pipeline.load_corpus(language).items():
        folder = pipeline.DATA / "truth" / language / name
        static = callers(pipeline.read_jsonl(folder / "static.jsonl"))
        texts = read_sources(pipeline.clone_dir(language, repo) / repo.get("root", ""), SOURCES[language])
        for s in pipeline.read_jsonl(folder / "symbols.jsonl"):
            if is_test_file(s["id"]):
                continue
            item = (name, s["id"], s["kind"], s["line"])
            everything.append(item)
            in_key = {caller.split("::")[0] for caller in static.get(s["id"], set())}
            if in_key != files_naming(s["id"], texts, s["line"]):
                disagree.append(item)
    rng, chosen = random.Random(SEEDS[language]), set()
    rows = [(*i, "disagreement") for i in draw(disagree, FROM_DISAGREEMENTS, chosen, rng)]
    rows += [(*i, "any") for i in draw(everything, TOTAL - len(rows), chosen, rng)]
    user = set(rng.sample(range(len(rows)), min(USER_CHECKS, len(rows))))
    with open(target, "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["repo", "symbol", "kind", "line", "stratum", "user_check", "user_agrees", "user_notes"])
        for i, row in enumerate(sorted(rows)):
            out.writerow([*row, "yes" if i in user else "", "", ""])
    print(f"{len(rows)} symbols written to {target} "
          f"({len(disagree)} of {len(everything)} symbols disagree with a name search)")


if __name__ == "__main__":
    main(sys.argv[1])

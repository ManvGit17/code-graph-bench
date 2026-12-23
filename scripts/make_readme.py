"""Fill the generated block of README.md from stored files. Nothing is typed by hand.

    python scripts/make_readme.py
"""
import gzip
import json
import tomllib
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
START, END = "<!-- generated:start -->", "<!-- generated:end -->"
LANGUAGES = {"python": "Python", "typescript": "TypeScript"}


def count(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return sum(1 for _ in f)


def block():
    lines = ["| language | repository | commit | symbols | static edges | questions asked |",
             "| --- | --- | --- | --- | --- | --- |"]
    totals = {}
    for language, title in LANGUAGES.items():
        queries = PROJECT / "track_a" / "queries" / f"{language}.meta.json"
        if not queries.exists():
            continue
        meta = json.loads(queries.read_text(encoding="utf-8"))
        with open(PROJECT / "corpus" / f"{language}.toml", "rb") as f:
            repos = tomllib.load(f)["repo"]
        rows = [json.loads(line) for line in (PROJECT / "track_a" / "queries" / f"{language}.jsonl")
                .read_text(encoding="utf-8").splitlines()]
        for repo in repos:
            folder = PROJECT / "truth" / "data" / language / repo["name"]
            asked = sum(len(r["questions"]) for r in rows if r["repo"] == repo["name"])
            lines.append(f"| {title} | {repo['name']} | `{repo['commit'][:12]}` | "
                         f"{count(folder / 'symbols.jsonl.gz')} | {count(folder / 'static.jsonl.gz')} | {asked} |")
        totals[language] = meta["questions"]
    lines += ["", "Results pages (generated): " + ", ".join(
        f"[{p.stem}](docs/results/{p.name})" for p in sorted((PROJECT / "docs" / "results").glob("*.md")))]
    return "\n".join(lines)


def main():
    readme = PROJECT / "README.md"
    text = readme.read_text(encoding="utf-8")
    start, end = text.index(START) + len(START), text.index(END)
    readme.write_text(text[:start] + "\n" + block() + "\n" + text[end:], encoding="utf-8", newline="\n")
    print("README.md updated")


if __name__ == "__main__":
    main()

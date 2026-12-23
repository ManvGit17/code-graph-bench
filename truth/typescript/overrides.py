"""Write which symbols implement or override a declared method: truth/data/typescript/
<repo>/overrides.jsonl.gz. A few seconds per repo; no language server.

    python truth/typescript/overrides.py
"""
import subprocess

import ts_static
from ts_static import pipeline


def position_of(listing):
    return {(rel, s["line"], s["col"]): s["id"]
            for rel, info in listing["files"].items() for s in info["symbols"]}


def overrides(root, work_dir):
    """Rows {declared, implementation} of symbol ids, for one source tree."""
    listing = ts_static.list_symbols(root, work_dir / "listing.json")
    out = work_dir / "overrides.json"
    subprocess.run(["node", str(ts_static.HERE / "list_overrides.js"), str(ts_static.TYPESCRIPT),
                    str(root), str(out)], check=True)
    at = position_of(listing)
    found = set()
    for pair in ts_static.json.loads(out.read_text(encoding="utf-8")):
        ids = [at.get((p["file"], p["line"], p["col"])) for p in (pair["declared"], pair["implementation"])]
        if all(ids) and ids[0] != ids[1]:
            found.add(tuple(ids))
    return [{"declared": d, "implementation": i} for d, i in sorted(found)]


def main():
    for name, repo in pipeline.load_corpus("typescript").items():
        work = pipeline.DATA / "work" / "overrides" / name
        rows = overrides(pipeline.clone_dir("typescript", repo), work)
        path = ts_static.TRUTH_DIR / name / "overrides.jsonl"
        pipeline.write_jsonl(path, rows)
        pipeline.publish("typescript", name, [path])
        print(f"{name}: {len(rows)} implementation pairs")


if __name__ == "__main__":
    main()

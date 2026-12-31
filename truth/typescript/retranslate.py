"""Work the runtime key out again from the stored recordings, after a change in ts_runtime.py's
naming rules. No test is run: D:\\cgb-data\\work\\truth-runtime keeps what the hook wrote.

    python truth/typescript/retranslate.py
"""
import collections
import json

import ts_runtime
import ts_static
import pipeline


def main():
    for name, repo in pipeline.load_corpus("typescript").items():
        work, out = pipeline.DATA / "work" / "truth-runtime" / pipeline.repo_key(repo), ts_static.TRUTH_DIR / name
        if not (out / "meta_runtime.json").exists():
            continue
        meta = json.loads((out / "meta_runtime.json").read_text(encoding="utf-8"))
        for source in ("hook.mjs", "instrument.js", "list_symbols.js"):  # what made the recording
            path = next(p for p in ts_runtime.SCRIPTS if p.name == source)
            if meta["scripts_sha256"][source] != pipeline.sha256_file(path):
                raise SystemExit(f"{name}: {source} has changed since the run; trace it again")
        sites = json.loads((work / "sites.json").read_text(encoding="utf-8"))
        edges, covering, notes = ts_runtime.translate(ts_runtime.read_raw(work / "raw"), ts_runtime.Names(sites))
        pipeline.write_jsonl(out / "runtime.jsonl", edges)
        pipeline.write_jsonl(out / "tests_covering.jsonl", covering)
        before = meta["counts"]["edges"]
        meta["counts"].update(edges=len(edges), functions_covered=len(covering), **notes, edges_by_kind=dict(
            collections.Counter(kind for e in edges for kind in e["kinds"])))
        meta["scripts_sha256"] = {p.name: pipeline.sha256_file(p) for p in ts_runtime.SCRIPTS}
        meta["retranslated"] = pipeline.now()
        pipeline.write_json(out / "meta_runtime.json", meta)
        pipeline.publish("typescript", name, [out / n for n in ts_runtime.OUTPUTS])
        print(f"{name}: {before} -> {len(edges)} edges; {notes['dropped']}; {len(notes['misplaced'])} misplaced")


if __name__ == "__main__":
    main()

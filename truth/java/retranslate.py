"""Work the runtime key out again from the stored recordings, after a change in java_runtime.py's
naming rules. No test is run: D:\\cgb-data\\work\\truth-runtime keeps what the agent wrote.

    python truth/java/retranslate.py
"""
import collections
import json

import java_runtime
import java_static
import pipeline


def main():
    for name, repo in pipeline.load_corpus("java").items():
        work, out = pipeline.DATA / "work" / "truth-runtime" / pipeline.repo_key(repo), java_static.TRUTH_DIR / name
        if not (out / "meta_runtime.json").exists():
            continue
        meta = json.loads((out / "meta_runtime.json").read_text(encoding="utf-8"))
        for source in ("Agent.java", "Hook.java", "ListSymbols.java"):  # what made the recording
            path = next(p for p in java_runtime.SCRIPTS if p.name == source)
            if meta["scripts_sha256"][source] != pipeline.sha256_file(path):
                raise SystemExit(f"{name}: {source} has changed since the run; trace it again")
        listing = json.loads((work / "listing.json").read_text(encoding="utf-8"))
        tests = {s["id"] for info in listing["files"].values() for s in info["symbols"] if s.get("test")}
        edges, covering, notes = java_runtime.translate(
            java_runtime.Raw(work / "raw"), java_runtime.Names(listing), tests)
        pipeline.write_jsonl(out / "runtime.jsonl", edges)
        pipeline.write_jsonl(out / "tests_covering.jsonl", covering)
        before = meta["counts"]["edges"]
        meta["counts"].update(edges=len(edges), functions_covered=len(covering), **notes, edges_by_kind=dict(
            collections.Counter(kind for e in edges for kind in e["kinds"])))
        meta["scripts_sha256"] = {p.name: pipeline.sha256_file(p) for p in java_runtime.SCRIPTS}
        meta["retranslated"] = pipeline.now()
        pipeline.write_json(out / "meta_runtime.json", meta)
        pipeline.publish("java", name, [out / n for n in java_runtime.OUTPUTS])
        print(f"{name}: {before} -> {len(edges)} edges")


if __name__ == "__main__":
    main()

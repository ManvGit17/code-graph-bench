"""The reasons in docs/results/typescript-keys.md, on a small made-up pair of keys."""
import gzip
import json

import compare_ts_keys

SOURCE = """\
api.f()
g()
next()
handler()
useIt()
outer((cb) => cb())
idle()
branch()
<Page />
xs.map(each)
"""


def test_each_difference_gets_its_reason(tmp_path):
    def edge(a, b, line, *kinds):
        return {"from": f"a.ts::{a}", "to": f"a.ts::{b}", "lines": [line], "kinds": list(kinds or ("call",))}

    files = {
        "static": [edge("t", "Base.f", 1), edge("t", "Api.g", 2), edge("t", "useIt", 5), edge("t.in", "t", 6),
                   edge("t", "t", 6), edge("t", "idle", 7), edge("t", "branch", 8), edge("t", "Page", 9, "jsx"),
                   edge("dead", "useIt", 5), edge("t", "both", 1)],
        "runtime": [edge("t", "Impl.f", 1), edge("t", "make.g", 2), edge("t", "layer.next", 3), edge("t", "real", 4),
                    edge("t", "x.useIt", 5), edge("t", "each", 10, "call", "via_external"), edge("t", "both", 1),
                    edge("t.in", "branch", 8), edge("t.in", "Page", 9), edge("t.in", "useIt", 5)],
        "overrides": [{"declared": "a.ts::Base.f", "implementation": "a.ts::Impl.f"}],
        "symbols": [], "tests_covering": []}
    (tmp_path / "r").mkdir()
    for name, rows in files.items():
        (tmp_path / "r" / f"{name}.jsonl.gz").write_bytes(gzip.compress("\n".join(map(json.dumps, rows)).encode()))
    (tmp_path / "r" / "no_body.json.gz").write_bytes(gzip.compress(b'["a.ts::Api.g"]'))
    (tmp_path / "a.ts").write_text(SOURCE, encoding="utf-8")
    keys = compare_ts_keys.Keys("r", tmp_path, tmp_path)

    def plain(found):
        return {(a.split("::")[1], b.split("::")[1]): why for (a, b), why in found.items()}

    assert plain(keys.runtime_only()) == {
        ("t", "Impl.f"): "override", ("t", "make.g"): "declared type", ("t", "layer.next"): "own name",
        ("t", "real"): "other name", ("t", "x.useIt"): "NOT EXPLAINED", ("t", "each"): "library",
        ("t.in", "branch"): "own name", ("t.in", "Page"): "own name", ("t.in", "useIt"): "own name"}
    assert plain(keys.static_only()) == {
        ("t", "Base.f"): "override", ("t", "Api.g"): "no body", ("t", "useIt"): "not from here",
        ("t.in", "t"): "own parameter", ("t", "t"): "own parameter", ("t", "idle"): "callee never ran",
        ("t", "branch"): "not from here", ("t", "Page"): "component", ("dead", "useIt"): "caller never ran"}

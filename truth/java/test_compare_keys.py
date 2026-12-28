"""The reasons in docs/results/java-keys.md, on a small made-up pair of keys."""
import gzip
import json

import compare_keys


def test_each_difference_gets_its_reason(tmp_path):
    def edge(a, b, line, *kinds):
        return {"from": a, "to": b, "lines": [line], "kinds": list(kinds or ("call",))}

    files = {
        "static": [edge("t", "Up.f", 1), edge("t", "both", 2), edge("t", "idle", 3), edge("dead", "both", 4),
                   edge("t", "Abs.g", 5), edge("t", "ref", 6, "reference"), edge("u", "both", 7)],
        "runtime": [edge("t", "Down.f", 1), edge("t", "both", 2), edge("t", "lib", 8, "call", "via_external"),
                    edge("t", "jdk", 2), edge("t", "x::Other.both", 2), edge("t", "New", 9, "ctor"), edge("t", "u", 10)],
        "overrides": [{"declared": "Up.f", "implementation": "Mid.f"}, {"declared": "Mid.f", "implementation": "Down.f"}],
        "symbols": [{"id": "Abs.g", "abstract": True}],
        "tests_covering": []}
    (tmp_path / "r").mkdir()
    for name, rows in files.items():
        (tmp_path / "r" / f"{name}.jsonl.gz").write_bytes(gzip.compress("\n".join(map(json.dumps, rows)).encode()))
    keys = compare_keys.Keys("r", tmp_path)
    assert {b: why for (_, b), why in keys.runtime_only().items()} == {
        "Down.f": "override", "lib": "library", "jdk": "outside type", "u": "outside type",
        "x::Other.both": "NOT EXPLAINED", "New": "NOT EXPLAINED"}
    assert keys.static_only() == {
        ("t", "Up.f"): "override", ("t", "idle"): "callee never ran", ("dead", "both"): "caller never ran",
        ("t", "Abs.g"): "abstract", ("t", "ref"): "reference", ("u", "both"): "not from here"}

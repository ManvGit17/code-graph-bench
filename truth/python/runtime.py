"""Runtime truth: run a repo's test suite twice, untraced then traced. Rules in docs/truth-python.md."""
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import common

HERE = Path(__file__).resolve().parent
SCRIPTS = [Path(__file__), Path(common.__file__), HERE / "trace_plugin.py"]
OUTPUTS = ("runtime.jsonl", "tests_covering.jsonl", "tests_collected.json")


def run_tests(root, python, out_dir, args, traced, timeout=3600):
    """One pytest run. Returns outcome per test, read from pytest's JUnit XML."""
    xml = out_dir / f"junit-{'traced' if traced else 'plain'}.xml"
    xml.unlink(missing_ok=True)
    env = {**os.environ, "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
    command = [str(python), "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:randomly",
               "-q", f"--junitxml={xml}", *args]
    if traced:
        env["PYTHONPATH"] = str(HERE)
        env["CGB_TRACE_ROOT"] = str(root)
        env["CGB_TRACE_OUT"] = str(out_dir)
        command[3:3] = ["-p", "trace_plugin"]
    code = subprocess.run(command, cwd=root, env=env, timeout=timeout).returncode
    if code not in (0, 1) or not xml.exists():  # 1 = some tests failed
        raise SystemExit(f"pytest did not run (exit code {code})")
    outcomes = {}
    for case in ET.parse(xml).getroot().iter("testcase"):
        name = f"{case.get('classname')}::{case.get('name')}"
        tags = {child.tag for child in case}
        outcomes[name] = ("failed" if tags & {"failure", "error"}
                          else "skipped" if "skipped" in tags else "passed")
    return outcomes


def count(outcomes):
    values = list(outcomes.values())
    return {k: values.count(k) for k in ("passed", "failed", "skipped")}


def trace(root, python, out_dir, repo, args=()):
    """Write runtime.jsonl, tests_covering.jsonl, pytest-summary.json and meta_runtime.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in OUTPUTS:
        (out_dir / name).unlink(missing_ok=True)
    run = common.Run(repo, root, python, SCRIPTS)
    plain = run_tests(root, python, out_dir, args, traced=False)
    traced = run_tests(root, python, out_dir, args, traced=True)
    differences = {name: [plain.get(name), traced.get(name)]
                   for name in sorted(plain.keys() | traced.keys())
                   if plain.get(name) != traced.get(name)}
    edges = common.read_jsonl(out_dir / "runtime.jsonl")
    if not edges:
        raise SystemExit("no edges recorded: the tracer saw no repo code")
    covered = common.read_jsonl(out_dir / "tests_covering.jsonl")
    summary = {"untraced": count(plain), "traced": count(traced), "differences": differences,
               "failed_untraced": sorted(n for n, v in plain.items() if v == "failed")}
    common.write_json(out_dir / "pytest-summary.json", summary)
    by_kind = {}
    for edge in edges:
        for kind in edge["kinds"]:
            by_kind[kind] = by_kind.get(kind, 0) + 1
    meta = run.finish(test_args=list(args), counts={
        "edges": len(edges), "edges_by_kind": by_kind, "functions_covered": len(covered),
        "tests": summary["traced"]})
    common.write_json(out_dir / "meta_runtime.json", meta)
    print(f"untraced {summary['untraced']}")
    print(f"traced   {summary['traced']}; {len(differences)} differences")
    print(f"{len(edges)} edges, {meta['wall_seconds']}s, peak {meta['peak_memory_mb']} MB")


def run_one(repo, force):
    out = common.TRUTH_DIR / repo["name"]
    files = [out / n for n in ("runtime.jsonl", "tests_covering.jsonl", "pytest-summary.json",
                               "meta_runtime.json")]
    if not force and all(f.exists() for f in files):
        if json.loads(files[-1].read_text(encoding="utf-8"))["commit"] == repo["commit"]:
            print("already done (use -Force to redo)")
            return
    python = common.venv_python(common.VENV_DIR / common.repo_key(repo))
    trace(common.clone_dir(repo), python, out, repo, repo.get("test_args", []))
    common.publish(repo["name"], files)


if __name__ == "__main__":
    common.drive(Path(__file__).resolve(), "runtime", run_one)

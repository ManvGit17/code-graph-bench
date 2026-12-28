"""The harder draft: the same grading gate as the first tasks, and the rules it was drawn by."""
import hashlib
import json
from pathlib import Path

import grade
import hard_calls
import make_hard_tasks as hard
import make_tasks
import truth

HERE = Path(__file__).resolve().parent
TASKS = [json.loads(line) for line in hard.OUT.read_text(encoding="utf-8").splitlines()]


def reply(items):
    return "ANSWER\n" + "\n".join(items) + "\nEND\nTOOL CALLS\nRead: 1\nEND\n"


def test_known_correct_scores_one_and_known_wrong_scores_zero():
    loaded = {(t["repo"], t["language"]): None for t in TASKS}
    for repo, language in loaded:
        loaded[repo, language] = truth.load(repo, language=language)
    for t in TASKS:
        symbols, keys = loaded[t["repo"], t["language"]]
        expected = sorted(make_tasks.expected_for(t, keys["static"]))
        assert len(expected) == t["n_expected"]
        got = grade.grade(t, "baseline", reply(expected), symbols, keys)["by_key"]["static"]
        assert (got["precision"], got["recall"], got["success"]) == (1.0, 1.0, True), t["task_id"]
        got = grade.grade(t, "baseline", reply(["nowhere/x.py::nothing"]), symbols, keys)["by_key"]["static"]
        assert got["right"] == 0 and got["success"] is False, t["task_id"]


def test_every_task_is_new_and_hard():
    first = {json.loads(line)["symbol"] for line in (HERE / "tasks.jsonl").read_text(encoding="utf-8").splitlines()}
    assert len({t["task_id"] for t in TASKS}) == len(TASKS)
    for t in TASKS:
        assert t["symbol"] not in first | make_tasks.used_by_track_a(t["language"]) | set(hard.REJECTED)
        assert t["hard"]["files"] >= hard.MIN_FILES
        assert t["hard"]["same_name"] >= hard.SAME_NAME or t["hard"]["lines_per_answer"] >= hard.NOISE
        assert not (t["question"] == "tests" and t["language"] == "typescript")


def test_the_order_has_every_call_once_and_the_gate_first():
    calls = json.loads(hard_calls.ORDER.read_text(encoding="utf-8"))["calls"]
    assert len({c["call_id"] for c in calls}) == len(calls) == len(TASKS) * len(make_tasks.ARMS)
    assert [c["arm"] for c in calls[:5]] == ["baseline"] * 5 and all(c["stage"] == "gate" for c in calls[:5])
    assert all(c["task_id"].startswith("hard-h3-") for c in calls[:5])


def test_nothing_registered_has_changed():
    registered = json.loads(hard_calls.REGISTERED.read_text(encoding="utf-8"))["files"]
    for name, sha in registered.items():
        assert hashlib.sha256((HERE / name).read_bytes()).hexdigest() == sha, name

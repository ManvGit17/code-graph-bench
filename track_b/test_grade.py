"""The grading gate for Track B: a reply made from the key scores 1, a made-up one scores 0."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import grade  # noqa: E402
import make_tasks  # noqa: E402
import truth  # noqa: E402

TASKS = [json.loads(line) for line in (HERE / "tasks.jsonl").read_text(encoding="utf-8").splitlines()]
LOADED = {}


def loaded(task):
    key = (task["language"], task["repo"])
    if key not in LOADED:
        LOADED[key] = truth.load(task["repo"], language=task["language"])
    return LOADED[key]  # (symbols, {key name: Truth})


def reply(items, tools="Read: 2"):
    return "I looked.\n\nANSWER\n" + "\n".join(items) + f"\nEND\nTOOL CALLS\n{tools}\nEND\n"


def test_a_reply_made_from_a_key_scores_one_against_that_key_for_every_task():
    for task in TASKS:
        symbols, keys = loaded(task)
        for name, key in keys.items():
            items = sorted(make_tasks.expected_for(task, key))
            if not items:
                continue  # the runtime key has nothing to expect for this task
            result = grade.grade(task, "baseline", reply(items), symbols, keys)["by_key"][name]
            assert (result["precision"], result["recall"], result["success"]) == (1.0, 1.0, True), (task["task_id"], name)


def test_python_is_graded_against_both_keys_and_typescript_against_one():
    for task in TASKS:
        symbols, keys = loaded(task)
        got = grade.grade(task, "baseline", reply(["x::y"]), symbols, keys)["by_key"]
        assert set(got) == ({"static", "runtime"} if task["language"] == "python" else {"static"})


def test_a_made_up_reply_scores_zero_for_every_task_and_key():
    for task in TASKS:
        symbols, keys = loaded(task)
        by_key = grade.grade(task, "baseline", reply(["nowhere/x.py::nothing", "nowhere/y.py::never"]), symbols, keys)["by_key"]
        for name, result in by_key.items():
            assert result["right"] == 0 and result["success"] in (False, None) and result["emitted"] == 2, (task["task_id"], name)


def test_the_first_pilot_task_is_the_case_that_led_to_amendment_1():
    """The static key lists one affected function; the runtime key lists five. A reply of five
    fails the static key and passes the runtime key."""
    task = next(t for t in TASKS if t["task_id"] == "requests-impact2-17")
    symbols, keys = loaded(task)
    five = sorted(make_tasks.expected_for(task, keys["runtime"]))
    assert len(five) == 5
    got = grade.grade(task, "baseline", reply(five), symbols, keys)["by_key"]
    assert got["static"]["success"] is False and got["static"]["precision"] == 0.2
    assert got["runtime"]["success"] is True


def test_top_level_callers_are_read_as_track_a_reads_them():
    """Amendment 3: a module the key lists is neither right nor wrong; one it does not list is wrong."""
    task = next(t for t in TASKS if t["task_id"] == "h3-callers-33")
    symbols, keys = loaded(task)
    right = sorted(make_tasks.expected_for(task, keys["static"]))
    listed = sorted(keys["static"].answer("callers", task["symbol"], "module"))
    assert listed and all(m.endswith("::<module>") for m in listed)
    got = grade.grade(task, "baseline", reply(right + listed), symbols, keys)["by_key"]["static"]
    assert (got["precision"], got["recall"]) == (1.0, 1.0)
    for wrong in ("src/h3.ts::<module>", "src/nowhere.ts::<module>"):
        got = grade.grade(task, "baseline", reply(right + [wrong]), symbols, keys)["by_key"]["static"]
        assert got["precision"] < 1.0, wrong


def test_no_answer_block_is_a_failure_and_not_a_crash():
    task = TASKS[0]
    symbols, keys = loaded(task)
    for text in ("", "no blocks here", "ANSWER\nEND\n", "ANSWER\n" + "x::y"):
        result = grade.grade(task, "baseline", text, symbols, keys)
        assert result["status"] == "no_answer" and result["by_key"]["static"]["success"] is False


def test_half_the_answer_with_nothing_extra_fails_on_recall():
    task = next(t for t in TASKS if t["n_expected"] >= 4)
    symbols, keys = loaded(task)
    items = sorted(make_tasks.expected_for(task, keys["static"]))
    result = grade.grade(task, "baseline", reply(items[: len(items) // 2]), symbols, keys)["by_key"]["static"]
    assert result["precision"] == 1.0 and result["recall"] < 0.8 and result["success"] is False


def test_names_are_cleaned_before_matching():
    task = next(t for t in TASKS if t["question"] == "callers" and t["n_expected"] == 1)
    symbols, keys = loaded(task)
    only = next(iter(make_tasks.expected_for(task, keys["static"])))
    for dressed in (f"- `{only}`", f"1. {only}", "./" + only, only.replace("/", "\\")):
        assert grade.grade(task, "baseline", reply([dressed]), symbols, keys)["by_key"]["static"]["success"], dressed


def test_adherence():
    assert grade.adherence("baseline", ["read", "grep"]) == "ok"
    assert grade.adherence("baseline", ["read", "bash"]) == "forbidden_tool"
    assert grade.adherence("baseline", ["mcp__gitnexus__query"]) == "forbidden_tool"
    assert grade.adherence("gitnexus", ["read", "mcp__gitnexus__query"]) == "ok"
    assert grade.adherence("gitnexus", ["read", "grep"]) == "tool_not_used"
    assert grade.adherence("gitnexus", ["mcp__gitnexus__query", "mcp__serena__find_symbol"]) == "forbidden_tool"
    assert grade.adherence("codebase-memory-mcp", ["mcp__codebase-memory-mcp__search_graph"]) == "ok"
    assert grade.adherence("codegraph", ["read", "grep", "mcp__terminal__list_terminal_tabs"]) == "forbidden_tool"
    assert grade.adherence("gitnexus", ["grep", "toolsearch", "mcp__gitnexus__impact"]) == "ok"
    assert grade.adherence("baseline", ["read", "toolsearch"]) == "forbidden_tool"
    assert grade.adherence("serena", ["read", "mcp__serena__find_symbol"]) == "ok"


def test_the_order_is_fixed_and_complete():
    order = json.loads((HERE / "run_order.json").read_text(encoding="utf-8"))["calls"]
    assert len({c["call_id"] for c in order}) == len(order)
    assert all(c["arm"] != "prism" for c in order)
    for task in TASKS:  # every task has all repeats, and every supported arm in each
        for repeat in (1, 2, 3):
            arms = [c["arm"] for c in order if c["task_id"] == task["task_id"] and c["repeat"] == repeat]
            assert len(arms) == 8 and len(set(arms)) == len(arms)

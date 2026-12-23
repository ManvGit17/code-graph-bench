"""Mutant copies and their scoring (plan, section 8)."""
import invariance
import mutate
import truth


def package(tmp_path, body):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_bytes(b"")
    (tmp_path / "pkg" / "a.py").write_bytes(body.encode())
    (tmp_path / "use.py").write_bytes(b"from pkg.a import twice\n\n\ndef go():\n    return twice(2)\n")
    return mutate.Repo(tmp_path)


def test_edits_count_columns_in_utf16_units():
    text = 'x = "\U0001F600"; old()\n'
    start = len(text.split("old")[0].encode("utf-16-le")) // 2
    assert mutate.apply_edits(text, [(0, start, 0, start + 3, "new")]) == 'x = "\U0001F600"; new()\n'


def test_move_takes_the_function_and_its_imports(tmp_path):
    repo = package(tmp_path, "from math import floor\nimport os\n\n\ndef twice(x):\n    return floor(x) * 2\n")
    change = mutate.plan_move(repo, "pkg/a.py::twice")
    assert change["new"] == "pkg/_moved_twice.py::twice"
    moved = change["create"]["pkg/_moved_twice.py"]
    assert "from math import floor" in moved and "import os" not in moved
    old = mutate.apply_edits((tmp_path / "pkg" / "a.py").read_bytes().decode(), change["edits"]["pkg/a.py"])
    assert old == "from math import floor\nimport os\n\n\nfrom ._moved_twice import twice\n"


def test_a_function_using_its_module_is_not_moved(tmp_path):
    repo = package(tmp_path, "TWO = 2\n\n\ndef twice(x):\n    return x * TWO\n")
    assert "TWO" in mutate.plan_move(repo, "pkg/a.py::twice")


def test_a_name_left_behind_is_reported(tmp_path):
    repo = package(tmp_path, 'def twice(x):\n    return x * 2\n\n\nNAMES = ["twice"]\n')
    only_the_definition = {"pkg/a.py": {(0, 4, 0, 9, "double")}}
    assert mutate.leftover(repo, "twice", only_the_definition) is not None


def test_halving_takes_out_only_what_breaks():
    kept, out = mutate.passing(list(range(8)), lambda subset: 5 not in subset)
    assert out == [5] and kept == [0, 1, 2, 3, 4, 6, 7]


def test_an_answer_that_follows_the_code_is_the_same():
    edges = [{"from": "a.py::go", "to": "a.py::f", "kinds": ["call"]}]
    rename = invariance.renamer([{"old": "a.py::f", "new": "a.py::g"}])
    old_key, new_key = truth.Truth(edges), invariance.mapped_key(edges, rename, set())
    before = {"question": "callers", "symbol": "a.py::f", "status": "ok",
              "answer": ["a.py::go"], "unmapped": []}
    after = dict(before, symbol="a.py::g")
    assert invariance.compare(before, after, old_key, new_key, rename)["same"]
    lost = invariance.compare(before, dict(after, status="not_found"), old_key, new_key, rename)
    assert not lost["same"] and lost["overlap"] == 0 and lost["after"] == [0, 0, 1]


def test_a_guarded_import_brings_what_its_guard_needs(tmp_path):
    repo = package(tmp_path, "import typing\n\nif typing.TYPE_CHECKING:\n    import os\n\n\n"
                             "def twice(x: os.PathLike) -> int:\n    return 2\n")
    moved = mutate.plan_move(repo, "pkg/a.py::twice")["create"]["pkg/_moved_twice.py"]
    assert moved.index("import typing") < moved.index("if typing.TYPE_CHECKING")

"""The grading gate (plan, section 5): known-right scores 1, known-wrong 0, before any tool.

    D:\\cgb-data\\venvs\\fixture\\Scripts\\python.exe -m pytest track_a adapters
"""
import pytest

import mapping
import score
import truth
from adapters_path import Ref

REPOS = ("requests", "click", "attrs", "httpx")


def answers(keys, symbols, make):
    """One record per symbol and question, with the answer built by make(key, q, symbol)."""
    by_kind = {s["id"]: s["kind"] for s in symbols}
    records = []
    for symbol, kind in sorted(by_kind.items())[::7]:
        for question in ("callers", "impact2") if kind == "class" else score.QUESTIONS:
            records.append({"repo": "r", "symbol": symbol, "question": question, "status": "ok",
                            "answer": sorted(make(keys, question, symbol)), "unmapped": []})
    return records


@pytest.fixture(scope="module", params=REPOS)
def real(request):
    return truth.load(request.param)


@pytest.mark.parametrize("key", truth.KEYS)
def test_key_fed_back_scores_one(real, key):
    symbols, keys = real
    records = answers(keys[key], symbols, lambda k, q, s: k.answer(q, s))
    for question in score.QUESTIONS:
        cell = score.summarize([r for r in records if r["question"] == question],
                               {"r": keys}, key, 1)
        assert cell["precision"] == 1.0 and cell["recall"] == 1.0, (question, cell)


@pytest.mark.parametrize("key", truth.KEYS)
def test_wrong_answers_score_zero(real, key):
    symbols, keys = real
    records = answers(keys[key], symbols, lambda k, q, s: {"tests/nowhere.py::test_no_such_function"})
    for question in score.QUESTIONS:
        cell = score.summarize([r for r in records if r["question"] == question],
                               {"r": keys}, key, 1)
        assert cell["precision"] == 0.0 and cell["recall"] == 0.0, (question, cell)


def small():
    edge = lambda a, b, *kinds: {"from": a, "to": b, "kinds": list(kinds or ["call"])}
    key = truth.Truth([edge("a.py::f", "a.py::x"), edge("a.py::g", "a.py::x"),
                       edge("a.py::<module>", "a.py::x", "module"), edge("a.py::x", "a.py::x")])
    return {"r": {"static": key}}


def cell(answer, status="ok", unmapped=()):
    record = {"repo": "r", "symbol": "a.py::x", "question": "callers", "status": status,
              "answer": answer, "unmapped": list(unmapped)}
    return score.summarize([record], small(), "static", 1)


def test_half_right():
    got = cell(["a.py::f", "a.py::h"])
    assert (got["precision"], got["recall"]) == (0.5, 0.5)


def test_empty_answer_has_no_precision():
    got = cell([])
    assert got["precision"] is None and got["recall"] == 0.0 and got["empty_answers"] == 1


def test_other_kinds_and_self_are_neither_right_nor_wrong():
    got = cell(["a.py::f", "a.py::g", "a.py::<module>", "a.py::x"])
    assert (got["precision"], got["recall"], got["emitted"]) == (1.0, 1.0, 2)


def test_unmapped_is_wrong():
    got = cell(["a.py::f"], unmapped=["something"])
    assert got["precision"] == 0.5


def test_errors_count_only_in_recall_all_asked():
    got = cell([], status="error")
    assert got["recall"] is None and got["recall_all_asked"] == 0.0 and got["error"] == 1


def test_mapping():
    symbols = [{"id": "src/p/m.py::C", "kind": "class", "start": 1, "end": 9},
               {"id": "src/p/m.py::C.run", "kind": "method", "start": 2, "end": 4},
               {"id": "src/p/m.py::D.run", "kind": "method", "start": 6, "end": 9},
               {"id": "src/p/n.py::go", "kind": "function", "start": 1, "end": 2}]
    index = mapping.Index(symbols, "D:\\repo")
    node = index.node
    assert node(Ref("D:/repo/src/p/m.py", "run", 7)) == "src/p/m.py::D.run"
    assert node(Ref("src/p/m.py", "C::run", 0)) == "src/p/m.py::C.run"
    assert node(Ref("src/p/m.py", "run", 0)) is None          # two of them, no line
    assert node(Ref("src/p/m.py", "", 3)) == "src/p/m.py::C.run"
    assert node(Ref("src/p/m.py", "", 5)) == "src/p/m.py::<module>"  # a class body
    assert node(Ref("src/p/m.py", "m.py", 1)) == "src/p/m.py::<module>"
    assert node(Ref("", "src.p.m.C.run")) == "src/p/m.py::C.run"
    assert node(Ref("", "p.n.go")) == "src/p/n.py::go"
    assert node(Ref("", "go")) == "src/p/n.py::go"
    assert node(Ref("", "run")) is None
    assert node(Ref("other.py", "go")) is None


def test_constructing_the_class_is_neutral_when_asked_about_its_init():
    edges = [{"from": "a.py::f", "to": "a.py::C", "kinds": ["ctor"]},
             {"from": "a.py::D.__init__", "to": "a.py::C.__init__", "kinds": ["call"]}]
    record = {"question": "callers", "symbol": "a.py::C.__init__",
              "answer": ["a.py::D.__init__", "a.py::f", "a.py::g"]}
    answer, expected = score.adjusted(record, truth.Truth(edges))
    assert expected == {"a.py::D.__init__"}
    assert answer == {"a.py::D.__init__", "a.py::g"}


def test_reading_a_property_is_scored_apart():
    edges = [{"from": "a.py::f", "to": "a.py::C.text", "kinds": ["call"]},
             {"from": "a.py::g", "to": "a.py::f", "kinds": ["call"]}]
    key = truth.Truth(edges, properties={"a.py::C.text"})
    assert key.answer("callers", "a.py::C.text") == set()
    assert key.answer("callers", "a.py::C.text", "property") == {"a.py::f"}
    for question, answer in (("callers", ["a.py::f"]), ("impact2", ["a.py::f", "a.py::g"])):
        record = {"question": question, "symbol": "a.py::C.text", "answer": answer}
        assert score.adjusted(record, key) == (set(), set())


def typescript_key(overrides=()):
    edges = [("a.ts::use", "a.ts::Base.run", ["call"]),
             ("a.test.ts::<module>", "a.ts::use", ["module"]),
             ("b.ts::View", "a.ts::use", ["jsx"]),
             ("a.ts::Impl.run", "a.ts::helper", ["call"])]
    rows = [{"from": a, "to": b, "kinds": k} for a, b, k in edges]
    return truth.Truth(rows, language="typescript",
                       overrides=[{"declared": d, "implementation": i} for d, i in overrides])


def judged(key, question, symbol, *answer):
    record = {"question": question, "symbol": symbol, "answer": list(answer), "unmapped": []}
    return score.judge(record, key, None)  # right, emitted, expected


def test_typescript_tests_are_answered_by_file():
    key = typescript_key()
    # Two nodes of one test file count once; a node outside the tests does not count at all.
    assert judged(key, "tests", "a.ts::use", "a.test.ts::<module>", "a.test.ts::helper",
                  "a.ts::use2") == (1, 1, 1)
    assert judged(key, "tests", "a.ts::Base.run", "a.test.ts::<module>") == (1, 1, 1)


def test_typescript_jsx_edges_are_scored_apart():
    key = typescript_key()
    assert key.answer("callers", "a.ts::use") == set()
    assert judged(key, "callers", "a.ts::use", "b.ts::View") == (0, 0, 0)


def test_typescript_implementations_are_neutral():
    key = typescript_key(overrides=[("a.ts::Base.run", "a.ts::Impl.run")])
    assert judged(key, "callees", "a.ts::use", "a.ts::Base.run", "a.ts::Impl.run") == (1, 1, 1)
    assert judged(key, "callees", "a.ts::use", "a.ts::Other.run") == (0, 1, 1)
    # Asked about the implementation, a caller of the declared method is neither.
    assert judged(key, "callers", "a.ts::Impl.run", "a.ts::use") == (0, 0, 0)
    assert judged(typescript_key(), "callers", "a.ts::Impl.run", "a.ts::use") == (0, 1, 0)


def test_typescript_constructor_answers_given_for_the_class_are_neutral():
    key = truth.Truth([{"from": "a.ts::make", "to": "a.ts::C", "kinds": ["ctor"]}], language="typescript")
    assert judged(key, "callers", "a.ts::C.constructor", "a.ts::make") == (0, 0, 0)


def test_typescript_names_map_to_nodes():
    symbols = [{"id": "src/a/index.ts::C.run", "kind": "method", "line": 3, "start": 3, "end": 5}]
    index = mapping.Index(symbols, "/r")
    index.add_files(["test/x.test.ts"])
    index.add_variables("test/x.test.ts", b"export const app = make()\n  const local = 1\n")
    assert index.node(Ref(name="src.a.C.run")) == "src/a/index.ts::C.run"  # index.ts is its folder
    assert index.node(Ref("/r/src/a/index.ts", "C::run", 3)) == "src/a/index.ts::C.run"
    assert index.node(Ref("test/x.test.ts", "test:adds two@L5", 5)) == "test/x.test.ts::<module>"
    assert index.node(Ref("test/x.test.ts", "nothing")) is None  # no line: nothing to fold into
    assert index.module_variable(Ref("test/x.test.ts", "app", 1)) == "test/x.test.ts::<module>"
    assert index.module_variable(Ref("test/x.test.ts", "local", 2)) is None


def test_typescript_finer_nodes_fold_into_the_code_around_them():
    symbols = [{"id": "a.ts::make", "kind": "function", "line": 1, "start": 1, "end": 9},
               {"id": "a.ts::make.inner", "kind": "function", "line": 3, "start": 3, "end": 4}]
    index = mapping.Index(symbols, "/r")
    index.add_files(["a.ts", "b.jsx"])
    index.add_variables("a.ts", b"const store = create()\n")
    # A node the key folds (an object-literal method on line 7) is the function holding the line.
    assert index.node(Ref("a.ts", "make.then", 7)) == "a.ts::make"
    assert index.node(Ref("a.ts", "inner", 3)) == "a.ts::make.inner"
    assert index.node(Ref("a.ts", "then", 7), fold=False) is None
    assert index.is_folded(Ref("a.ts", "then", 7))
    assert not index.is_folded(Ref("a.ts", "store", 1))  # a variable stays a wrong answer
    assert index.outside(Ref("b.jsx", "App", 1)) and not index.outside(Ref("a.ts", "make", 1))
    assert index.node(Ref(name="a.make.inner")) == "a.ts::make.inner"
    assert index.node(Ref(name="a.inner")) == "a.ts::make.inner"  # the tool left the outer function out


def test_typescript_folded_names_are_the_function_holding_them():
    symbols = [{"id": "src/p.ts::make", "kind": "function", "line": 1, "start": 1, "end": 12}]
    index = mapping.Index(symbols, "/r")
    index.add_files(["src/p.ts"])
    index.add_folded({"src/p.ts": [{"name": "run", "qual": "run", "line": 5},
                                   {"name": "handler", "qual": "proxy.handler", "line": 20}]})
    assert index.node(Ref(name="src.p.run")) == "src/p.ts::make"           # a named function expression
    assert index.node(Ref("src/p.ts", "proxy.handler")) == "src/p.ts::<module>"  # an object member, no line
    assert index.node(Ref(name="src.p.other")) is None
    assert index.node(Ref(name="src.p.run"), fold=False) is None
    assert index.is_folded(Ref(name="src.p.run"))


def test_typescript_a_javascript_file_named_alone_is_set_aside():
    index = mapping.Index([{"id": "a.ts::f", "kind": "function", "line": 1, "start": 1, "end": 2}], "/r")
    index.add_outside(["examples/handler-fetch.mjs"])
    assert index.outside(Ref(name="examples.handler-fetch"))
    assert index.outside(Ref(name="examples.handler-fetch.run"))
    assert not index.outside(Ref(name="a.f"))


def java_key():
    edge = lambda a, b, *kinds: {"from": a, "to": b, "kinds": list(kinds or ["call"])}
    return truth.Truth([
        edge("L.java::L.run()", "L.java::L.over(int)"),
        edge("L.java::L.run()", "L.java::L", "ctor"),
        edge("L.java::L.run()", "L.java::L.pick(Supplier)", "reference"),
        edge("T.java::T.test()", "L.java::L.run()"),
        edge("T.java::T.helper()", "L.java::L.run()"),
    ], language="java", test_methods={"T.java::T.test()"})


def java_record(question, symbol, answer):
    return {"repo": "r", "symbol": symbol, "question": question, "status": "ok",
            "answer": answer, "unmapped": []}


def test_java_any_overload_counts_once_and_only_if_expected():
    key = java_key()
    right = score.adjusted(java_record("callees", "L.java::L.run()", ["L.java::L.over(*)"]), key)[0]
    assert right == {"L.java::L.over(int)"}
    wrong = score.adjusted(java_record("callees", "L.java::L.run()", ["L.java::L.other(*)"]), key)[0]
    assert wrong == {"L.java::L.other(*)"}


def test_java_constructor_and_reference_rules():
    key = java_key()
    # A callee given as the constructor counts as the class the key lists.
    callees = score.adjusted(java_record("callees", "L.java::L.run()", ["L.java::L.<init>(int)"]), key)[0]
    assert callees == {"L.java::L"}
    # A method reference is scored apart: neither right nor wrong.
    assert score.adjusted(java_record("callees", "L.java::L.run()", ["L.java::L.pick(Supplier)"]), key)[0] == set()
    # Tests are the methods marked as tests, not every caller in a test file.
    assert key.answer("tests", "L.java::L.over(int)") == {"T.java::T.test()"}
    assert truth.names_of("L.java::L.Inner.<init>(int)") == ("L.Inner.Inner", "Inner")
    assert truth.names_of("L.java::L.over(String[])") == ("L.over", "over")


def test_java_runtime_key_names_what_ran():
    edge = lambda a, b: {"from": a, "to": b, "kinds": ["call"]}  # noqa: E731
    up, down, odd = "U.java::U.f(int)", "D.java::D.f(int)", "O.java::O.f(int)"
    shape, run, test = "S.java::S.area()", "R.java::R.run()", "T.java::T.test()"

    def key(**extra):
        return truth.Truth([edge(run, down), edge(test, run)], {down: [test]}, language="java", test_methods={test},
                           overrides=[{"declared": up, "implementation": down}], **extra)

    runtime = key(no_body={shape})
    # Naming the parent's method, by id or by name only, or one with no body: neither right nor wrong.
    for answer in (up, "U.java::U.f(*)", shape):
        assert score.adjusted(java_record("callees", run, [answer]), runtime)[0] == set()
    # The override that ran is right, and an unrelated method of that name is still wrong.
    assert score.adjusted(java_record("callees", run, [down, odd]), runtime) == ({down, odd}, {down})
    # Asked about the parent's method: the override's callers and tests are not wrong.
    assert score.adjusted(java_record("callers", up, [run, odd]), runtime)[0] == {odd}
    assert score.adjusted(java_record("tests", up, [test]), runtime)[0] == set()
    # A question about a method with no body is not judged at all.
    records = [java_record("callers", shape, [run]), java_record("callers", down, [run])]
    cell = score.summarize(records, {"r": {"runtime": runtime}}, "runtime", "seed")
    assert (cell["asked"], cell["precision"], cell["recall"]) == (1, 1.0, 1.0)
    # None of this touches a static key.
    assert score.adjusted(java_record("callees", run, [up]), key())[0] == {up}


def test_java_class_or_file_can_mean_its_initialiser():
    edge = lambda a, b, kind: {"from": a, "to": b, "kinds": ["call", kind]}  # noqa: E731
    key = truth.Truth([edge("T.java::T.<clinit>", "L.java::L.over(int)", "module"),
                       edge("U.java::U.run()", "L.java::L.over(int)", "call"),
                       edge("V.java::V.<initializer>", "U.java::U.run()", "module")], language="java")

    def left(question, *answer):
        return score.adjusted(java_record(question, "L.java::L.over(int)", list(answer)), key)[0]

    # The class or the file stands for its initialiser: scored apart, neither right nor wrong.
    assert left("callers", "T.java::T", "T.java::<module>") == set()
    assert left("impact2", "T.java::T", "V.java::V") == set()
    # No call from an initialiser there: still a wrong answer.
    assert left("callers", "U.java::U", "V.java::V", "U.java::<module>") == {
        "U.java::U", "V.java::V", "U.java::<module>"}
    # ... and it is found in the module row.
    records = [java_record("callers", "L.java::L.over(int)", ["T.java::T"])]
    assert score.other_kind_recall(records, {"r": {"static": key}}, "static", "module", "callers") == [1, 1]


def test_java_nested_class_is_not_also_its_constructor():
    symbol = lambda name, kind: {"id": f"L.java::{name}", "kind": kind, "line": 1, "start": 1, "end": 9}  # noqa: E731
    index = mapping.Index([symbol("L", "class"), symbol("L.Builder", "class"),
                           symbol("L.Builder.<init>()", "method")], "/r")
    assert index.node(Ref("L.java", "Builder")) == "L.java::L.Builder"
    assert index.node(Ref("L.java", "Builder.Builder")) == "L.java::L.Builder.<init>()"
    # A method of an anonymous class, as a callee: finer than the key, set aside.
    assert index.is_folded(Ref("L.java", "L$1.run"))
    assert not index.is_folded(Ref("L.java", "L.Inner$Deep.run"))
    assert index.is_folded(Ref("L.java", "run", 5))  # by its line: no symbol starts there
    assert not index.is_folded(Ref("L.java", "run", 1))  # one does, so the name was misread
    # As a caller it is the code around it.
    index.add_folded({"L.java": [{"name": "run", "qual": "L$1.run", "line": 5}]})
    assert index.node(Ref("L.java", "L$1.run#0")) == "L.java::L.Builder.<init>()"


def test_java_overload_written_with_its_parameter_count():
    symbol = lambda name: {"id": f"L.java::L.{name}", "kind": "method", "line": 1, "start": 1, "end": 9}  # noqa: E731
    index = mapping.Index([symbol("f(int)"), symbol("f(String)"), symbol("f(int,Supplier)")], "/r")
    assert index.node(Ref("L.java", "L.f#1(String)")) == "L.java::L.f(String)"
    assert index.node(Ref("L.java", "L.f#2")) == "L.java::L.f(int,Supplier)"
    assert index.node(Ref("L.java", "L.f#2(int,Supplier[])")) == "L.java::L.f(int,Supplier)"
    assert index.node(Ref("L.java", "L.f#1")) == "L.java::L.f(*)"


def test_typescript_has_its_runtime_key_only_when_asked():
    """Track B was registered with one TypeScript key, and must keep grading with it."""
    assert set(truth.load("zustand", language="typescript")[1]) == {"static"}
    keys = truth.load("zustand", language="typescript", typescript_runtime=True)[1]
    assert set(keys) == set(truth.KEYS_OF["typescript"]) == {"static", "runtime"}
    assert "src/vanilla.ts::StoreApi.getState" in keys["runtime"].no_body  # an interface method


@pytest.mark.parametrize("language, repo", [("java", r) for r in ("spring-petclinic", "commons-cli", "gson")]
                         + [("typescript", r) for r in ("zustand", "h3", "hono")])
def test_gate_on_the_real_keys(language, repo):
    """Every drawn query, both keys: the key's own answer scores 1, a made-up one 0."""
    keys = truth.load(repo, language=language, typescript_runtime=language == "typescript")[1]
    queries = [q for q in truth.read_jsonl(truth.PROJECT / "track_a" / "queries" / f"{language}.jsonl") if q["repo"] == repo]
    for name, key in keys.items():
        for question in score.QUESTIONS:
            asked = [(q["symbol"], key.answer(question, q["symbol"])) for q in queries if question in q["questions"]]
            right = [dict(java_record(question, s, sorted(a)), repo=repo) for s, a in asked]
            wrong = [dict(java_record(question, s, ["X.java::X.no()"]), repo=repo) for s, a in asked if a]
            cell = score.summarize(right, {repo: keys}, name, "seed")
            assert (cell["precision"], cell["recall"]) == (1.0, 1.0), (name, question)
            assert score.summarize(wrong, {repo: keys}, name, "seed")["right"] == 0, (name, question)

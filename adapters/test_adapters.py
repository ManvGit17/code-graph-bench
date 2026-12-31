"""Each adapter's parse on stored raw replies (plan, section 5): never trust an adapter that
was not checked against what the tool actually said.

The samples in adapters/samples/<tool>/<question>.json are raw replies from a run on
fixture/python. Each expected set below was worked out by reading that reply.
"""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "track_a"), str(HERE.parent / "truth" / "python")]

import base  # noqa: E402
import common  # noqa: E402
import mapping  # noqa: E402
import run  # noqa: E402
from registry import ADAPTERS  # noqa: E402

CHECKOUT = "shop/checkout.py::checkout"
RECEIPT = "shop/checkout.py::format_receipt"
BASE_APPLY = "shop/discounts.py::Discount.apply"
HALF_APPLY = "shop/discounts.py::HalfOff.apply"
CLAMP = "shop/util.py::clamp"
LINE_TOTAL = "shop/pricing.py::line_total"
SUBTOTAL = "shop/pricing.py::subtotal"
T_HALF = "tests/test_checkout.py::CheckoutTest.test_checkout_half_off"
T_SUB = "tests/test_checkout.py::CheckoutTest.test_subtotal"

EXPECTED = {
    "graphify": {"callers": {CHECKOUT, HALF_APPLY},
                 "callees": {CLAMP, SUBTOTAL, RECEIPT, BASE_APPLY},
                 "impact2": {SUBTOTAL, CHECKOUT, T_SUB},
                 "tests": {CHECKOUT, T_SUB, T_HALF}},
    "codegraph": {"callers": {CHECKOUT, HALF_APPLY},  # two "via import" file entries dropped
                  "callees": {CLAMP, SUBTOTAL, RECEIPT, BASE_APPLY},
                  "impact2": {LINE_TOTAL, SUBTOTAL, CHECKOUT, T_SUB},
                  "tests": {SUBTOTAL, CHECKOUT, T_HALF, T_SUB}},
    "codebase-memory-mcp": {"callers": {CHECKOUT, HALF_APPLY},
                            "callees": {RECEIPT, BASE_APPLY, CLAMP},
                            "impact2": {SUBTOTAL, T_SUB},
                            "tests": {T_SUB}},
    "gitnexus": {"callers": {CHECKOUT, HALF_APPLY},
                 "callees": {RECEIPT, SUBTOTAL, CLAMP, BASE_APPLY},
                 "impact2": {SUBTOTAL, CHECKOUT, T_SUB},
                 "tests": {CHECKOUT, T_SUB, T_HALF}},
    "code-review-graph": {"callers": {CHECKOUT, HALF_APPLY},
                          "callees": {BASE_APPLY, RECEIPT, CLAMP},  # unresolved name dropped
                          "tests": {T_SUB}},
    "serena": {"callers": {HALF_APPLY}},  # both import lines dropped
    "repowise": {"callers": {CHECKOUT, HALF_APPLY},
                 "callees": {RECEIPT, CLAMP, BASE_APPLY}},
    "prism": {"callers": {CHECKOUT, HALF_APPLY},
              "callees": {RECEIPT, SUBTOTAL, CLAMP},
              "tests": {T_SUB}},
}
CASES = [(tool, question) for tool, questions in EXPECTED.items() for question in questions]


def fixture_index(tool):
    modules = run.symbols_by_file(HERE.parent / "fixture" / "python")
    index = mapping.Index([s for symbols in modules.values() for s in symbols],
                          str(run.WORK / tool / "fixture" / "fixture"))
    index.add_files(modules)
    return index


def test_every_supported_question_has_a_sample():
    assert {(t, q) for t, cls in ADAPTERS.items() for q in cls.supports} == set(CASES)


@pytest.mark.parametrize("tool,question", CASES)
def test_parse_sample(tool, question):
    sample = json.loads((HERE / "samples" / tool / f"{question}.json").read_text(encoding="utf-8"))
    path, qualified = sample["symbol"].split("::")
    query = next(q for q in run.queries_for("fixture") if q["symbol"] == sample["symbol"])
    assert (query["path"], query["qualname"]) == (path, qualified)
    adapter = ADAPTERS[tool](HERE, HERE)
    parsed = adapter.parse(question, query, sample["raw"])
    assert parsed.status == "ok", parsed.note
    index = fixture_index(tool)
    got = {index.node(r) or f"unmapped {r.text}" for r in parsed.refs}
    assert got == EXPECTED[tool][question]


SYMBOL = {"path": "a.py", "qualname": "B.run", "name": "run", "kind": "method",
          "line": 8, "start": 8, "end": 9}


def reply(tool, text, **extra):
    return {"calls": [{"tool": tool, "args": {}, "reply": text, **extra}]}


def test_codegraph_picks_the_block_of_the_symbol():
    text = ("**Callers of run - 2 distinct definitions (narrow with `file`)**\n\n"
            "**A::run** (method) - a.py:2\n- f (function) - a.py:12\n\n"
            "**B::run** (method) - a.py:8\n- g (function) - a.py:20\n").replace(" - a.py:2\n", " \u2014 a.py:2\n")
    text = text.replace("**B::run** (method) - a.py:8", "**B::run** (method) \u2014 a.py:8")
    parsed = ADAPTERS["codegraph"](HERE, HERE).parse("callers", SYMBOL, reply("codegraph_callers", text))
    assert parsed.status == "ok" and [r.name for r in parsed.refs] == ["g"]


@pytest.mark.parametrize("tool,raw,status", [
    ("codegraph", reply("codegraph_callers", 'Symbol "x" not found in the codebase'), "not_found"),
    ("codegraph", reply("codegraph_callees", 'No callees found for "x"'), "ok"),
    ("code-review-graph", reply("query_graph_tool", '{"status": "not_found", "summary": "no"}'), "not_found"),
    ("gitnexus", reply("context", '{"error": "Symbol \'x\' not found"}'), "not_found"),
    ("serena", {"calls": [{"reply": "ValueError: No symbol matching 'x' found"}], "import_lines": {}},
     "not_found"),
    ("serena", {"calls": [{"reply": "{}"}], "import_lines": {}}, "ok"),
    ("graphify", {"node": None, "calls": [{"reply": "No node matching 'x' found."}]}, "not_found"),
    ("prism", {"calls": [{"exit": 1, "reply": "no symbol matches 'x' in repo 'r'", "stderr": ""}]},
     "not_found"),
    ("prism", {"calls": [{"exit": 3, "reply": "Traceback", "stderr": ""}]}, "error"),
    ("repowise", {"target": "a.py::x", "calls": [{"reply": '{"targets": {"a.py::x": {"type": "file"}}}'}]},
     "not_found"),
    ("codebase-memory-mcp", {"project": "p", "calls": [{"tool": "search_graph", "reply": "{}"}]},
     "not_found"),
])
def test_failures_are_not_read_as_empty_answers(tool, raw, status):
    assert ADAPTERS[tool](HERE, HERE).parse("callers", SYMBOL, raw).status == status


def test_gitnexus_uid_forms():
    from gitnexus import ref
    nested = ref("Function:a.py:B.run.inner@209:8#2")
    assert (nested.name, nested.line) == ("B.run.inner", 209)
    assert ref("Method:a.py:B.run#2~int | None,bool").name == "B.run"


def test_codegraph_reference_is_not_a_call_and_a_second_line_keeps_the_label():
    text = ("**Callees of run**\n\n- v (variable) - a.py:3 \u2014 via reference\n"
            "- m (file) - a.py:1, 7 \u2014 via import\n- g (function) - a.py:20, 31\n")
    parsed = ADAPTERS["codegraph"](HERE, HERE).parse("callees", SYMBOL, reply("codegraph_callees", text))
    assert [r.name for r in parsed.refs] == ["g"]


def test_same_name_suffixes_are_removed():
    crg = reply("query_graph_tool", json.dumps(
        {"status": "ok", "results": [{"qualified_name": "/r/a.py::B.run:S0a1b", "line_start": 8}]}))
    parsed = ADAPTERS["code-review-graph"](HERE, HERE).parse("callers", SYMBOL, crg)
    assert parsed.refs[0].name == "B.run"


def test_a_nested_name_needs_its_definition_line():
    index = mapping.Index([{"id": "a.py::f.g", "kind": "function", "line": 5, "start": 5, "end": 6}], "/r")
    assert index.node(base.Ref("a.py", "B.g", 5)) == "a.py::f.g"
    assert index.node(base.Ref("a.py", "B.g", 6)) is None


def test_a_process_windows_stopped_is_not_stored_as_an_answer(tmp_path):
    with pytest.raises(base.Interrupted):
        base.run([sys.executable, "-c", "import os; os._exit(0xC000013A - 2**32)"],
                 None, tmp_path, tmp_path / "log", check=False)


def test_a_cell_stops_only_when_its_first_questions_all_time_out(tmp_path):
    import gzip
    files = [tmp_path / f"{n}.json.gz" for n in range(run.STOP_AFTER + 1)]

    def write(file, raw):
        with gzip.open(file, "wt", encoding="utf-8") as f:
            json.dump(raw, f)

    for file in files[:run.STOP_AFTER - 1]:
        write(file, {"calls": [], "failed": "TimeoutExpired: too slow"})
    assert not run.stopped_early(files)  # the 50th is not asked yet
    write(files[run.STOP_AFTER - 1], {"calls": [{"reply": "x"}]})
    assert not run.stopped_early(files)
    write(files[run.STOP_AFTER - 1], {"calls": [], "failed": "TimeoutExpired: too slow"})
    assert run.stopped_early(files)


def test_a_module_level_variable_stands_for_module_code():
    index = mapping.Index([{"id": "a.py::f", "kind": "function", "line": 9, "start": 9, "end": 9}], "/r")
    index.add_variables("a.py", "X = make()\nif X:\n    Y: int = 1\ndef f():\n    local = 1\n")
    assert index.module_variable(base.Ref("a.py", "X", 1)) == "a.py::<module>"
    assert index.module_variable(base.Ref("a.py", "Y", 3)) == "a.py::<module>"
    assert index.module_variable(base.Ref("a.py", "local", 5)) is None
    assert index.module_variable(base.Ref("a.py", "f", 9)) is None


# TypeScript: raw replies from a run on fixture/typescript, saved in samples/typescript/.
TS_SYMBOL = {"callers": "src/util.ts::clamp", "callees": "src/checkout.ts::checkout",
             "impact2": "src/pricing.ts::lineTotal", "tests": "src/checkout.ts::checkout"}
TS_CHECKOUT, TS_RECEIPT = "src/checkout.ts::checkout", "src/checkout.ts::formatReceipt"
TS_APPLY, TS_HALF = "src/discounts.ts::Discount.apply", "src/discounts.ts::HalfOff.apply"
TS_CLAMP, TS_SUBTOTAL = "src/util.ts::clamp", "src/pricing.ts::subtotal"
TS_LINE = "src/pricing.ts::lineTotal"
TS_MODULE = "test/checkout.test.ts::<module>"
TS_T_HALF = "test/checkout.test.ts::testCheckoutHalfOff"
TS_T_SUB = "test/checkout.test.ts::testSubtotal"

CLAMP_CALLERS = {TS_CHECKOUT, TS_HALF}
ALL_CALLEES = {TS_RECEIPT, TS_APPLY, TS_SUBTOTAL, TS_CLAMP}
NO_REEXPORT = ALL_CALLEES - {TS_SUBTOTAL}  # subtotal is imported through index.ts
TS_EXPECTED = {
    "graphify": {"callers": CLAMP_CALLERS, "callees": ALL_CALLEES,
                 "impact2": {TS_SUBTOTAL, TS_CHECKOUT, TS_T_SUB},
                 "tests": {TS_T_HALF, TS_MODULE}},
    "codegraph": {"callers": CLAMP_CALLERS, "callees": ALL_CALLEES,
                  "impact2": {TS_LINE, TS_SUBTOTAL, TS_CHECKOUT, TS_T_SUB},  # file entries dropped
                  "tests": {TS_CHECKOUT, TS_T_HALF, TS_MODULE}},  # a test file entry is kept here
    "codebase-memory-mcp": {"callers": CLAMP_CALLERS, "callees": NO_REEXPORT,
                            "impact2": {TS_SUBTOTAL}, "tests": {TS_T_HALF}},
    "gitnexus": {"callers": CLAMP_CALLERS, "callees": ALL_CALLEES,
                 "impact2": {TS_SUBTOTAL, TS_CHECKOUT, TS_T_SUB}, "tests": {TS_T_HALF}},
    "code-review-graph": {"callers": CLAMP_CALLERS, "callees": ALL_CALLEES,
                          # its anonymous `test(...)` nodes and the test file both mean module code
                          "tests": {TS_T_HALF, TS_T_SUB, TS_MODULE}},
    "serena": {"callers": CLAMP_CALLERS},  # the import lines dropped
    "repowise": {"callers": CLAMP_CALLERS, "callees": NO_REEXPORT},
}
TS_CASES = [(tool, question) for tool, questions in TS_EXPECTED.items() for question in questions]


@pytest.fixture
def typescript():
    run.use_language("typescript")
    yield
    run.use_language("python")


def test_every_typescript_question_has_a_sample():
    assert {(t, q) for t, cls in ADAPTERS.items() for q in cls.supports_in("typescript")} == set(TS_CASES)


@pytest.mark.parametrize("tool,question", TS_CASES)
def test_parse_typescript_sample(tool, question, typescript):
    sample = json.loads((HERE / "samples" / "typescript" / tool / f"{question}.json").read_text(encoding="utf-8"))
    assert sample["symbol"] == TS_SYMBOL[question]
    query = next(q for q in run.queries_for("fixture") if q["symbol"] == sample["symbol"])
    parsed = ADAPTERS[tool](HERE, HERE, language="typescript").parse(question, query, sample["raw"])
    assert parsed.status == "ok", parsed.note
    index = run.mapper("fixture", run.WORK / tool / "fixture" / "fixture")
    got = {index.node(r) or index.module_variable(r) or f"unmapped {r.text}" for r in parsed.refs}
    assert got == TS_EXPECTED[tool][question]


def test_gitnexus_anonymous_scopes_are_no_names():
    from gitnexus import ref
    nested = ref("Function:src/p.ts:persistImpl.fn@175:58.hydrate@241:2")
    assert (nested.name, nested.line) == ("persistImpl.hydrate", 241)
    inner = ref("Function:t.test.tsx:fn@34:23.fn@120:76.TestShallow@127:4")
    assert (inner.name, inner.line) == ("TestShallow", 127)


# Java: raw replies from a run on fixture/java, saved in samples/java/ (Phase 3b). Each expected
# set below was checked against the reply itself, not copied from the mapped answer.
J_MAIN, J_TEST = "src/main/java/shop/", "src/test/java/shop/CheckoutTest.java::CheckoutTest."
J_CHECKOUT = J_MAIN + "Checkout.java::Checkout.checkout(List,Discount)"
J_RECEIPT = J_MAIN + "Checkout.java::Checkout.formatReceipt(double)"
J_APPLY, J_HALF = J_MAIN + "Discount.java::Discount.apply(double)", J_MAIN + "HalfOff.java::HalfOff.apply(double)"
J_CLAMP, J_SUBTOTAL = J_MAIN + "Util.java::Util.clamp(double)", J_MAIN + "Pricing.java::Pricing.subtotal(List)"
J_LINE = J_MAIN + "Pricing.java::Pricing.lineTotal(Item)"
J_T_HALF, J_T_SUB = J_TEST + "testCheckoutHalfOff()", J_TEST + "testSubtotal()"
J_SYMBOL = {"callers": J_CLAMP, "callees": J_CHECKOUT, "impact2": J_LINE, "tests": J_CHECKOUT}
J_CALLERS, J_CALLEES = {J_CHECKOUT, J_HALF}, {J_RECEIPT, J_APPLY, J_SUBTOTAL, J_CLAMP}
J_IMPACT = {J_SUBTOTAL, J_CHECKOUT, J_T_SUB}
J_EXPECTED = {
    "graphify": {"callers": J_CALLERS, "callees": J_CALLEES, "impact2": J_IMPACT, "tests": {J_T_HALF}},
    "codegraph": {"callers": J_CALLERS, "callees": J_CALLEES,
                  "impact2": J_IMPACT | {J_LINE},           # it lists the symbol itself
                  "tests": {J_CHECKOUT, J_T_HALF}},         # and here the function in between
    "codebase-memory-mcp": {"callers": J_CALLERS, "callees": J_CALLEES, "impact2": J_IMPACT,
                            "tests": {J_T_HALF}},
    "gitnexus": {"callers": J_CALLERS, "callees": J_CALLEES, "impact2": J_IMPACT, "tests": {J_T_HALF}},
    "code-review-graph": {"callers": J_CALLERS, "callees": J_CALLEES,
                          "tests": {J_T_HALF, J_T_SUB}},    # testSubtotal is its own "indirect" guess
    "serena": {"callers": J_CALLERS},  # the static import dropped
    "repowise": {"callers": J_CALLERS, "callees": J_CALLEES},
    "prism": {"callers": J_CALLERS, "callees": J_CALLEES, "tests": {J_T_HALF}},
}
J_CASES = [(tool, question) for tool, questions in J_EXPECTED.items() for question in questions]


@pytest.fixture
def java():
    run.use_language("java")
    yield
    run.use_language("python")


def test_every_java_question_has_a_sample():
    assert {(t, q) for t, cls in ADAPTERS.items() for q in cls.supports_in("java")} == set(J_CASES)


@pytest.mark.parametrize("tool,question", J_CASES)
def test_parse_java_sample(tool, question, java):
    sample = json.loads((HERE / "samples" / "java" / tool / f"{question}.json").read_text(encoding="utf-8"))
    assert sample["symbol"] == J_SYMBOL[question]
    query = next(q for q in run.queries_for("fixture") if q["symbol"] == sample["symbol"])
    parsed = ADAPTERS[tool](HERE, HERE, language="java").parse(question, query, sample["raw"])
    assert parsed.status == "ok", parsed.note
    index = run.mapper("fixture", run.WORK / tool / "fixture" / "fixture")
    got = {index.node(r) for r in parsed.refs if not index.outside(r)}
    assert got == J_EXPECTED[tool][question]


JAVA_SYMBOLS = [
    {"id": "a/Lib.java::Lib", "kind": "class", "line": 1, "start": 1, "end": 30},
    {"id": "a/Lib.java::Lib.<init>(int)", "kind": "method", "line": 3, "start": 3, "end": 5},
    {"id": "a/Lib.java::Lib.over(int)", "kind": "method", "line": 7, "start": 7, "end": 9},
    {"id": "a/Lib.java::Lib.over(String[])", "kind": "method", "line": 11, "start": 11, "end": 13},
    {"id": "a/Point.java::Point", "kind": "class", "line": 1, "start": 1, "end": 1, "implicit": ["x", "y"]},
    {"id": "a/Plain.java::Plain", "kind": "class", "line": 1, "start": 1, "end": 2},
]


def test_java_names_signatures_and_overloads():
    index = mapping.Index(JAVA_SYMBOLS, "/r")
    assert mapping.split_signature("Lib.over(java.util.List<Map<K, V>>, String...)") == ("Lib.over", "List,String[]")
    assert index.node(base.Ref("a/Lib.java", "Lib.over(int)")) == "a/Lib.java::Lib.over(int)"
    assert index.node(base.Ref("a/Lib.java", "over(String...)")) == "a/Lib.java::Lib.over(String[])"
    assert index.node(base.Ref("a/Lib.java", "over", 12)) == "a/Lib.java::Lib.over(String[])"  # by line
    assert index.node(base.Ref("a/Lib.java", "Lib.over")) == "a/Lib.java::Lib.over(*)"     # nothing to pick by
    assert index.node(base.Ref(name="a.Lib.over(int)")) == "a/Lib.java::Lib.over(int)"     # a package path


def test_java_constructors_and_implicit_members():
    index = mapping.Index(JAVA_SYMBOLS, "/r")
    assert index.node(base.Ref("a/Lib.java", "Lib.Lib")) == "a/Lib.java::Lib.<init>(int)"
    assert index.node(base.Ref("a/Lib.java", "Lib.<init>")) == "a/Lib.java::Lib.<init>(int)"
    assert index.node(base.Ref("a/Lib.java", "Lib")) == "a/Lib.java::Lib"              # the class itself
    assert index.node(base.Ref("a/Plain.java", "Plain.Plain")) == "a/Plain.java::Plain"  # no constructor written
    assert index.outside(base.Ref("a/Point.java", "Point.x")) and index.outside(base.Ref(name="a.Point.y"))
    assert not index.outside(base.Ref("a/Lib.java", "Lib.over"))


def test_java_overloads_are_asked_and_read_exactly():
    import gitnexus
    from repowise import Repowise
    assert gitnexus.ref("Method:L.java:L.f#2~int,Supplier<T[]>").name == "L.f#2(int,Supplier<T[]>)"
    assert gitnexus.ref("Method:L.java:L.f#1").name == "L.f#1"
    assert gitnexus.ref("Method:l.py:L.f#1").name == "L.f"  # Python has no overloads
    symbol = {"path": "L.java", "qualname": "Out.L.f", "symbol": "L.java::Out.L.f(int,Supplier)"}
    listed = ["L.java::L::f#1", "L.java::L::f#2(int,Supplier[])"]
    assert Repowise.overload_ids(symbol, listed) == [
        "L.java::L::f#2(int,Supplier)", "L.java::L::f#2", "L.java::L::f", "L.java::L::f#2(int,Supplier[])"]


# Serena, TypeScript and Java (Phase 3b Part 4)
def test_serena_import_and_reexport_lines():
    from serena import import_lines
    ts = (b"import { a } from './a'\nimport {\n  b,\n  c,\n} from './b'\nimport './side'\n"
          b"export { d } from './d'\nexport type { E } from './e'\nconst x = 1\nexport {\n  x,\n}\n"
          b"export default a\nexport const f = () => a(b)\nconst lazy = import('./a')\n")
    assert import_lines("m.ts", ts) == [1, 2, 3, 4, 5, 7, 8, 10, 11, 12]
    java = b"package p;\n\nimport static p.Util.clamp;\nimport p.Item;\n\nclass A { int important = clamp(1); }\n"
    assert import_lines("A.java", java) == [3, 4]
    assert import_lines("m.py", b"import a\nfrom b import (\n    c,\n)\nc()\n") == [1, 2, 3, 4]


def test_serena_mentions_in_comments_are_no_callers():
    around = "...   3:x\n  >   4:%s\n...   5:y"
    entries = [{"name_path": "A/f", "content_around_reference": around % line}
               for line in ("     * {@link Lib#over(int)}", "    // see over", "    int n = over(2); // over")]
    text = json.dumps({"a\\A.java": {"Method": entries}})
    raw = {"calls": [{"reply": text}], "import_lines": {}}
    parsed = ADAPTERS["serena"](HERE, HERE, language="java").parse("callers", SYMBOL, raw)
    assert [(r.path, r.line) for r in parsed.refs] == [("a/A.java", 5)]
    assert parsed.note == "2 mentions in comments dropped"


def test_serena_asks_again_with_the_number_of_the_overload():
    listed = json.dumps([
        {"name_path": "Lib/over[0]", "body_location": {"start_line": 6, "end_line": 8}},
        {"name_path": "Lib/over[1]", "body_location": {"start_line": 10, "end_line": 12}}])
    asked = []

    class Fake(ADAPTERS["serena"]):
        def repl(self, raw, code):
            asked.append(code)
            raw["calls"].append({"reply": "{}"})
            return listed if "find_symbol" in code else (
                "{}" if "[1]" in code else "ValueError: Found multiple 2 symbols matching 'Lib/over'.")

    adapter = Fake(HERE, HERE, language="java")
    adapter.server = type("Server", (), {"process": 1})
    adapter.ask("callers", {"path": "a/Lib.java", "qualname": "Lib.over", "name": "over", "line": 11})
    assert asked == ["s.lsp.find_referencing_symbols('Lib/over', 'a/Lib.java')",
                     "s.lsp.find_symbol('over', relative_path='a/Lib.java')",
                     "s.lsp.find_referencing_symbols('Lib/over[1]', 'a/Lib.java')"]


def test_serena_a_look_up_that_finds_nothing_leaves_not_found():
    raw = {"import_lines": {}, "calls": [
        {"args": {"code": "s.lsp.find_referencing_symbols('A/b', 'a.ts')"},
         "reply": "ValueError: No symbol matching 'A/b' found"},
        {"args": {"code": "s.lsp.find_symbol('b', relative_path='a.ts')"}, "reply": "[]"}]}
    assert ADAPTERS["serena"].holding("[]", {"name": "b", "line": 3}) is None
    assert ADAPTERS["serena"](HERE, HERE).parse("callers", SYMBOL, raw).status == "not_found"


def test_serena_reads_the_short_form_of_a_long_answer(tmp_path):
    (tmp_path / "A.java").write_bytes(b"import p.Lib;\nclass A {\n  /** See {@link Lib}. */\n  int n = Lib.n;\n}\n")
    entries = [{"name_path": "A", "reference_line": line} for line in (0, 2, 3)]
    text = ("The answer is too long (288776 characters). You can adjust your query or raise the "
            "max_answer_chars parameter.\nReferences without surrounding lines:\n"
            + json.dumps({"A.java": {"Class": entries}}))

    class Fake(ADAPTERS["serena"]):
        def repl(self, raw, code):
            raw["calls"].append({"args": {"code": code}, "reply": text})
            return text

    adapter = Fake(tmp_path, tmp_path, language="java")
    adapter.server = type("Server", (), {"process": 1})
    raw = adapter.ask("callers", {"path": "Lib.java", "qualname": "Lib", "name": "Lib", "line": 1})
    parsed = adapter.parse("callers", SYMBOL, raw)
    assert [(r.path, r.line) for r in parsed.refs] == [("A.java", 4)]  # not the import, not the comment
    assert parsed.note == "1 mentions in comments dropped"


def test_serena_generic_names_and_constructors_are_told_apart():
    def at(path, start, end):
        return {"name_path": path, "body_location": {"start_line": start, "end_line": end}}

    listed = json.dumps([at("Tree<K, V>", 9, 90), at("Tree<K, V>/Tree[0]", 20, 22), at("Tree<K, V>/Tree[1]", 30, 33),
                         at("Tree<K, V>/Node<K, V>", 40, 60), at("Tree<K, V>/Node<K, V>/firstNode", 41, 41)])
    pick = ADAPTERS["serena"].holding
    assert pick(listed, {"name": "Tree", "line": 12}) == "Tree<K, V>"
    assert pick(listed, {"name": "Tree", "line": 31}) == "Tree<K, V>/Tree[1]"
    assert pick(listed, {"name": "Node", "line": 42}) == "Tree<K, V>/Node<K, V>"

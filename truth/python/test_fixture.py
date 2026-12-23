"""Checks on the pipeline itself, run before any real repo.

    D:\\cgb-data\\venvs\\fixture\\Scripts\\python.exe -m pytest truth/python/test_fixture.py
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

import common
import runtime
import static

FIXTURE = common.PROJECT / "fixture" / "python"
EXPECTED = json.loads((common.PROJECT / "fixture" / "expected.json").read_text(
    encoding="utf-8"))["languages"]["python"]
CALLS = {(e["from"], e["to"]) for e in EXPECTED["calls"]}
DISPATCH = {(e["from"], e["also"]) for e in EXPECTED["may_dispatch_to"]}


def under_fixture_conventions(edges):
    """The subset of our rules that expected.json uses: calls between its listed functions.

    Constructors and module-level code drop out. A call through an unlisted function (the
    decorator's `wrapper`) is joined up: a -> wrapper -> b counts as a -> b."""
    listed = set(EXPECTED["functions"])
    pairs = {(e["from"], e["to"]) for e in edges if "ctor" not in e["kinds"]}
    result = set()
    for a, b in pairs:
        if a not in listed:
            continue
        if b in listed:
            result.add((a, b))
        else:
            result |= {(a, c) for x, c in pairs if x == b and c in listed}
    return result


def assert_matches(edges, expected):
    got = under_fixture_conventions(edges)
    assert got == expected, f"missing {sorted(expected - got)}, extra {sorted(got - expected)}"


@pytest.fixture(scope="module")
def repo_copy(tmp_path_factory):
    root = tmp_path_factory.mktemp("fixture") / "python"
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns(*common.SKIP_DIRS))
    return root


def run_static(repo_copy, out):
    static.extract(repo_copy, sys.executable, out, {}, out / "mirror")
    return common.read_jsonl(out / "static.jsonl")


@pytest.fixture(scope="module")
def static_edges(repo_copy, tmp_path_factory):
    out = tmp_path_factory.mktemp("static")
    return run_static(repo_copy, out), (out / "static.jsonl").read_bytes()


@pytest.fixture(scope="module")
def runtime_out(repo_copy, tmp_path_factory):
    out = tmp_path_factory.mktemp("runtime")
    runtime.trace(repo_copy, sys.executable, out, {})
    return out


@pytest.fixture(scope="module")
def runtime_edges(runtime_out):
    return common.read_jsonl(runtime_out / "runtime.jsonl")


def test_static_equals_expected(static_edges):
    assert_matches(static_edges[0], CALLS)


def test_static_bytes_match_golden(static_edges):
    """Saved before the LSP client moved to truth/shared: Python's output must not change."""
    golden = Path(__file__).with_name("golden") / "fixture_static.jsonl"
    assert static_edges[1] == golden.read_bytes()


def test_static_kinds(static_edges):
    kinds = {(e["from"], e["to"]): e["kinds"] for e in static_edges[0]}
    assert kinds[("shop/checkout.py::<module>", "shop/util.py::logged")] == ["decorator", "module"]
    assert kinds[("tests/test_checkout.py::CheckoutTest.test_checkout_half_off",
                  "shop/discounts.py::HalfOff")] == ["ctor"]


def test_runtime_equals_expected_plus_dispatch(runtime_edges):
    # checkout calls HalfOff.apply when it runs, instead of the declared Discount.apply.
    declared = {(e["from"], e["declared"]) for e in EXPECTED["may_dispatch_to"]}
    assert_matches(runtime_edges, (CALLS - declared) | DISPATCH)


def test_tests_covering(runtime_out):
    covering = {r["function"]: r["tests"]
                for r in common.read_jsonl(runtime_out / "tests_covering.jsonl")}
    half_off = "tests/test_checkout.py::CheckoutTest.test_checkout_half_off"
    subtotal = "tests/test_checkout.py::CheckoutTest.test_subtotal"
    assert covering["shop/discounts.py::HalfOff.apply"] == [half_off]
    assert covering["shop/pricing.py::line_total"] == [half_off, subtotal]
    assert "shop/report.py::Report.apply" not in covering


@pytest.mark.parametrize("key", ["static", "runtime"])
def test_corrupted_key_fails(key, static_edges, runtime_edges):
    """One edge removed or one wrong edge added must be caught, or the checker is useless."""
    edges = static_edges[0] if key == "static" else runtime_edges
    good = under_fixture_conventions(edges)
    victim = ("shop/pricing.py::subtotal", "shop/pricing.py::line_total")
    removed = [e for e in edges if (e["from"], e["to"]) != victim]
    added = edges + [{"from": "shop/report.py::Report.apply", "to": "shop/util.py::clamp",
                      "kinds": ["call"]}]
    for corrupted in (removed, added):
        with pytest.raises(AssertionError):
            assert_matches(corrupted, good)


def test_static_is_deterministic(repo_copy, static_edges, tmp_path):
    run_static(repo_copy, tmp_path)
    assert (tmp_path / "static.jsonl").read_bytes() == static_edges[1]


def test_runtime_tricky_constructs(tmp_path):
    """Things the fixture doesn't have: constructors, generators, calls through C code."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "m.py").write_text("""\
class Thing:
    def __init__(self):
        helper()

    @property
    def name(self):
        return "x"


class Plain:
    pass


def helper():
    return 1


def numbers():
    yield helper()


def consume(source):
    return list(source)


def square(x):
    return x * x


def use():
    Thing().name
    Plain()
    consume(numbers())
    list(map(square, [1]))
    sorted([1], key=lambda v: helper())


async def later():
    return helper()
""", encoding="utf-8", newline="\n")
    (root / "test_m.py").write_text("""\
import asyncio
import sys

import m


def test_use():
    m.use()
    asyncio.run(m.later())


def test_without_getframe(monkeypatch):
    # attrs has a test like this; the tracer must not depend on what a test can remove.
    monkeypatch.delattr(sys, "_getframe")
    m.helper()
""", encoding="utf-8", newline="\n")
    runtime.trace(root, sys.executable, tmp_path / "out", {})
    got = {(e["from"].split("::")[1], e["to"].split("::")[1]): e["kinds"]
           for e in common.read_jsonl(tmp_path / "out" / "runtime.jsonl")}
    assert got == {
        ("test_use", "use"): ["call"],
        ("test_use", "later"): ["call"],
        ("use", "Thing"): ["ctor"],          # not also a call to __init__
        ("use", "Plain"): ["ctor"],          # no __init__ at all
        ("Thing.__init__", "helper"): ["call"],
        ("use", "Thing.name"): ["call"],     # property
        ("use", "numbers"): ["call"],        # the creator, not consume() which iterates it
        ("use", "consume"): ["call"],
        ("numbers", "helper"): ["call"],
        ("use", "square"): ["call", "via_external"],
        ("use", "helper"): ["call"],     # written inside use(), in a lambda
        ("later", "helper"): ["call"],
        ("test_without_getframe", "helper"): ["call"],
    }


def test_static_redefined_names(tmp_path):
    """pyright's call hierarchy answers for only one of two functions that share a name."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "m.py").write_text("""\
def read():
    return 1


def check(value):
    return value


class Box:
    @property
    def size(self):
        return read()

    @size.setter
    def size(self, value):
        check(value)
""", encoding="utf-8", newline="\n")
    edges = run_static(root, tmp_path / "out")
    got = {(e["from"].split("::")[1], e["to"].split("::")[1]) for e in edges}
    assert {("Box.size", "read"), ("Box.size", "check")} <= got


def test_static_follows_plain_aliases(tmp_path):
    """`s = attributes = attrs` (attrs does this): calling `s` calls `attrs`."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "lib.py").write_text("""\
def attrs(cls):
    return cls


s = attributes = attrs
""", encoding="utf-8", newline="\n")
    (root / "use.py").write_text("""\
import lib


@lib.s
class A:
    pass


def build():
    lib.attributes(A)
""", encoding="utf-8", newline="\n")
    edges = run_static(root, tmp_path / "out")
    got = {(e["from"], e["to"]) for e in edges}
    assert {("use.py::<module>", "lib.py::attrs"), ("use.py::build", "lib.py::attrs")} <= got


def test_runtime_reassigned_module_name(tmp_path):
    """httpx sets __module__ = "httpx" on what it exports; the ctor edge must survive that."""
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text(
        'from ._impl import Thing\n\nThing.__module__ = "pkg"\n', encoding="utf-8")
    (root / "pkg" / "_impl.py").write_text(
        "class Thing:\n    def __init__(self):\n        pass\n", encoding="utf-8")
    (root / "test_t.py").write_text(
        "import pkg\n\n\ndef test_t():\n    pkg.Thing()\n", encoding="utf-8")
    runtime.trace(root, sys.executable, tmp_path / "out", {})
    got = {(e["from"], e["to"]): e["kinds"]
           for e in common.read_jsonl(tmp_path / "out" / "runtime.jsonl")}
    assert got == {("test_t.py::test_t", "pkg/_impl.py::Thing"): ["ctor"]}


def test_runtime_sees_import_time_calls(tmp_path):
    """A conftest usually imports the package, so its module code runs before the tests."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "lib.py").write_text(
        "def build():\n    return 1\n\n\nVALUE = build()\n", encoding="utf-8")
    (root / "conftest.py").write_text("import lib\n", encoding="utf-8")
    (root / "test_t.py").write_text("def test_t():\n    pass\n", encoding="utf-8")
    runtime.trace(root, sys.executable, tmp_path / "out", {})
    got = {(e["from"], e["to"]): e["kinds"]
           for e in common.read_jsonl(tmp_path / "out" / "runtime.jsonl")}
    assert got == {("lib.py::<module>", "lib.py::build"): ["module"]}

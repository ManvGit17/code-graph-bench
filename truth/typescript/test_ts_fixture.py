"""Checks on the TypeScript static truth, run before any real repo.

    D:\\cgb-data\\venvs\\fixture\\Scripts\\python.exe -m pytest truth/typescript
"""
import json
import shutil

import pytest

import ts_static
import pipeline
import sample_static

FIXTURE = pipeline.PROJECT / "fixture" / "typescript"
EXPECTED = json.loads((pipeline.PROJECT / "fixture" / "expected.json").read_text(
    encoding="utf-8"))["languages"]["typescript"]
CALLS = {(e["from"], e["to"]) for e in EXPECTED["calls"]}


def under_fixture_conventions(edges):
    """expected.json lists calls between its functions: constructors and module code drop out."""
    listed = set(EXPECTED["functions"])
    return {(e["from"], e["to"]) for e in edges
            if "ctor" not in e["kinds"] and e["from"] in listed and e["to"] in listed}


def assert_matches(edges, expected):
    got = under_fixture_conventions(edges)
    assert got == expected, f"missing {sorted(expected - got)}, extra {sorted(got - expected)}"


def run_static(root, out):
    ts_static.extract(root, out, {}, out / "work")
    return pipeline.read_jsonl(out / "static.jsonl")


@pytest.fixture(scope="module")
def repo_copy(tmp_path_factory):
    root = tmp_path_factory.mktemp("fixture") / "typescript"
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns("node_modules"))
    return root


@pytest.fixture(scope="module")
def static_out(repo_copy, tmp_path_factory):
    out = tmp_path_factory.mktemp("static")
    return run_static(repo_copy, out), out


def test_static_equals_expected(static_out):
    assert_matches(static_out[0], CALLS)


def test_constructor_points_at_class(static_out):
    kinds = {(e["from"], e["to"]): e["kinds"] for e in static_out[0]}
    assert kinds["test/checkout.test.ts::testCheckoutHalfOff", "src/discounts.ts::HalfOff"] == ["ctor"]


def test_symbols_cover_expected_functions(static_out):
    symbols = {r["id"] for r in pipeline.read_jsonl(static_out[1] / "symbols.jsonl")}
    assert set(EXPECTED["functions"]) <= symbols


@pytest.mark.parametrize("change", ["removed", "added"])
def test_corrupted_key_fails(change, static_out):
    """One edge removed or one wrong edge added must be caught, or the checker is useless."""
    edges = static_out[0]
    if change == "removed":
        victim = ("src/pricing.ts::subtotal", "src/pricing.ts::lineTotal")
        corrupted = [e for e in edges if (e["from"], e["to"]) != victim]
    else:
        corrupted = edges + [{"from": "src/report.ts::Report.apply", "to": "src/util.ts::clamp",
                              "kinds": ["call"]}]
    with pytest.raises(AssertionError):
        assert_matches(corrupted, CALLS)


def test_static_is_deterministic(repo_copy, static_out, tmp_path):
    run_static(repo_copy, tmp_path)
    for name in ("static.jsonl", "symbols.jsonl"):
        assert (tmp_path / name).read_bytes() == (static_out[1] / name).read_bytes()


def test_tricky_constructs(tmp_path):
    """Things the fixture doesn't have, one per rule in docs/truth-typescript.md."""
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "tsconfig.json").write_text(
        '{"compilerOptions": {"target": "es2022", "module": "esnext", "moduleResolution": "bundler",'
        ' "experimentalDecorators": true}, "include": ["src"]}', encoding="utf-8")
    (root / "src" / "lib.ts").write_text("""\
export interface Router {
  match(path: string): number;
  reset: () => void;
  name: string;
}

export type Store = { get(): number; set: (value: number) => void };

export class Base {
  constructor() {
    helper();
  }
}

export class Sub extends Base {
  constructor() {
    super();
  }
  get size(): number {
    return helper();
  }
  on = (x: number) => this.size + x;
}

export class Plain {}

export function helper(): number {
  return 1;
}

export function over(a: number): number;
export function over(a: string): number;
export function over(a: unknown): number {
  return helper();
}

export function register(target: unknown): void {}

export const alias = helper;

export const Built = (() => {
  class Inner {}
  return Inner;
})() as unknown as { new (): object };
""", encoding="utf-8", newline="\n")
    (root / "src" / "use.ts").write_text("""\
import { Sub, Plain, Built, Router, Store, alias, over, register, helper } from "./lib";

@register
class Marked {}

export const run = (router: Router, store: Store) => {
  router.match("/");
  router.reset();
  store.set(store.get());
  const sub = new Sub();
  new Plain();
  new Built();
  sub.on(1);
  over("a");
  alias();
  [1].forEach(() => helper());
  function inner() {
    return sub.size;
  }
  const passed = [1].map(over);
  return inner();
};

run(null as never, null as never);
""", encoding="utf-8", newline="\n")
    edges = run_static(root, tmp_path / "out")
    got = {(e["from"].removeprefix("src/"), e["to"].removeprefix("src/")): e["kinds"] for e in edges}
    lib, use = "lib.ts::", "use.ts::"
    assert got == {
        (lib + "Base.constructor", lib + "helper"): ["call"],
        (lib + "Sub.constructor", lib + "Base.constructor"): ["call"],  # super()
        (lib + "Sub.size", lib + "helper"): ["call"],
        (lib + "Sub.on", lib + "Sub.size"): ["property"],
        (lib + "over", lib + "helper"): ["call"],
        (use + "<module>", lib + "register"): ["decorator", "module"],
        (use + "run", lib + "Router.match"): ["call"],   # the declared interface method
        (use + "run", lib + "Router.reset"): ["call"],   # the same, written as a property
        (use + "run", lib + "Store.get"): ["call"],
        (use + "run", lib + "Store.set"): ["call"],
        (use + "run", lib + "Sub"): ["ctor"],
        (use + "run", lib + "Plain"): ["ctor"],
        (use + "run", lib + "Inner"): ["ctor"],          # `new Built()`
        (use + "run", lib + "Sub.on"): ["call"],
        (use + "run", lib + "over"): ["call"],           # overloads share one id
        (use + "run", lib + "helper"): ["call"],         # through `alias`, and in a callback
        (use + "run.inner", lib + "Sub.size"): ["property"],
        (use + "run", use + "run.inner"): ["call"],
        (use + "<module>", use + "run"): ["module"],
    }


def test_hand_check_name_search():
    """The sampler's "disagreement" group depends on it."""
    texts = sample_static.read_sources(FIXTURE, sample_static.SOURCES["typescript"])
    assert sample_static.files_naming("src/pricing.ts::lineTotal", texts, 3) == {"src/pricing.ts"}
    assert sample_static.files_naming("src/util.ts::clamp", texts, 1) == {"src/discounts.ts"}
    assert sample_static.is_test_file("test/checkout.test.ts::testSubtotal")
    assert not sample_static.is_test_file("src/pricing.ts::subtotal")


def test_waits_for_the_project_to_load(tmp_path):
    """A call that only resolves with types loaded. The server's syntax-only process once
    answered first, without types, and the edge was silently missing."""
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "tsconfig.json").write_text(
        '{"compilerOptions": {"target": "esnext", "strict": true}, "include": ["src"]}',
        encoding="utf-8")
    (root / "src" / "a.ts").write_text("""\
export class Item {
  run() {}
}

export function go(items: Item[]) {
  items.find((item) => item)?.run();
}
""", encoding="utf-8", newline="\n")
    edges = run_static(root, tmp_path / "out")
    assert [(e["from"], e["to"]) for e in edges] == [("src/a.ts::go", "src/a.ts::Item.run")]

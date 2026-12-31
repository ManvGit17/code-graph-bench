"""Checks on the TypeScript runtime truth, run before any real repo.

    D:\\cgb-data\\venvs\\fixture\\Scripts\\python.exe -m pytest truth/typescript/test_ts_runtime.py

The fixture runs with Node's own test runner. The tricky cases run in Vitest, with the packages of
each corpus repo in turn, because each repo has its own Vitest version.
"""
import json
import os
import re
import subprocess

import pytest

import test_ts_fixture as static
import ts_runtime
import ts_static
import pipeline

DISPATCH = {(d["from"], d["also"]) for d in static.EXPECTED["may_dispatch_to"]}
DECLARED = {(d["from"], d["declared"]) for d in static.EXPECTED["may_dispatch_to"]}


def test_fixture_equals_expected(tmp_path):
    copy, raw = tmp_path / "copy", tmp_path / "raw"
    static.shutil.copytree(static.FIXTURE, copy)
    raw.mkdir()
    ts_static.list_symbols(copy, tmp_path / "listing.json")
    sites = ts_runtime.instrument(copy, tmp_path / "listing.json", tmp_path / "sites.json")
    test_file = "test/checkout.test.ts"
    subprocess.run(["node", "--test", test_file], cwd=copy, check=True, capture_output=True,
                   env={**os.environ, **ts_runtime.hook_environment(copy, raw), "CGB_TEST_FILE": str(copy / test_file)})
    edges, covering, notes = ts_runtime.translate(ts_runtime.read_raw(raw), ts_runtime.Names(sites))
    # The runtime key names the override that ran, not the declared method.
    static.assert_matches(edges, static.CALLS - DECLARED | DISPATCH)
    assert not notes["misplaced"] and not notes["problems"]
    kinds = {(e["from"], e["to"]): e["kinds"] for e in edges}
    assert kinds[f"{test_file}::testCheckoutHalfOff", "src/discounts.ts::HalfOff"] == ["ctor"]
    covered = {c["function"]: c["tests"] for c in covering}
    assert covered["src/pricing.ts::lineTotal"] == [test_file]
    assert "src/report.ts::Report.apply" not in covered and "src/discounts.ts::Discount.apply" not in covered


LIB = """\
'use strict'
export interface Shape { area(): number }
export async function leaf(n: number): Promise<number> { await null; return n }
export const add = (a: number, b: number): number => a + b
export const pair = (a: number) => ({ a, b: add(a, 1) })
export async function chain(n: number) {
  const one = await leaf(n)
  return add(one, 1)
}
export function mapped(xs: number[]) { return xs.map((x) => add(x, 1)) }
export function direct(xs: number[]) { return xs.map(twice) }
export function twice(x: number) { return x * 2 }
export class Plain { n = add(1, 1) }
export class Base { constructor(readonly made = add(1, 2)) {} }
export class Quiet extends Base {}
export class Loud extends Base { constructor(readonly k = add(5, 5)) { super(k) } }
export class Louder extends Plain { constructor() { super() } }
export class Counter {
  #n = 0
  static #made = 0
  get value() { return this.#n }
  up = (by = add(0, 1)) => { this.#n += by; return this }
  static make() { return new this() }
}
export function* gen(n: number) { yield add(n, 1) }
export function spread() { return [...gen(1)] }
export function loop() { let t = 0; for (const x of gen(2)) t += x; return t }
export async function* agen() { yield add(1, 1) }
export async function drain() { for await (const _ of agen()) { twice(1) } }
export function later() { return Promise.resolve(1).then((v) => add(v, 1)) }
export function timer() { return new Promise((done) => setTimeout(() => done(twice(2)), 1)) }
export function shape(): Shape { return { area() { return twice(3) } } }
export function area(s: Shape) { return s.area() }
export const Built = (() => { class Inner { constructor() { twice(4) } } return Inner })()
export function over(a: number): number
export function over(a: string): number
export function over(a: unknown): number { return twice(Number(a)) }
export function sorted(xs: number[]) { return xs.sort((a, b) => compare(a, b)) }
export const compare = (a: number, b: number) => a - b
export const curry = (a: number) => (b: number) => add(a, b)
export function outer() { function inner() { return twice(1) } return inner() }
export function fail(): never { throw new Oops('no') }
export class Oops extends Error { constructor(m: string) { super(m); twice(9) } }
export function viaFake() { return twice(1) }
export function viaPlain() { return twice(1) }
export function viaOwn() { return twice(1) }
export class Named extends Error { get name() { return String(twice(3)) } }
export function readsStack() { try { return new Named('x').stack } catch { return 'the hook threw' } }
export const loaded = add(7, 7)
"""

TEST = """\
import * as lib from '../src/lib.ts'
function helper() { return lib.spread() }
test('all', async () => {
  expect(await Promise.all([lib.chain(1), lib.chain(2)])).toEqual([2, 3])
  expect(lib.pair(1)).toEqual({ a: 1, b: 2 })
  lib.mapped([1]); lib.direct([1]); new lib.Plain(); new lib.Quiet(); new lib.Loud(); new lib.Louder()
  const c = new lib.Counter()
  expect(c.up().value).toBe(1)
  expect(Object.keys(c)).toEqual(['up'])
  lib.Counter.make()
  helper(); lib.loop(); await lib.drain(); await lib.later(); await lib.timer()
  lib.area(lib.shape()); new lib.Built(); lib.over('1'); lib.sorted([2, 1]); lib.curry(1)(2); lib.outer()
  expect(() => lib.fail()).toThrow('no')
  expect(lib.add.length).toBe(2)
  expect(lib.add.name).toBe('add')
})
test('with a changed Error', () => {
  const before = Error, prepare = Error.prepareStackTrace
  globalThis.Error = function Fake(...args) { return new before(...args) } as never  // zustand's devtools tests
  try { lib.viaFake() } finally { globalThis.Error = before }
  Error.prepareStackTrace = undefined  // React, while it builds an error text
  try { lib.viaPlain() } finally { Error.prepareStackTrace = prepare }
  Error.prepareStackTrace = () => 'mine'
  try { lib.viaOwn(); expect(new Error('x').stack).toBe('mine') } finally { Error.prepareStackTrace = prepare }
})
test('an error whose name is a getter', () => {
  expect(lib.readsStack()).toContain('lib.ts')  // Vitest asks for the name while it writes the stack
})
test.skip('skipped', () => {})
"""

EDGES = {
    ("chain", "leaf"): ["call"],
    ("chain", "add"): ["call"],            # after an await, with two chains running at once
    ("pair", "add"): ["call"],
    ("mapped", "add"): ["call"],           # an unnamed callback counts as `mapped`
    ("direct", "twice"): ["call", "via_external"],
    ("<module>", "add"): ["module"],       # `loaded`, and the fields of Plain
    ("Base.constructor", "add"): ["call"],
    ("Loud.constructor", "add"): ["call"],  # in a default value
    ("Loud.constructor", "Base.constructor"): ["call"],  # super(k)
    ("Counter.make", "Counter"): ["ctor"],
    ("Counter.up", "add"): ["call"],
    ("gen", "add"): ["call"],
    ("spread", "gen"): ["call"],
    ("loop", "gen"): ["call"],
    ("agen", "add"): ["call"],
    ("drain", "agen"): ["call"],
    ("drain", "twice"): ["call"],
    ("later", "add"): ["call"],
    ("timer", "twice"): ["call"],
    ("shape", "twice"): ["call"],          # a method in an object literal counts as `shape`
    ("Inner.constructor", "twice"): ["call"],
    ("over", "twice"): ["call"],
    ("sorted", "compare"): ["call"],
    ("curry", "add"): ["call"],
    ("outer", "outer.inner"): ["call"],
    ("outer.inner", "twice"): ["call"],
    ("fail", "Oops"): ["ctor"],
    ("Oops.constructor", "twice"): ["call"],
    ("viaFake", "twice"): ["call"],
    ("viaPlain", "twice"): ["call"],
    ("viaOwn", "twice"): ["call"],
    ("readsStack", "Named"): ["ctor"],
}
FROM_TEST = {
    "chain", "pair", "mapped", "direct", "loop", "drain", "later", "timer", "area", "shape", "over", "sorted",
    "curry", "outer", "fail", "viaFake", "viaPlain", "viaOwn", "readsStack", "Counter.up", "Counter.make"}
MADE_IN_TEST = {"Plain", "Quiet", "Loud", "Louder", "Counter", "Inner"}


def run(tmp_path, name, files, config="{ test: { globals: true } }", problems=()):
    """Trace a small repo that uses the packages of corpus repo `name`."""
    packages = pipeline.clone_dir("typescript", pipeline.load_corpus("typescript")[name]) / "node_modules"
    if not (packages / "vitest").exists():
        pytest.skip(f"{name} is not installed")
    repo, out, work = tmp_path / "repo", tmp_path / "out", tmp_path / "work"
    for rel, text in {"package.json": '{"name": "small", "type": "module"}',
                      "vitest.config.mjs": f"export default {config}\n", **files}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8", newline="\n")
    try:
        ts_runtime.trace(repo, out, {}, work, packages)
    finally:
        ts_runtime.remove_copy(work / "repo")
    assert (packages / "vitest").exists()  # deleting the copy left the packages alone
    edges = {(e["from"], e["to"]): e["kinds"] for e in pipeline.read_jsonl(out / "runtime.jsonl")}
    covered = {c["function"]: c["tests"] for c in pipeline.read_jsonl(out / "tests_covering.jsonl")}
    summary, meta, no_body = (json.loads((out / n).read_text(encoding="utf-8"))
                              for n in ("tests-summary.json", "meta_runtime.json", "no_body.json"))
    assert summary["differences"] == {} and summary["traced"]["failed"] == 0, summary
    assert meta["counts"]["misplaced"] == []
    assert sorted(re.sub(r"\d+", "N", p) for p in meta["counts"]["problems"]) == sorted(problems)
    return edges, covered, summary, no_body


@pytest.mark.parametrize("name", ["zustand", "h3", "hono"])
def test_tricky_constructs(tmp_path, name):
    other = "import { twice } from '../src/lib.ts'\ntest('b', () => { expect(twice(1)).toBe(2) })\n"
    edges, covered, summary, no_body = run(
        tmp_path, name, {"src/lib.ts": LIB, "test/a.test.ts": TEST, "test/b.test.ts": other},
        problems=["function N ran while a stack text was being written"] * 2)  # Named.name, and twice in it
    lib, test = "src/lib.ts::", "test/a.test.ts::"
    expected = {(lib + a, lib + b): kinds for (a, b), kinds in EDGES.items()}
    expected |= {(test + "<module>", lib + b): ["module"] for b in FROM_TEST}
    expected |= {(test + "<module>", lib + b): ["ctor", "module"] for b in MADE_IN_TEST}
    expected |= {(test + "<module>", lib + "Counter.value"): ["module", "property"],
                 (test + "<module>", test + "helper"): ["module"],
                 (test + "helper", lib + "spread"): ["call"],
                 ("test/b.test.ts::<module>", lib + "twice"): ["module"]}
    # The test calls add only to read its length and name, so there is no edge for that.
    assert edges == expected
    assert summary["traced"] == {"passed": 4, "failed": 0, "skipped": 1}
    assert covered[lib + "twice"] == ["test/a.test.ts", "test/b.test.ts"]
    assert covered[lib + "Counter"] == ["test/a.test.ts"]
    assert no_body == [lib + "Shape.area"]


def test_lost_line_numbers():
    """h3's encoding.test.ts mocks a file and keeps the original. Vitest then gives line numbers of
    its own changed copy. That shows in a function's own position, and callers there are not guessed."""
    lib = "src/lib.ts"
    names = ts_runtime.Names({
        "hooks": [{"id": f"{lib}::{n}", "kind": "function", "generator": False} for n in ("low", "top")],
        "files": {lib: {"scopes": [{"id": f"{lib}::low", "start": [1, 0], "end": [5, 1]},
                                   {"id": f"{lib}::top", "start": [7, 0], "end": [9, 1]}],
                        "classes": [], "supers": [], "inserts": []},
                  "a.test.ts": {"scopes": [], "classes": [], "supers": [], "inserts": []}}})

    def frame(file, line, name=""):
        return ts_runtime.Frame(file, line, 2, False, 0, name)

    test = frame("a.test.ts", 3)
    good = {(0, (frame(lib, 2, "low"), frame(lib, 8, "top")), "raw-1"), (1, (frame(lib, 7, "top"), test), "raw-1")}
    # Another process, every line of the file 6 too low: `top` calling `low` would look like `low` calling itself.
    lost = {(0, (frame(lib, 1, "low"), frame(lib, 2, "top")), "raw-2"), (1, (frame(lib, 1, "top"), test), "raw-2")}
    for events in (good | lost, lost):
        edges, _, notes = ts_runtime.translate((events, set(), {}), names)
        found = {(e["from"], e["to"]) for e in edges}
        assert found == {("a.test.ts::<module>", f"{lib}::top")} | ({(f"{lib}::top", f"{lib}::low")} if events != lost else set())
        assert notes["misplaced"] == [f"{lib}::top"]
        assert notes["dropped"] == {"the caller's line number was lost": 1}


def test_components(tmp_path):
    """React in a browser-like page, as in zustand: the renderer runs the component."""
    app = """\
import { useState } from 'react'
export function useDouble(n: number) { const [x] = useState(n); return x * 2 }
export const Label = ({ n }: { n: number }) => <b>{useDouble(n)}</b>
export function App() { return <Label n={2} /> }
"""
    test = """\
import { render } from '@testing-library/react'
import { App } from '../src/app.tsx'
function show() { return render(<App />) }
test('shows', async () => { expect((await show().findByText('4')).tagName).toBe('B') })
"""
    edges, covered, _, _ = run(tmp_path, "zustand", {"src/app.tsx": app, "test/app.test.tsx": test,
                                                     "tsconfig.json": '{"compilerOptions": {"jsx": "react-jsx"}}'},
                               "{ test: { globals: true, environment: 'jsdom' } }")
    app, test = "src/app.tsx::", "test/app.test.tsx::"
    assert edges == {
        (test + "<module>", test + "show"): ["module"],
        (test + "show", app + "App"): ["call", "via_external"],
        (test + "show", app + "Label"): ["call", "via_external"],
        (app + "Label", app + "useDouble"): ["call"],
    }
    assert covered[app + "useDouble"] == ["test/app.test.tsx"]

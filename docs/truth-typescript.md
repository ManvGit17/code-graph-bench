# TypeScript ground truth: rules, method and limits

Written on 2026-12-20, before any corpus repo was extracted. Phase 3a built the **static truth**: calls that TypeScript 5.9.3's language server can prove from the source. Phase 3b Part 3 added the runtime truth (see "How runtime truth is recorded"). The static key is not "all calls": a call on a value with no known type is missing by design.

## What counts as an edge

- **Node ids:** `<path from repo root>::<qualified name>`, e.g. `src/hono-base.ts::Hono.route`. Module-level code is `<path>::<module>`.
- **Symbols** are listed with the TypeScript compiler API (`truth/typescript/list_symbols.js`):
  - function declarations, class methods, getters, setters and constructors (`Class.constructor`);
  - arrow and function expressions assigned to a `const`, `let`, `var` or class property, named after it;
  - classes;
  - methods declared in an interface or in `type X = { ... }`, written either `get(): T` or `get: () => T`, so that a call through a type has a declared target. A property typed by a name (`set: SetState<T>`) is not one: that would need the type checker to know it is a function. (Function-typed properties and `type` literals were added on 2026-12-20, after reading the first static keys and before any tool was run.)
- **Everything else folds into the named function around it**, or into `<module>`: anonymous callbacks, and methods written inside object literals. Overloads, and getter and setter, share one id.
- **A class body is not a caller** (as in Python): a call in a field initialiser belongs to the function or module around the class. A call in a parameter's default value belongs to the function itself.

| kind | meaning |
|---|---|
| `call` | a function or method call, a tagged template, or `super(...)` (which points at the base class's constructor) |
| `ctor` | `new C()`; the edge points at the class, not at `C.constructor` |
| `decorator` | applying a decorator; the caller is the scope around the definition |
| `module` | the caller is module-level code |
| `property` | reading or writing a getter or setter; scored apart, as in Python |
| `jsx` | `<Component />`; the component is run by the renderer, so this is scored apart |

A method passed around without being called (`items.map(format)`) is not an edge.

- **Dispatch:** an edge points at the declared method (the interface's or base class's). Which override runs is a runtime fact.
- **Out of scope:** targets outside the repo, including `node_modules`. Folders named `.git`, `node_modules`, `dist`, `build` and `coverage` are not read. JavaScript files are not read.

## The "tests" question is answered by test file

Decided by the user on 2026-12-20, before any query was drawn or any tool run. In these repos most tests are unnamed `it(...)` callbacks, so there is usually no test function to name.

- A **test file** has `.test.` or `.spec.` in its name (Vitest's default). Helpers beside the tests are not test files.
- The answer to tests(X) is the set of test files that reach X through calls, at any depth. A call from a test file's module code counts.
- A tool's answer is reduced to files the same way: any node it returns that is in a test file counts as that file. Every tool is treated alike.
- A tool may name an anonymous callback (`test:adds two@L5`). Such a label, with a file and a line, is read as the code around that line, as the key does. A name that is an identifier and matches nothing stays unmapped, and wrong.
- impact2 is unchanged: it still leaves out module code, as in Python. For TypeScript that leaves out most test callers, and the results page says so.
- TypeScript "tests" figures count files, Python's count functions, so the two are not comparable, and the table says so.

## Queries and scoring

Decided before any tool was run on a corpus repo. Where not said, the rules are Python's (`track-a.md`).

- **Queries** (`track_a/make_queries.py typescript`): per repo 100 symbols outside tests (50 functions, 40 methods, 10 classes, filled from the other kinds where a repo is short; a tenth of each with no caller) plus the hand-checked ones. zustand has only 74, so all are asked. The file's hash is in `track_a/queries/typescript.meta.json`.
- **Scored apart:** `jsx` and `property` edges, like decorators and module code.
- **Implementations are neutral** (approved with the plan): where the key expects an interface or base-class method, an implementation of it in a callees answer is neither right nor wrong. The other way round follows the same idea, added when scoring was written: asked about the implementation, an answer the key gives for the declared method is neither. The pairs come from the type checker (`truth/typescript/list_overrides.js`), not from the key.
- **`C.constructor`** is treated as Python's `C.__init__`.
- **Tools get the source without `node_modules`**, as the Python copies had no installed packages. The static key was extracted with them.
- prism does not support TypeScript. Serena is scored against the runtime key only: the static one is made with the same language server.

## How static truth is extracted

1. The compiler API lists every symbol and every call site, with the node each site belongs to.
2. Each call site is resolved with "go to definition" on `typescript-language-server` 6.1.0, forced to use TypeScript 5.9.3 and not a copy inside the repo. The server reads each file's own `tsconfig.json`.
   The server's syntax-only process is turned off (`useSyntaxServer: never`). By default it answers while a project is still loading, without types.
3. A target that is a plain alias (`const s = attrs`) is followed to what it names. So is a class handed back by an immediately called function, `const X = (() => { class Y {} ... return Y })()`, the way h3 defines `H3`. That second case was **added on 2026-12-20, after the hand-check** showed `new H3()` had no edge, and before any tool was run on TypeScript.
4. As a check, the server's reverse query (`incomingCalls`) runs on a random 10% of symbols, and disagreements are listed in `meta_static.json`.

**Change from the plan:** the plan said "call hierarchy for calls inside functions, go to definition for the rest", as in Python. TypeScript's call hierarchy also counts a method that is only referenced as a call, so its answers would have to be filtered by our own list of call sites anyway. Every site is therefore resolved with "go to definition", and the call hierarchy is used only for the reverse check.

## How runtime truth is recorded (Part 3)

`truth/typescript/ts_runtime.py`, one repo at a time:

1. The repo is copied to `D:\cgb-data\work\truth-runtime`. Its `node_modules` is a new folder of links to the clone's packages. h3 has a package link to itself; in the copy it points to the copy.
2. Vitest runs the tests in the copy, with coverage and type checking off, 2 workers and low priority.
3. `instrument.js` adds one statement to the start of every named function, on the same line. Which functions, and their ids, come from `list_symbols.js`, so both keys use the same names.
4. The tests run again. `hook.mjs` reads the call stack at each start. The nearest repo function on it is the caller. The two runs' results are compared, test by test.

Rules:

- **Unnamed callbacks and methods in object literals** count as the named function around them, or `<module>`, as in the static key.
- **`via_external`:** library code or a built-in was between caller and callee every time, as in `items.map(format)`.
- **After an `await`** the function is back on the real stack, so its calls are its own. Functions still waiting for it are marked async on the stack and are not callers.
- **`new C()`** points at `C`. A class with no written constructor gets the hook in a private field. `super()` counts only when it is written and the base class has a constructor.
- **Generators** are recorded at their first `next()`, not when they are created.
- **`<Component />`** is run by the renderer: the caller is the nearest repo code below the renderer.
- **A symbol with no code** (an interface method, `declare`) never runs. They are listed in `no_body.json` and not judged.
- **Tests covering X:** the test files during which X started.
- **While an error's stack text is being written,** no second stack can be read. Only a getter such as an error's `name` can run then, asked for by whoever writes the text. No caller is recorded for it; `meta_runtime.json` counts these under `problems`.
- **A single test may take 120 seconds** in both runs, instead of Vitest's 5. Recording makes a few very large tests slow; without this they fail on time alone.
- **One test file is left out of both runs:** h3's `test/unit/cli.test.ts`. On Windows it either opens ten pages in the real browser or, with the protection it sets, Node cannot start. It holds one call, which no question asks about.

As a check on the positions, each function's own place on the stack must fall inside that function. Any that does not is listed as `misplaced` in `meta_runtime.json`. It means that the test process has lost that file's line numbers, so no caller in that file is taken from that process. This happened once: h3's `encoding.test.ts` mocks a file and keeps the original. Four wrong calls were removed; all four are recorded rightly by other tests.

**Scoring with the runtime key** (written in the plan before any tool was scored with it): naming the declared method instead of the implementation that ran is neither right nor wrong, and a symbol in `no_body.json` is not judged, as a callee or as the symbol asked about.

Runs kept their recordings, so `python truth/typescript/retranslate.py` can work the key out again after a change in the naming rules, without running a test. `python truth/typescript/compare_ts_keys.py` compares the two keys and writes `docs/results/typescript-keys.md`.

The peak memory in h3's `meta_runtime.json` is not usable: Windows reported an impossible number. No page uses it.

## Known misses

- A class or function built by any other call is not followed. Where h3's `H3` is typed as `typeof import(...).H3` (its `dist.test.ts`), `new H3()` still has no edge.
- A folder with its own `tsconfig.json` can fail to resolve an import that the rest of the repo resolves. Seen in hono's `benchmarks/routers`, whose `NodeNext` setting cannot follow an import without a file extension.
- A call through a parameter or a destructured name (`const { setState } = store`) has no edge to the method behind it. The runtime key has these.
- **Five wrong edges in the static key**, found with the runtime key on 2026-12-29. A call to a parameter that is declared on the first line of its function was credited to that function. In most cases this is a function that seems to call itself, which scoring ignores. In five the caller is a nested function; they are listed in `docs/results/typescript-keys.md`. The key was final and is unchanged, as with Java's five misses in gson.

## Dependencies

`node_modules` is installed from each repo's lockfile with install scripts off (`--ignore-scripts`), under the clone in `D:\cgb-data`. `meta_static.json` records whether it was there. Without it, types that come from dependencies do not resolve.

## Fixture checks

`truth/typescript/test_ts_fixture.py`: static truth equals `fixture/expected.json` under its conventions (constructors and module code dropped), a removed or an added edge fails, two runs give identical bytes, and one extra test holds a case for each rule above.

## Hand-check

As for Python, with the differences Phase 3a forces: 25 symbols (seed fixed; 8 where the static key and a plain name search point at different files; test files left out), and the user re-checks 5. Claude listed each symbol's true callers from the source into `truth/typescript/handcheck.csv` without opening the key, and `handcheck_report.py` marks the key against that list.

How the list was made, and what limits it:

- A name search found candidate call sites, judged by reading. For the four symbols with many callers (`new H3`, `new HTTPError`, `new Context`, `devtools`) a short syntax pattern listed every site and the function around it. The pattern shares no code with the extractor and resolves nothing.
- One symbol is left out of the scores: h3's `callLayer.next` is handed to every middleware, so its callers cannot be listed by reading.
- **Corrections after comparing.** Seven rows were added: a caller inside a named function `run`; two in h3's `dist.test.ts`, which declares `H3` and `HTTPError` with the types from `src`; and four that construct `H3` as `new lib.H3()`, which the syntax pattern did not match (the key had them). They are labelled in `handcheck.csv`. A list corrected this way can favour the key: a caller that both miss stays unfound. The uncorrected list is in `results/phase3a/first-pass/`.
- **A bug found by the comparison (2026-12-20).** The language server's syntax-only process was answering while projects were still loading, so the first keys were missing calls, by an amount that depended on timing. The hand-check exposed it: a call on the result of `array.find()` had no edge. It was fixed, a test added, and the keys re-run. Figures from before the fix are not results.
- The 8 "disagreement" symbols were drawn using the first, incomplete key. The sample is kept, not redrawn, because the caller list is tied to it.

Before the rule for `H3` was added, 35 of the 42 missing callers were `new H3()`; `results/phase3a/before-iife-rule/same-list/` scores that earlier key against the final caller list. Because the rule was written after seeing this sample, recall on `H3` is not an independent test of the key. The other misses: the hook returned by `createWithEqualityFn`; an option read from an object whose type TypeScript infers from a literal (`options.partialize`); a method called by a computed name (`req[cacheKey]()`); a method on a variable typed by another declaration; a function handed to `JSON.parse`; and the `benchmarks/routers` case above.

A second extraction on the same code gave byte-identical `static.jsonl` and `symbols.jsonl` for all three repos (2026-12-20). The same comparison with the uncorrected list is in `results/phase3a/first-pass/against-final-key/`.

## Results

Everything between the markers is written by `python truth/python/handcheck_report.py typescript`.

<!-- generated: begin -->
| repo | commit | symbols | static edges | source hash |
| --- | --- | --- | --- | --- |
| zustand | e76346b36c1e | 183 | 201 | b50cd161857d |
| h3 | 238aa8ae9ec5 | 709 | 1425 | 88fd42d5e72d |
| hono | 97c6fe1f1229 | 1246 | 2339 | 52f65414c1dc |

Hand-check of 24 symbols (their callers), with 95% Wilson intervals. 1 of the 25 sampled are left out because their callers cannot be listed by reading the source. Intervals treat edges as independent, so they are narrower than they should be when a few symbols have many callers.

| key | edges emitted | precision | recall (all true callers) | recall (direct calls only) | recall, mean per symbol |
| --- | --- | --- | --- | --- | --- |
| static | 137 | 1.00 [0.97, 1.00] (137/137) | 0.94 [0.89, 0.97] (137/145) | 0.98 [0.94, 0.99] (133/136) | 0.80 (20 symbols) |

User re-check: 5 of 5 done; agreed on 1.00 [0.57, 1.00] (5/5).
<!-- generated: end -->

## Running it

```powershell
D:\cgb-data\venvs\fixture\Scripts\python.exe -m pytest truth/typescript
```

The heavy steps are started by the user, in this order:

```powershell
corpus\fetch.ps1 -Lang typescript
truth\setup_envs.ps1 -Lang typescript
truth\static.ps1 -Lang typescript
truth\runtime.ps1 -Lang typescript -Repo 'zustand,h3,hono'
```

Working files are under `D:\cgb-data\truth\typescript\`. Gzipped copies for publishing go to `truth/data/typescript/`; the process list is left out of those copies.

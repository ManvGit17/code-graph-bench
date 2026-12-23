# TypeScript ground truth: rules, method and limits

Written on 2026-12-20, before any corpus repo was extracted. Phase 3a has **static truth only**: calls that TypeScript 5.9.3's language server can prove from the source. Runtime truth is Phase 3b. It is not "all calls": a call on a value with no known type is missing by design.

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
- impact2 is unchanged: it still leaves out module code, as in Python. For TypeScript that leaves out most test callers, and the results page says so.
- TypeScript "tests" figures count files, Python's count functions, so the two are not comparable, and the table says so.

## How static truth is extracted

1. The compiler API lists every symbol and every call site, with the node each site belongs to.
2. Each call site is resolved with "go to definition" on `typescript-language-server` 6.1.0, forced to use TypeScript 5.9.3 and not a copy inside the repo. The server reads each file's own `tsconfig.json`.
3. A target that is a plain alias (`const s = attrs`) is followed to what it names.
4. As a check, the server's reverse query (`incomingCalls`) runs on a random 10% of symbols, and disagreements are listed in `meta_static.json`.

**Change from the plan:** the plan said "call hierarchy for calls inside functions, go to definition for the rest", as in Python. TypeScript's call hierarchy also counts a method that is only referenced as a call, so its answers would have to be filtered by our own list of call sites anyway. Every site is therefore resolved with "go to definition", and the call hierarchy is used only for the reverse check.

## Known misses

- A class or function built by a call is not followed. The main case: h3 defines `H3` as the result of an immediately called function, so `new H3()` has no edge.
- A call through a parameter or a destructured name (`const { setState } = store`) has no edge to the method behind it.

## Dependencies

`node_modules` is installed from each repo's lockfile with install scripts off (`--ignore-scripts`), under the clone in `D:\cgb-data`. `meta_static.json` records whether it was there. Without it, types that come from dependencies do not resolve.

## Fixture checks

`truth/typescript/test_ts_fixture.py`: static truth equals `fixture/expected.json` under its conventions (constructors and module code dropped), a removed or an added edge fails, two runs give identical bytes, and one extra test holds a case for each rule above.

## Results

Everything between the markers is written by `python truth/python/handcheck_report.py typescript`.

<!-- generated: begin -->
| repo | commit | symbols | static edges | source hash |
| --- | --- | --- | --- | --- |
| zustand | e76346b36c1e | 183 | 199 | b50cd161857d |
| h3 | 238aa8ae9ec5 | 709 | 1385 | 88fd42d5e72d |
| hono | 97c6fe1f1229 | 1246 | 2339 | 52f65414c1dc |

Hand-check of 24 symbols (their callers), with 95% Wilson intervals. 1 of the 25 sampled are left out because their callers cannot be listed by reading the source. Intervals treat edges as independent, so they are narrower than they should be when a few symbols have many callers.

| key | edges emitted | precision | recall (all true callers) | recall (direct calls only) | recall, mean per symbol |
| --- | --- | --- | --- | --- | --- |
| static | 97 | 0.98 [0.93, 0.99] (95/97) | 0.69 [0.61, 0.76] (95/138) | 0.71 [0.63, 0.78] (92/129) | 0.69 (20 symbols) |

User re-check: 0 of 5 done; agreed on n/a.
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
```

Working files are under `D:\cgb-data\truth\typescript\`. Gzipped copies for publishing go to `truth/data/typescript/`; the process list is left out of those copies.

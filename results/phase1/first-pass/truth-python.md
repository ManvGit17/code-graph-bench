# Python ground truth: rules, method and limits

Two answer keys are built for each repo in `corpus/python.toml`. They are never merged.

- **Static truth** (`static.jsonl`): calls that pyright 1.1.414 can prove from the source. It is not "all calls": a call on a receiver with no known type is missing by design.
- **Runtime truth** (`runtime.jsonl`, `tests_covering.jsonl`): calls that really happened while the repo's own tests ran. It only knows the code the tests exercise.

## What counts as an edge

- **Node ids:** `<path from repo root>::<qualified name>`, e.g. `src/click/core.py::Command.invoke`. Module-level code is `<path>::<module>`. `f.<locals>.g` is `f.g`. Lambdas and comprehensions belong to the named function around them. A class body is not a caller: a call there belongs to the function or module around the class.
- **Symbols** are every function, method and class, listed with Python's own `ast` module. Property getter and setter, and `@overload` versions, share one id.
- **Kinds** (a list on each edge):

| kind | meaning |
|---|---|
| `call` | a plain function or method call |
| `ctor` | calling a class; the edge points at the class. The implicit `__init__` is not a second edge |
| `decorator` | applying a decorator; the caller is the scope of the definition |
| `module` | the caller is module-level code |
| `via_external` | runtime only: every time it happened, the call went through library, C or generated code |

- **Out of scope:** targets outside the repo. Static extraction counts them in its metadata. The tracer doesn't count them.

## How static truth is extracted

- Calls inside function bodies come from pyright's call hierarchy. Calls outside them (module level, class bodies, decorators, default values) are not reported by the call hierarchy, so each is resolved with "go to definition".
- When two functions share a name (property getter and setter), the call hierarchy answers for only one, so their calls are also resolved with "go to definition". A property that is only read, not called, inside such a function can still be missed.
- The same settings are used for every repo: a `pyrightconfig.json` written into a copy of the repo replaces the repo's own pyright settings.
- **Change from the plan:** in that copy, a stub `x.pyi` that sits beside `x.py` is removed (listed in `meta_static.json`). Otherwise pyright points calls at the stub, which is not a node. attrs ships such stubs.
- As a check, the reverse query (`incomingCalls`) runs on a random 10% of symbols. Disagreements are listed in `meta_static.json`. The reverse query also counts a bare reference such as `items.append(self.method)` as a call, so a few "only incoming" entries are expected. It does not report decorator applications, which come from "go to definition", so those show up as "only outgoing".

## How runtime truth is recorded

`trace_plugin.py` uses `sys.monitoring`. The test suite runs twice, untraced then traced, and every test whose outcome differs is listed.

Known limits:

- A generator or coroutine is credited to the function that created it, as static analysis does.
- A callback run lazily (e.g. `for x in map(f, xs)`) leaves no sign of the C code in between, so it is tagged `call`, not `via_external`.
- Calls made in subprocesses that the tests start are not traced.
- A decorator that wraps a function gives caller → wrapper, then wrapper → original only if the wrapper is in the repo. Static truth gives caller → original.

## Fixture checks

`test_fixture.py` compares both keys with `fixture/expected.json` using that file's narrower conventions: constructors and module-level code are dropped, and a call through the decorator's unlisted `wrapper` is joined into one edge.

## Hand-check

`sample.py` draws 50 symbols (seed fixed; 15 where the two keys disagree; test files left out). Claude lists each one's true callers from the source into `handcheck.csv`, without the keys in front of it. `handcheck_report.py` then marks every edge of each key right, wrong or missing. The user re-checks 10 of the 50.

## Running it

Fixture checks first (the environment is `D:\cgb-data\venvs\fixture`, Python 3.13 with pytest 9.0.0):

```powershell
D:\cgb-data\venvs\fixture\Scripts\python.exe -m pytest truth/python/test_fixture.py
```

The heavy steps are started by the user, in this order:

```powershell
corpus\fetch.ps1 -Lang python
truth\python\setup_envs.ps1
truth\python\static.ps1
truth\python\runtime.ps1
```

Working files are under `D:\cgb-data\truth\python\`. Gzipped copies for publishing go to `truth/data/python/`; the process list is left out of those copies.

## Results

Everything between the markers is written by `handcheck_report.py`.

<!-- generated: begin -->
| repo | symbols | static edges | runtime edges | untraced pass/fail/skip | traced pass/fail/skip | tests that differ |
| --- | --- | --- | --- | --- | --- | --- |
| requests | 787 | 953 | 1418 | 630/1/4 | 630/1/4 | 0 |
| click | 2057 | 2739 | 4413 | 2597/0/110 | 2597/0/110 | 0 |
| attrs | 1824 | 1239 | 2633 | 1425/0/7 | 1425/0/7 | 0 |
| httpx | 1229 | 2228 | 3112 | 1415/2/1 | 1415/2/1 | 0 |

Hand-check of 49 symbols (their callers), with 95% Wilson intervals. 1 of the 50 sampled are left out because their callers cannot be listed by reading the source. Intervals treat edges as independent, so they are narrower than they should be when a few symbols have many callers.

| key | edges emitted | precision | recall (all true callers) | recall (direct calls only) |
| --- | --- | --- | --- | --- |
| static | 216 | 1.00 [0.98, 1.00] (216/216) | 0.42 [0.38, 0.46] (216/514) | 0.44 [0.40, 0.48] (216/492) |
| runtime | 479 | 0.71 [0.67, 0.75] (340/479) | 0.66 [0.62, 0.70] (340/514) | 0.65 [0.61, 0.70] (322/492) |

User re-check: 0 of 10 done; agreed on n/a.
<!-- generated: end -->

# Track A: how the tools are asked and scored (Python)

Per-tool choices: `docs/adapters/`.

## Rules applied to every tool

- The documented structured query interface: an MCP tool, otherwise the CLI.
- Where a query has a documented limit or token budget, it is raised so the answer is complete. Tests are included where a flag hides them.
- tests(X) uses the tool's own tests query. Without one, its transitive-caller query at large depth, filtered to test functions (a function starting `test` in a test file). The keys are filtered the same way.
- A class is asked for callers and impact only: the keys record no callees or covering tests for a class.
- Headline edges are plain calls and constructor calls. Answers the key lists as decorator, module-level or via-external edges are neither right nor wrong; those kinds have their own recall table.
- In callers, impact and tests answers, a module-level variable (`EqC = simple_class(...)`) stands for that file's module code, which impact2 and tests leave out and callers treats by the key's module-level edges. In callees it is not a function and counts as wrong. Added after the first full results, on seeing CodeGraph list such variables; applied to every tool.
- Asked about `C.__init__` (callers, impact, tests), an answer the key gives for the class `C` is neither right nor wrong. The keys record `C()` as a call of `C`, not of `C.__init__`. Added after the first full results; it applies to every tool.
- Reading a property (`response.text`) is its own edge kind, listed with decorator and module-level edges and left out of the headline; a caller or impact answer reached only that way is neither right nor wrong. The tests keys are unchanged. Which targets are properties is listed by `track_a/make_properties.py`. Added after seeing results (PipesHub's key does not count these reads); it applies to every tool.
- impact2 leaves out module-level code. A symbol is never part of its own answer.
- A callee given as `C.__init__` counts as `C` when the key lists the class.
- Library calls in an answer are left out, as in the keys. Anything else that maps to no symbol is wrong, and is listed in `answers.jsonl` under `unmapped`.
- A cell (tool x repository) is flagged, not scored, if fewer than half of its questions with a non-empty key come back ok, or more than half of the ok ones are empty.

## Running it

Checks first (grading gate and adapter tests):

```powershell
make test
```

The query set is already drawn (`track_a/queries/python.jsonl`, hash in `python.meta.json`). The heavy steps are started by the user:

```powershell
track_a\run.ps1 -Repo requests -Tool all
```

Then, after checking the pilot, `-Repo all`, and `-Repo requests -Rerun` for determinism. A stopped run continues where it left off; `-Force` starts over; `-Reparse` re-reads stored raw output without running any tool.

Score the stored answers:

```powershell
make track-a LANG=python
```

Working files are under `D:\cgb-data\track_a\`; answers and raw output are copied to `results/track_a/python/` while raw output stays under 50 MB in total.

## Not built

Timing: left out by decision on 2026-12-31. Index times in the `meta.json` files come from a machine in use, so they are not a comparison.

## TypeScript (Phase 3a)

Same rules, with the differences written in [truth-typescript.md](truth-typescript.md#queries-and-scoring): tests answered by test file, implementations of an expected method neutral, answers in JavaScript files and callees finer than the key's symbols set aside, and anonymous callbacks read as the code around them. Tools read each repository without `node_modules`. prism does not support TypeScript. Serena is scored against the runtime key only ([its settings](adapters/serena.md), [what is behind its scores](results/track-a-serena.md)).

Since Phase 3b Part 3 there are two keys: static (the language server) and runtime (the projects' own tests, recorded). Under the runtime key, naming the declared method instead of the implementation that ran is neutral, and a symbol with no body is not judged, as in Java. The questions were drawn before that key existed and did not change.

```powershell
track_a\run.ps1 -Lang typescript -Repo zustand -Tool all      # the pilot
track_a\run.ps1 -Lang typescript -Repo h3,hono -Tool all
track_a\run.ps1 -Lang typescript -Repo zustand -Tool all -Rerun
make track-a LANG=typescript
```

## Java (Phase 3b)

Same rules, with the differences written in [truth-java.md](truth-java.md#queries-and-scoring):
- two keys: static (Eclipse JDT LS) and runtime (the projects' own tests under a tracer);
- under the runtime key, naming the parent's method instead of the override that ran is neutral, and a method with no body is not judged;
- tests answered by test method;
- ids carry the parameter types, so overloads are separate, and an answer that names only the method counts as any overload of that name, once;
- implementations of an expected method are neutral, and method references are scored apart;
- lambdas, anonymous and local classes are read as the method around them;
- answers naming a method Java writes itself (a record accessor, an enum's `values()`) are set aside.

Tools read each repository, or gson's `gson/` module, without `target/`. Serena is scored against the runtime key only. Its settings are in [adapters/serena.md](adapters/serena.md); a race that affects its Java answers is measured in [track-a-serena.md](results/track-a-serena.md) (`python track_a/serena_notes.py`).

```powershell
track_a\run.ps1 -Lang java -Repo commons-cli -Tool all     # the pilot
track_a\run.ps1 -Lang java -Repo spring-petclinic,gson -Tool all
track_a\run.ps1 -Lang java -Repo spring-petclinic -Tool all -Rerun     # the smallest repo
python track_a/calibrate_petclinic.py                                  # after petclinic has answers
make track-a LANG=java
```

**Determinism:** petclinic was asked twice, and all 8 tools gave the same answers. In the second run the laptop went to sleep during four of prism's questions, so they passed the 60 s limit (Windows' log shows the times). Those four were asked again. No scored answer was affected.

A tool that does not support a language has no cell: it is listed as "not supported" on the page, never as 0.

## Invariance

Does a tool's callers answer follow the code or the name? Three mutant copies of each repo (rename to a new name, rename to the name of an unrelated function, move to a new module), up to 20 symbols each.

```powershell
track_a\mutate.ps1 -Repo all                        # make the copies, run their tests
track_a\run.ps1 -Repo all -Tool all -Mutants        # ask every tool about the changed symbols
python track_a/invariance.py                         # docs/results/track-a-python-invariance.md
```

- A symbol is changed only if it has a caller in the static key and can be rewritten safely: its name is defined once, it is not a `__x__` method or decorated (beyond `overload`, `staticmethod`, `classmethod`, caches), a method's class has no base outside the repo, and no other code or string still uses the old name. A moved function may use only builtins and imported names.
- A symbol whose change breaks the tests is taken out. A mutation left with fewer than 5 symbols, or whose tests still differ, is dropped. Some repos get fewer than 20.
- The key is the untouched repo's key with the names mapped. It is not extracted again from the mutant.
- What the run showed (read by Claude from the answers, not checked by a second person): after a move, the callers that Graphify, codebase-memory-mcp and code-review-graph lose are in test files and other modules, which still import from the old place. After a rename to another function's name, codebase-memory-mcp gains callers of that other function.
- Serena's losses after a move are all in attrs. Moving the import to the top of the file did not change what pyright returned in a direct test; pyright found the references once the calling file was open. Why it does not otherwise is not established.
- The query file for these copies is the record in `results/track_a/python/mutants/`. A tool stopped on a repo is not asked about its mutants.

## Calibration against PipesHub

`python track_a/calibrate.py` writes `docs/results/calibration-pipeshub.md`. It needs their `data-v1` archives unpacked in `D:\cgb-data\calibration\pipeshub\`. Their data is not copied into this project.

A tool process that Windows itself stops (shutdown, Ctrl+C) ends the run; nothing is stored for that question, so running the same command again asks it.

A cell (tool x repository) whose first 50 questions all pass the 60 s limit is not asked further. It is recorded as stopped, flagged and left out of the pooled figures. The rule is the same for every tool; it was added during the full run, after `prism` on `httpx` hit it.

## Failure taxonomy

`make track-a` also runs `track_a/classify.py`, which writes `docs/results/track-a-python-taxonomy.md`. Where it differs from the plan: it covers callers and callees only (impact and tests misses follow from missed call edges), and the plan's `other` is split into property reads, `__x__` methods and the rest, a split added after seeing how large `other` was.

TypeScript and Java use `track_a/classify_lines.py`, which reads the source line of each call instead of a syntax tree, and the static key only. The categories are nearly the same, but the methods differ, so compare across languages with care. One known limit: TypeScript functions that share a name in one test file share an id, so a few wrong answers by such a caller may get the wrong category. Scores are not affected.

In Python, the hand check found one bug: an answer naming `C.__init__` was not recognised as the call `C()`. It was fixed afterwards, so the agreement figure is for the rules as they were when checked. The other two disagreements were mistakes in the hand labels.

### TypeScript and Java (Phase 3b Part 6)

The same question, with copies made by the projects' own language servers (`track_a/mutate_lines.py`).

```powershell
track_a\mutate.ps1 -Lang typescript -Repo zustand            # make the copies, compile them, run their tests
track_a\run.ps1 -Lang typescript -Repo zustand -Tool all -Mutants
python track_a/mutate_lines.py check zustand move            # extract the key again from one copy and compare
python track_a/invariance.py typescript
```

- **What can be renamed:** the name is defined once in the project, is not in a string, template or config file (for a Java getter, neither is its property), and no framework annotation or library parent calls it. After the rename no code file may still use the old name.
- **Rename to a taken name:** the other name belongs to a function in a file the rename does not touch. In Java its class must not be related to the renamed method's class, or the rename would create an override.
- **Move, TypeScript:** a top-level function that uses no private name of its file goes to `_moved_<name>.ts`, and the old file re-exports it.
- **Move, Java:** a class goes to a package `moved` beside its own. Classes are moved one after another, and a move that does not compile or changes a test is undone.
- **A copy counts only if** it has the same test counts as the untouched copy and, in TypeScript, the same number of type errors. TypeScript symbols in files that the project's compiler settings do not read are left out.
- **Style rules do not count as breaking a copy** (`NO_STYLE_CHECKS`): petclinic's formatting and checkstyle checks, gson's rule that a warning is an error, TypeScript's unused-import check, and `isolatedDeclarations`, which wants a written return type on every exported function. They are off for the untouched copy too.
- **petclinic's MySQL and Postgres tests are left out.** They start databases when Docker is running, and skip themselves when it is not.
- **Unlike Python,** a symbol can be in more than one of the three copies. There are too few usable symbols otherwise.
- A tool with no result on the untouched project is not asked.
- **What the run showed** (Claude read the changed answers; no second person checked them):
  - Rename to a new name: only one answer changed, one of Serena's on commons-cli, where its answers are already wrong because it asks too early.
  - Rename to a taken name, TypeScript: codebase-memory-mcp, and once each Graphify, code-review-graph and repowise, add callers of the other function. Codegraph loses one true caller.
  - Rename to a taken name, Java: codebase-memory-mcp loses true callers of four methods, GitNexus and prism of one each, all in commons-cli.
  - Move, TypeScript: GitNexus and code-review-graph lose callers in files that import the function through its old file. The two callers repowise drops were wrong ones.
  - Move, Java: only codebase-memory-mcp changed. For one gson method (`LinkedTreeMap.entrySet`) it found two true callers that it had not found before the move.

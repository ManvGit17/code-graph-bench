# Java ground truth: rules, method and limits

Written on 2026-12-24, before any corpus repo was extracted. Phase 3b Part 1 builds the **static truth**: calls that Eclipse JDT LS 1.64.0 can prove from the source, with every Maven dependency resolved. Runtime truth is Part 2. Like the TypeScript key, it is not "all calls": a call made by reflection, or only through a framework (Spring calling a controller), is missing by design.

## What counts as an edge

- **Node ids:** `<path from the key's root>::<Outer.Inner.method(ParameterTypes)>`, for example `src/main/java/com/google/gson/Gson.java::Gson.toJson(Object)`.
  - The package is not repeated: the path already says it.
  - Parameter types are written as in the source, reduced: no type arguments, last name only, arrays kept, and varargs written as an array. `toJson(Object, Appendable)`, `over(String[])`. So overloads stay separate symbols.
  - A constructor is `Class.<init>(...)`. A record's compact constructor takes the record's components.
  - Static field initialisers and `static {}` blocks are `Class.<clinit>`. Instance field initialisers and `{}` blocks are `Class.<initializer>`. Both are module-level code, scored apart.
  - **Change from the plan:** the plan wrote the package into the id (`com.google.gson.Gson.toJson(Object)`). It was left out because the path already holds it, and Python's and TypeScript's ids work the same way.
- **Symbols** are listed with the JDK's own parser (`truth/java/ListSymbols.java`: parse only, no classpath, nothing to install). They are:
  - named classes, interfaces, enums, records and annotation types (an interface or an annotation type has kind `interface`, and is not drawn as a class query);
  - the methods and constructors declared directly in them, including abstract and interface methods, so that a call through a type has a declared target.
- **Everything inside a method body folds into that method:** lambdas, anonymous classes and local classes. An enum constant with a body folds into the enum's `<clinit>`.
- **Methods Java writes itself** (a record's accessors, an enum's `values()` and `valueOf()`, a default constructor) are not symbols: there is no source to point at. A call to one has no edge, except `new C()`, which points at the class anyway. Scoring sets aside an answer that names an accessor or `values()`, and reads `C.C` as the class C when no constructor is written.

| kind | meaning |
|---|---|
| `call` | a method call, or `super(...)`/`this(...)` to a constructor written in the source |
| `ctor` | `new C(...)`, including an anonymous subclass `new C() {...}`; the edge points at the class, not at `C.<init>` |
| `reference` | a method reference, `Lib::over` or `Lib::new` (the latter points at the class); scored apart |
| `module` | the caller is an initialiser (`<clinit>` or `<initializer>`) |

**A method reference is its own kind, scored apart.** TypeScript does not count a function passed around (`items.map(format)`) as an edge at all. Java writes a method reference as syntax of its own (`Lib::over`), and tools often report it as a call, so it is kept but neither right nor wrong. The key also records a call written at the same place: `["call", "reference"]` is a headline edge.

- **Dispatch:** an edge points at the declared method (the interface's or the superclass's), as JDT LS's "go to definition" answers. Which override runs is a runtime fact (Part 2).
- **Out of scope:** targets outside the key's root (the JDK, Maven dependencies) and generated sources. Folders named `.git`, `target`, `build`, `out`, `node_modules`, `.mvn` and `.idea` are not read.

## The "tests" question is answered by test method

Decision 4 of the Phase 3b plan, approved with the plan on 2026-12-24.
- A test method has a JUnit test annotation (`@Test`, `@ParameterizedTest`, `@RepeatedTest`, `@TestFactory`, `@TestTemplate`, matched by simple name, so JUnit 4's `@Test` counts too). A `public void testX()` in a class that extends JUnit 3's `TestCase` also counts.
- tests(X) is the set of test methods that reach X through calls, at any depth.
- A **test file** is anything under `src/test/`. It decides which symbols are left out of the query pool.

## Queries and scoring

Where not said, the rules are Python's (`track-a.md`) and TypeScript's.
- **Queries** (`track_a/make_queries.py java`, seed 20261224): per repo, 90 methods (constructors included) and 10 classes outside `src/test/`, a tenth of each with no caller, plus the hand-checked symbols. A repo short of one kind is filled from the other. Java has no free functions, so there is no "function" quota. Interfaces and annotation types are never drawn, not even from the hand-check: they have no callees or tests, and the key gives them no callers, so a query would only measure how a tool treats annotations. 312 symbols, 1,158 questions (`track_a/queries/java.meta.json`).
- A tool is asked by name without the signature (`Gson.toJson`). A constructor is asked as `Gson.Gson`.
- **Overloads:** a tool's answer is matched to one overload by a signature it prints, else by a line it gives. An answer it gives by name only, which fits several overloads, is written `Gson.toJson(*)`. That answer counts as right if the key expects any overload of that name, and it counts once.
  - Some tools print the number of parameters (`over#2`, `over#1(int)`): the types pick the overload, else the count does.
  - repowise answers an overloaded name for the overload it ranks best and lists the ids of others, so its adapter asks again by exact id. codebase-memory-mcp keeps one method per name (the other overloads are "not found"), and code-review-graph merges them; both are how those tools work.
- **A class or a file as a caller.** Tools have no name for a field initialiser or `static {}` block: they give the class, or the file. When the key has a call from an initialiser there, such an answer means that initialiser and is scored apart, like Python's module-level code. When it has none, the answer is wrong.
- **A method of an anonymous or local class** (`Excluder$1.read`, `GsonTest$1Helper.run`) is read as a caller as the code around it, which is where the key puts its calls. `truth/java/ListFolded.java` lists them by Java's own numbering; all 139 such names GitNexus printed for gson and commons-cli are in the list. As a callee it is finer than the key's symbols, and set aside.
- **Known limit:** GitNexus names a nested class without its outer class. Where one file has several of the same name (`Factory` in two gson test files), its answer fits more than one symbol and counts as wrong: 46 entries.
- **codebase-memory-mcp and memory.** It sets its indexer's memory limit from the memory free at the time. With little free on 2026-12-26 it chose its minimum (512 MB), and its indexer crashed on gson on all its own retries. That is the machine's state as much as the tool, so the cell was to be run once more with memory free, and whatever it did then reported. On 2026-12-30, with 5 GB free, it indexed gson and answered all 398 questions. That run is the one scored.
- **Implementations are neutral**, as in TypeScript. The pairs come from JDT LS's "go to implementation" (`overrides.jsonl`), not from the key.
- **`C.<init>(...)`** is treated as Python's `C.__init__`.
- **Two rules for the runtime key only,** fixed on 2026-12-28 before any Java runtime score was seen:
  - The key names the override that ran. Naming the parent's method is the same written call, so it is neither right nor wrong. The same holds for the callers and tests of an override when the parent's method was asked about.
  - A method with no body (an interface's or an abstract one) never runs: a lambda, a proxy or a mock does. The key does not judge it, as a callee or as the symbol asked about. That removes 14 of the 312 symbols.
- **Scored apart:** `reference` edges, with decorators (none in Java), module code and via-external edges.
- **Tools read the key's root** without `target/`: the whole clone, or gson's `gson/` module (decision 2).
- prism supports Java. Serena is never scored against the static key: it is LSP-backed. It is scored against the runtime key.

## How static truth is extracted

1. **Dependencies** (`truth\setup_envs.ps1 -Lang java`). Maven 3.9.16 runs `dependency:go-offline` with `D:\cgb-data\m2\settings.xml`, so everything goes to `D:\cgb-data\m2\repository` and nothing to `~/.m2`. It then runs `test-compile`, only for what that downloads: `go-offline` misses jars a plugin loads itself, such as gson's Error Prone compiler plugin, and without them JDT LS's offline import of gson failed.
2. **Symbols and call sites:** `ListSymbols.java` lists every symbol and every call site, with the name position that "go to definition" is asked about and the symbol each site belongs to.
3. **Each call site is resolved** with "go to definition" on JDT LS 1.64.0, running on JDK 25 in a fresh workspace each time.
   - The Maven project is imported **offline**, with the same settings file.
   - We wait for JDT LS's `ServiceReady` before asking anything.
   - The import's status, the errors it sent, and the errors in JDT LS's own log file (`.metadata/.log`, which it does not always send) go into `meta_static.json`.
   - **Compile errors** per file, from JDT LS's diagnostics, also go into `meta_static.json`. Inside code that does not compile, calls can lose their target, so this is the check that the import really worked. JDT LS reports a file's errors a while after it is opened, and clears them when it is closed, so the check runs at the end: every file is opened, and diagnostics are read until JDT LS has reported on all of them. (Two first versions wrongly reported 0 errors: one read them while resolving, closing each file at once; the next compared file URIs as text, and Python writes the `@` in every clone's folder name as `%40` while JDT LS does not. Matching is now by decoded path, and the test uses a folder with `@`.) The fixture must have none, and a test checks that a broken file is counted.
   - **What the check said (2026-12-26).** petclinic: 0 errors, 50 of 50 files reported on. gson at Java 17: 87 errors in 17 files, 214 of 214 reported on; the Error Prone annotation, module-info and no-package cases described in the next paragraph. **commons-cli: no usable result.** JDT LS reported on only 45 of 87 files in 5 minutes and claimed 1,469 errors, such as "Option cannot be resolved". That is false: `javac` compiles all 87 files with no error (a one-off check with JDK 25 and the pinned commons-io 2.22.0), and in the same session JDT LS had already resolved 9,916 of the 9,921 call sites. Why it does this is not known. All nine key files were byte-identical to the run before.
   - **An independent key agrees.** PipesHub's petclinic key comes from another indexer (scip-java). The comparison is in `docs/results/calibration-pipeshub-java.md`.
   - **One Java level per repo.** JDT LS's Maven import gives a project one Java level, the main code's. gson builds its main code at Java 8 and its tests at 11, or 17 on JDK 17+. Imported at 8, 49 gson test files did not compile (`var`, `<>` on an anonymous class, records), and every call inside the broken parts lost its target. The hand-check found it: a call to `JsonWriter.value(long)` inside `new TypeAdapter<>() {...}` was missing. So `corpus/java.toml` gives gson `jdt_java_release = "17"`, and the static step imports it with a settings file whose active profile sets `maven.compiler.release` to 17. Java 17 accepts all of gson's Java 8 main code. What still fails at 17: `module-info.java` is now read, and gson's optional Error Prone annotations (`@CanIgnoreReturnValue` and others) do not resolve as a module: 85 errors in 16 files, `module-info.java` included. One test file has no package, which a modular project does not allow (2 errors). Counted in a probe on 2026-12-24; confirmed by the 2026-12-26 run: 87 errors in 17 files. Annotations make no calls, so no edge depends on them.
   - A target in a jar comes back as a `jdt://` location and is counted as outside the repo.
   - A target counts only if it is exactly at a listed symbol's name. A record component or a field on the same line is not that symbol.
4. **Method references are asked one character into the name.** At the first character (`Lib::|over`), JDT LS answers with the functional interface's method (`Consumer.accept`, in the JDK). One character in, it answers with `Lib.over(int)`. Found while building the fixture checks.
5. **Implementations** (`overrides.jsonl`) come from two questions asked of every instance method: "go to implementation" (who overrides this?) and JDT LS's `java/findLinks` with `superImplementation` (what does this override?). The first alone misses overrides whose parameter is a type variable in the parent. On gson, "go to implementation" on `TypeAdapter<T>.write(JsonWriter, T)` returned 4 of the 9 overrides in `JsonAdapterAnnotationOnFieldsTest.java`, while for `read(JsonReader)` it returned all 9. The second question found the missing one. Scoring uses this list (an override of an expected callee is neutral), so a missing pair would have counted a correct dispatch answer as wrong. `meta_static.json` counts the pairs only the second question found.
6. **Reverse check:** as for TypeScript, JDT LS's `incomingCalls` runs on a random 10% of methods, and disagreements are listed in `meta_static.json`. If JDT LS returns an error on one query, the method is listed under `server_failed_on` and the check goes on (gson: a `NullPointerException` inside JDT LS on `GsonBuilder.create()`). If the server itself dies, the step fails.

### What the reverse check showed (2026-12-25, after both fixes)

| Repo | Methods checked | Only in incoming | Only in our key |
|---|---|---|---|
| spring-petclinic | 20 | 1 | 0 |
| commons-cli | 106 | 11 | 89 |
| gson | 294 | 333 | 0 |

**"Only in incoming" is a difference in the question, not missing edges.** JDT LS's `incomingCalls` on an override also returns the calls made to the method it overrides, since the call could reach it at run time. Our key records the method the code names. Of the 345 cases:
- 274 are a call, in our key, to a parent method inside the repo that the target overrides;
- 71 are overrides of a JDK method, which our key counts as outside the repo (`Appendable.append`, `Map.Entry.getValue`, `Object.toString`, `equals`, `hashCode`, `size`, `remove`, `close`).

Tools are treated the same way: an override of an expected callee is neutral, never right or wrong. In the first run, 54 more cases were overrides of gson's `TypeAdapter.write` missing from the override list; the second question (point 5) found them, adding 28 pairs on gson.

**"Only in our key" is JDT LS's call hierarchy missing calls.** All 89 commons-cli cases are calls to `Option.Builder.get()`, and our key's edges are correct: `Option.builder("a").get()` at `PatternOptionBuilder.java:250`, and `build()` returning `get()`. `Option.Builder` implements `Supplier<Option>`, and `incomingCalls` on `get()` does not return its direct callers. The first run's 2 gson cases were in `Java17RecordTest.java`, which did not compile at Java 8 (see the Java level fix).

**Determinism:** the two extractions after the fixes (2026-12-25) gave byte-identical `static.jsonl`, `symbols.jsonl` and `overrides.jsonl` for all three repos.

**Call sites with no definition** fell from 591 to 38 on gson with the Java level fix (commons-cli 5, spring-petclinic 0). Where they are is listed by folder in `meta_static.json`.

**As in TypeScript, every site is resolved with "go to definition"** rather than through the call hierarchy. The call hierarchy is used only for the reverse check.

## Known misses

**Hand-check (2026-12-24):** 25 symbols, drawn with seed 20261224 (`truth/java/handcheck_symbols.csv`). Their callers were listed from the source without looking at the key (`truth/java/handcheck.csv`, 88 callers of 13 symbols; the other 12 have none). The key had 87 of the 88, and nothing wrong. The one it missed led to the Java level fix above: `out.value(value ? 1 : 0)` in `OverrideCoreTypeAdaptersTest`, inside an anonymous class written with `<>`. After the fix the key has all 88 (table under Results, regenerated after every key run). Because the fix was found with this sample, its 88/88 is not an independent test of the fix; the drop in unresolved call sites (591 to 38) is the wider evidence.

The user re-checked 5 of the 25 on 2026-12-31. As for Python, this was not blind: the user was given the listed callers with their file and line, and a search command, and said whether the lists were right. It is weaker evidence than a second independent list.

Points the hand-check had to settle, decided by the rules above:
- `JsonWriter.value(long)` is the target for an `int` argument too (`writer.value(1)`): Java widens `int` to `long` before it considers `float`, `double` or boxing. On a `JsonTreeWriter` variable, the call names `JsonTreeWriter.value(long)`, a different symbol. `writer.name("A").value(1)` names `JsonWriter.value(long)`, because `name()` returns `JsonWriter`.
- A caller inside an anonymous class assigned to a static field is the class's `<clinit>` (gson's `TypeAdapters`).
- An enum's constants (`NonOptionAction.STOP`) are not `new` written in the source, so the enum has no callers. Annotation types have none either.
- `Vet.getSpecialties()` passes `NamedEntity::getName` to a comparator: a `reference` edge, which the key records and scoring sets apart.

Expected from the design:
- Calls made only by a framework (Spring MVC handlers, JUnit lifecycle methods) or by reflection.
- A call through a lambda parameter (`supplier.get()`) has no edge to the lambda's body, which folds into its own method anyway.

## Fixture checks

`truth/java/test_java_fixture.py`. They need the fixture's Maven dependencies: `truth\setup_envs.ps1 -Lang java -Repo fixture`. The checks:
- the Maven import is OK, and no call site goes unanswered;
- static truth equals `fixture/expected.json` under its conventions (signatures dropped, constructors left out);
- `new HalfOff()` points at the class;
- the two test methods are marked as tests;
- the one override pair (`Discount.apply` → `HalfOff.apply`) is found;
- a removed and an added edge each fail the check;
- two runs give identical bytes;
- one extra test holds a case for each rule above. It covers: field initialisers and a static block, `this(...)` and `super(...)`, overloads, a varargs overload, an inner class created with `outer.new Inner()`, an interface default method, an enum constant body, a compact record constructor, a lambda, an anonymous class, a local class, `Lib::over` and `Lib::new`, and an explicit type argument (`Lib.<Integer>pick(...)`).

## How runtime truth is recorded (Part 2)

Which repos have been traced, and how the two keys compare: `docs/results/java-keys.md`, written by `python truth/java/compare_keys.py`.

`truth/java/java_runtime.py` runs `mvn test` twice, untraced then traced, and lists every test whose outcome differs. In the traced run the JVM loads a small agent (`truth/java/agent/`), given through `JAVA_TOOL_OPTIONS` so that no project file is edited.

1. **`Agent.java`** changes each class of the repo as it is loaded: every method first calls `Hook.enter(<number>)`. "Of the repo" means a class file that the build wrote under `target/`, so proxies and mocks made while the tests run count as library code.
2. **`Hook.java`** walks down the stack to the nearest repo method. That is the caller. If library or reflection frames sit in between, the pair is tagged external. If there is no repo method below, a library (usually JUnit) started this one, and it is remembered as the root of whatever it calls.
3. **`java_runtime.py`** turns Java's compiled names and line numbers into the static key's ids. A method is matched by file, class, name and first line. A caller inside a lambda, an anonymous class or a local class becomes the method whose source holds that line.

What counts, so that both keys mean the same:

- **Dispatch:** the edge points at the method that really ran, not the declared one.
- **`new C(...)`** points at the class. `super(...)` and `this(...)` point at the constructor, and only when they are written in the source. `new Shape() { ... }` on an interface points at the interface, as in the static key; the anonymous class's own constructor is the sign of it.
- **Left out, and counted in the metadata:** record accessors and enum `values()`, enum constants, default constructors, and starting a lambda or an anonymous class's method.
- **`via_external`** as in Python: every time it happened, library code sat in between. A method reference such as `forEach(Lib::over)` shows up this way, where the static key says `reference`.
- **Tests covering X:** the test method at the bottom of the stack. Set-up methods and other threads belong to no test. Python's key does credit set-up code to the test, so the two languages differ here.
- **petclinic's MySQL and Postgres tests** need Docker. They skip themselves in both runs and are listed.
- **Known limits of the static key, seen from here:** it misses 5 calls in gson's tests, all `new Thing<>(...)` written as an argument (listed on the page). No query asks about those classes.
- **Known limit, Mockito spies:** a spy catches the call and runs the real method by reflection from inside that same method. The tracer then sees the method calling itself, and the call from the test is missed. It is 2 calls in commons-cli's tests.
- The run stops if the agent fails on any class. A method with no match is listed under `not_matched`.

## Results

Everything between the markers is written by `python truth/python/handcheck_report.py java`.

<!-- generated: begin -->
| repo | commit | symbols | static edges | source hash |
| --- | --- | --- | --- | --- |
| spring-petclinic | 500158f73241 | 245 | 299 | f2ee1792869d |
| commons-cli | dd32fcc838cc | 1165 | 3358 | aabbe04b4b47 |
| gson | e44a74aa3147 | 3548 | 7787 | c0f02b3ab7fd |

Hand-check of 25 symbols (their callers), with 95% Wilson intervals. 0 of the 25 sampled are left out because their callers cannot be listed by reading the source. Intervals treat edges as independent, so they are narrower than they should be when a few symbols have many callers.

| key | edges emitted | precision | recall (all true callers) | recall (direct calls only) | recall, mean per symbol |
| --- | --- | --- | --- | --- | --- |
| static | 88 | 1.00 [0.96, 1.00] (88/88) | 1.00 [0.96, 1.00] (88/88) | 1.00 [0.96, 1.00] (88/88) | 1.00 (13 symbols) |

User re-check: 5 of 5 done; agreed on 1.00 [0.57, 1.00] (5/5).
<!-- generated: end -->

## Running it

Each command is a heavy step, started by the user when the machine is free. Each takes `-Repo` and `-MaxJobs` (default 1).

```powershell
corpus\fetch.ps1 -Lang java
truth\setup_envs.ps1 -Lang java
truth\static.ps1 -Lang java
```

JDT LS takes up to 2 GB of memory (`-Xmx2G`), so run one repository at a time.

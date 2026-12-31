# Code Graph Bench

A neutral benchmark of code-graph MCP servers: how accurate are their answers to "who calls this", "what does this call", "what breaks if I change this" and "which tests cover this", on real open-source repositories?

**Conflict of interest.** The author of this benchmark also wrote [prism](https://github.com/ManvGit17/prism), one of the tools measured. It is an ordinary entry: the same adapter interface, default settings, symbol selection and scoring as every other tool, and it is shown as a labelled extra row, outside the seven tools chosen by the selection rules. Every results page repeats this note.

## What is measured

Track A asks each tool four questions about a sample of functions, methods and classes, and compares the answers with an answer key.

| question | answer key says |
| --- | --- |
| callers of X | who calls X |
| callees of X | what X calls |
| impact of X to depth 2 | callers, and callers of callers |
| tests covering X | tests that reach X through calls (functions in Python, test files in TypeScript, test methods in Java) |

- **Python** has two keys: static truth (pyright) and runtime truth (what really ran under a tracer).
- **TypeScript** has two keys: static truth (the TypeScript language server) and runtime truth (the call stack, read each time a function starts while the tests run). The static key cannot see a call through a parameter or a hook returned by a factory, so precision against it is a lower bound. How the two compare is in [typescript-keys](docs/results/typescript-keys.md).
- **Java** has two keys as well: static truth (Eclipse JDT LS) and runtime truth (a small Java agent). How the two compare is in [java-keys](docs/results/java-keys.md). Overloads are separate symbols, so naming the wrong overload counts as wrong.
- Serena is built on language servers, so it is never scored against a language-server key. A language a tool does not support is shown as "not supported", never as 0.
- Every table shows answers emitted and recall beside precision.

The rules are in [docs/truth-python.md](docs/truth-python.md), [docs/truth-typescript.md](docs/truth-typescript.md), [docs/truth-java.md](docs/truth-java.md) and [docs/track-a.md](docs/track-a.md). The tool survey is [docs/tools.md](docs/tools.md); related work is [docs/related-work.md](docs/related-work.md).

## What was run

<!-- generated:start -->
| language | repository | commit | symbols | static edges | runtime edges | questions asked |
| --- | --- | --- | --- | --- | --- | --- |
| Python | requests | `611c6162cbc4` | 787 | 961 | 1423 | 594 |
| Python | click | `656c391b60c9` | 2057 | 2748 | 4421 | 602 |
| Python | attrs | `89350d09c375` | 1824 | 1788 | 2654 | 590 |
| Python | httpx | `e347fb5e93b9` | 1229 | 2228 | 3125 | 582 |
| TypeScript | zustand | `e76346b36c1e` | 183 | 201 | 239 | 296 |
| TypeScript | h3 | `238aa8ae9ec5` | 709 | 1425 | 1367 | 390 |
| TypeScript | hono | `97c6fe1f1229` | 1246 | 2339 | 2338 | 406 |
| Java | spring-petclinic | `500158f73241` | 245 | 299 | 820 | 362 |
| Java | commons-cli | `dd32fcc838cc` | 1165 | 3358 | 3411 | 398 |
| Java | gson | `e44a74aa3147` | 3548 | 7787 | 8460 | 398 |

Results pages (generated): [calibration-pipeshub-java](docs/results/calibration-pipeshub-java.md), [calibration-pipeshub](docs/results/calibration-pipeshub.md), [calibration-repowise-bench](docs/results/calibration-repowise-bench.md), [java-keys](docs/results/java-keys.md), [track-a-java-invariance](docs/results/track-a-java-invariance.md), [track-a-java-taxonomy](docs/results/track-a-java-taxonomy.md), [track-a-java](docs/results/track-a-java.md), [track-a-python-invariance](docs/results/track-a-python-invariance.md), [track-a-python-taxonomy](docs/results/track-a-python-taxonomy.md), [track-a-python](docs/results/track-a-python.md), [track-a-serena](docs/results/track-a-serena.md), [track-a-typescript-invariance](docs/results/track-a-typescript-invariance.md), [track-a-typescript-taxonomy](docs/results/track-a-typescript-taxonomy.md), [track-a-typescript](docs/results/track-a-typescript.md), [track-a](docs/results/track-a.md), [track-b-hard-gate](docs/results/track-b-hard-gate.md), [track-b-pilot-h3](docs/results/track-b-pilot-h3.md), [track-b-pilot-requests](docs/results/track-b-pilot-requests.md), [typescript-keys](docs/results/typescript-keys.md)
<!-- generated:end -->

## Reading the results

Every figure on the results pages is produced by a script from stored answers (`make track-a LANG=python`, `make track-a LANG=typescript`, `make track-a LANG=java`). Nothing in this file is typed by hand except where a generated block says otherwise. Each results page lists the tool versions, corpus commits and the hashes of the question file, the answer keys and the adapters it was made from.

Intervals are bootstrap intervals over symbols. They say how much the sample could move the figure, not how right the key is; the hand-check sections of the truth pages say that.

## How to run it

Heavy steps are separate scripts started by hand, one at a time, because the work needs a quiet machine and about 16 GB of RAM. All of them are resumable and log to `D:\cgb-data\logs`.

```powershell
corpus\fetch.ps1 -Lang typescript          # clone the pinned repositories
truth\setup_envs.ps1 -Lang typescript      # install dependencies from lockfiles, scripts off
truth\static.ps1 -Lang typescript          # static answer key
track_a\run.ps1 -Lang typescript -Repo zustand -Tool all
make track-a LANG=typescript               # write the results page
make test
```

Tools, caches and corpus clones live outside this folder, under `D:\cgb-data`. Tool versions are pinned in [tools.lock.toml](tools.lock.toml).

## What is not done yet

- **Track B**, which asks whether the tools help a coding agent. A small pilot is partly run and is not enough to compare tools; the full run needs an approved budget.
- **Timing and memory** of the tools are not compared. It needs a quiet machine and was left out by decision.
- **Second readers.** The hand-checked caller lists were written by the author's assistant; the author re-checked a fifth of each. An independent reader has not.
- Hono's calibration against another benchmark is a sanity check with different tool versions, not a reproduction.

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
| tests covering X | tests that reach X through calls (functions in Python, test files in TypeScript) |

- **Python** has two keys: static truth (pyright) and runtime truth (what really ran under a tracer).
- **TypeScript** has a static key only (the TypeScript language server). It is incomplete: it cannot see a call through a parameter or a hook returned by a factory, so precision figures there are a lower bound.
- Serena is built on language servers, so it is never scored against a language-server key. A language a tool does not support is shown as "not supported", never as 0.
- Every table shows answers emitted and recall beside precision.

The rules are in [docs/truth-python.md](docs/truth-python.md), [docs/truth-typescript.md](docs/truth-typescript.md) and [docs/track-a.md](docs/track-a.md). The tool survey is [docs/tools.md](docs/tools.md); related work is [docs/related-work.md](docs/related-work.md).

## What was run

<!-- generated:start -->
| language | repository | commit | symbols | static edges | questions asked |
| --- | --- | --- | --- | --- | --- |
| Python | requests | `611c6162cbc4` | 787 | 961 | 594 |
| Python | click | `656c391b60c9` | 2057 | 2748 | 602 |
| Python | attrs | `89350d09c375` | 1824 | 1788 | 590 |
| Python | httpx | `e347fb5e93b9` | 1229 | 2228 | 582 |
| TypeScript | zustand | `e76346b36c1e` | 183 | 201 | 296 |
| TypeScript | h3 | `238aa8ae9ec5` | 709 | 1425 | 390 |
| TypeScript | hono | `97c6fe1f1229` | 1246 | 2339 | 406 |

Results pages (generated): [calibration-pipeshub](docs/results/calibration-pipeshub.md), [calibration-repowise-bench](docs/results/calibration-repowise-bench.md), [track-a-python-invariance](docs/results/track-a-python-invariance.md), [track-a-python-taxonomy](docs/results/track-a-python-taxonomy.md), [track-a-python](docs/results/track-a-python.md), [track-a-typescript](docs/results/track-a-typescript.md), [track-a](docs/results/track-a.md)
<!-- generated:end -->

## Reading the results

Every figure on the results pages is produced by a script from stored answers (`make track-a LANG=python`, `make track-a LANG=typescript`). Nothing in this file is typed by hand except where a generated block says otherwise. Each results page lists the tool versions, corpus commits and the hashes of the question file, the answer keys and the adapters it was made from.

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

- **Java.** Static truth, adapters and scoring for Java are planned (Phase 3) and are not in this version. The table covers Python and TypeScript only.
- **Runtime truth for TypeScript** (and Java), the failure taxonomy and the invariance mutations for TypeScript, and Serena's TypeScript scores, which need it. Planned as Phase 3b.
- **Track B**, which asks whether the tools help a coding agent. Not started; it needs an approved budget.
- **Timing and memory** of the tools on a quiet machine.
- **Second readers.** The hand-checked caller lists were written by the author's assistant; the author re-checked a fifth of each. An independent reader has not.
- Hono's calibration against another benchmark is a sanity check with different tool versions, not a reproduction.

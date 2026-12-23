# Tool survey (Phase 0)

Checked **2026-12-18** on Windows 11 x64 (native, no Docker or WSL, no GPU). Pins: [`tools.lock.toml`](../tools.lock.toml). Raw output: [`results/phase0/`](../results/phase0). Fixture and expected answers: [`fixture/`](../fixture).

**Conflict of interest.** prism was written by the author of this benchmark. It was installed, run and judged by the same scripts and rules as every other tool.

## Selection

A tool qualifies if all five hold:

1. It runs headless on Windows.
2. It answers the fixture's callers query.
3. It covers at least two of Python, Java and TypeScript.
4. Its licence allows benchmarking it and publishing the results.
5. It had a release (for a repo without releases, a commit) in the last 6 months, i.e. since 2026-06-18.

The plan caps the benchmark at 7 tools and says to prefer the most used. Eleven tools qualified, so the seven with the most GitHub stars (2026-12-18) were chosen. Stars are a rough stand-in for use. prism is shown besides these seven as an extra row (see below).

| Tool | Stars | Result | Reason |
|---|---|---|---|
| Graphify | 162k | **chosen** | qualifies |
| CodeGraph | 80k | **chosen** | qualifies |
| codebase-memory-mcp | 50k | **chosen** | qualifies (needs the Windows setup below) |
| GitNexus | 49k | **chosen** | qualifies |
| code-review-graph | 33k | **chosen** | qualifies |
| Serena | 32k | **chosen** | qualifies. **Circular against language-server truth**: score it against runtime truth or in Track B only |
| repowise | 8.6k | **chosen** | qualifies |
| CodeGraphContext | 4.5k | dropped | qualifies, but below the cap of 7 |
| jCodeMunch | 2.9k | dropped | qualifies, but below the cap of 7 |
| optave codegraph | 108 | dropped | qualifies, but below the cap of 7 |
| prism | 0 | **extra row** (author's own) | qualifies, but ranks below the cap of 7. Reported as a labelled row beside the seven, not as one of them |
| PipesHub | 4.2k | dropped | rule 1 fails: no headless path on Windows (details below) |
| brandyn-s/code-graph, sunerpy/codegraph-rust, `@sdsrs/code-graph`, szabadkai/graphite, ildus/grph | low | not tried | the plan allows these only if cheap and useful; seven more popular tools already qualify |

**prism is a labelled extra row (decided by the author, 2026-12-18).** It takes no place from the seven, which were chosen by the rules alone. In every results table it is marked "author's own tool, below the selection cap (extra row)". It gets the same adapter interface, defaults and scoring as the others. This is still an exception to the cap made for the author's own tool, so it is stated wherever results appear.

## Fixture result

The full table is generated: [`results/phase0/summary.md`](../results/phase0/summary.md). It is a smoke test on about 10 functions per language, **not a score**, and compares caller names only.

What stands out, to be tested properly in Phase 2:

- A re-export under another name (`subtotal` imported as `order_subtotal`) is the construct most tools lose, in Python, TypeScript or both.
- Static imports and import aliases cause a few misses in Java and elsewhere.
- Some answers include import statements or whole files as "callers". The summary drops file and module entries for every tool.

## Capabilities

"Yes" for callers was exercised on the fixture. The other columns come from each tool's own tool list or CLI help and **have not been exercised yet**.

| Tool | Queried by | Callers | Callees | Impact to depth 2 | Tests covering X |
|---|---|---|---|---|---|
| Graphify | MCP `get_neighbors`, `affected`, `query_graph` | yes | yes | yes (`affected`, depth) | no dedicated query; test callers appear as neighbours |
| CodeGraph | MCP `codegraph_explore` (only tool listed by default); CLI `callers`, `callees`, `impact`, `affected` | yes | yes (CLI) | yes (CLI `impact`) | test **files** (CLI `affected`); `explore` lists tests |
| codebase-memory-mcp | MCP `trace_path` (same names on the CLI) | yes | yes | yes (`depth`) | inbound trace with `include_tests` marks tests |
| GitNexus | MCP `context`, `impact` | yes | yes | yes | `impact` with tests included |
| code-review-graph | MCP `query_graph_tool` (`callers_of`, `callees_of`, `tests_for`) | yes | yes | only from changed files (`get_impact_radius_tool`), not from a symbol | yes (`tests_for`) |
| Serena | MCP `serena_repl` → `s.lsp.find_referencing_symbols` | yes (references) | no direct query | no direct query | no direct query |
| repowise | MCP `get_context` with `include` | yes | yes | no direct symbol query found | CLI `impacted-tests` (from changes and coverage) |
| CodeGraphContext | MCP `analyze_code_relationships` | yes | yes | `find_all_callers` with depth | no dedicated query |
| jCodeMunch | MCP `order` → `get_call_hierarchy`, `get_blast_radius` | yes | yes | yes | not confirmed |
| optave codegraph | MCP `query`, `fn_impact`, `context` | yes | yes | yes | `context` with tests included |
| prism | CLI `prism graph callers/callees/neighbours/tests` (its MCP tools are review tools, with no caller query) | yes | yes | yes (`neighbours --hops`, both directions) | direct tests only (`tests`) |

## Per tool

"Headless" evidence is the index log and raw answers in `results/phase0/<tool>/`.

### Graphify
- Licence Apache-2.0. Version 0.9.131 (2026-12-18). Python, Java, TypeScript and more.
- Headless on Windows: yes. `graphify update <folder>` builds the graph with no LLM; `graphify-mcp <graph.json>` serves it.
- Quirks: the MCP server needs the `[mcp]` extra. Edges carry `EXTRACTED` / `INFERRED` tags. `get_neighbors` returns `calls`, `imports` and `contains` together, so an adapter must keep `calls` only. Released very often; the pin matters.

### CodeGraph
- Licence MIT. Version 1.6.7 (2026-11-30).
- Headless on Windows: yes. `codegraph init -y <folder>`, then CLI or `codegraph serve --mcp --no-telemetry`.
- Quirks: the default MCP surface is one tool, `codegraph_explore`, which returns prose and source; the per-query MCP tools need the non-default `CODEGRAPH_MCP_TOOLS`. The smoke test used the CLI (`callers --json`) for callers, which also lists importing files as callers (dropped). Phase 2 must decide which interface is "the default" and say so.

### codebase-memory-mcp
- Licence MIT. Version 0.13.0 (2026-12-09).
- Headless on Windows: **yes, after a fix**. As installed, every command stopped with `could not load saved runtime settings`: it rejects folders that other accounts can write to (upstream issues 2023 and 3106). The documented `CBM_CACHE_DIR` and `CBM_RUNTIME_DIR` alone were not enough here. It started once `D:\cgb-data` and those two folders were made owner-only (`icacls <dir> /inheritance:r /grant:r <user>:(OI)(CI)F`, plus SYSTEM and Administrators on `D:\cgb-data`).
- Quirks: `trace_path` defaults to depth 3 and hides tests; the smoke test set `include_tests`. The summary counts hop 1 only. Project names are derived from the folder path.

### GitNexus
- Licence PolyForm Noncommercial 1.0.0. Read in full: research and testing for public knowledge is a permitted purpose, and nothing restricts publishing results. Commercial use of the tool is not allowed.
- Version 1.6.12 (2026-09-12). Headless on Windows: yes. `gitnexus analyze --skip-git --index-only <folder>`, then `gitnexus mcp`.
- Quirks: `--skip-git` because the fixture copy is not a git repository; `--index-only` stops it writing agent files into the repo.

### code-review-graph
- Licence MIT. Version 2.4.0.1 (2026-12-15). Headless on Windows: yes. `code-review-graph build --repo <folder>`, then `code-review-graph serve`.
- Quirks: symbol ids are absolute path plus `::Name`; unresolved callees are stored beside resolved ones (normalize before scoring).

### Serena
- Licence: application GPL-3.0-or-later, SolidLSP MIT. Running it and publishing results is unrestricted.
- Version 2.1.0 (2026-10-19). Headless on Windows: yes, with the dashboard and log window switched off.
- Quirks: **it asks a language server, so it must never be scored against language-server truth.** It answers "references", not call edges: import lines are included, and a reference can be reported on a local variable (the summary maps that to the enclosing function). The default interface is one tool that runs Python. It downloads its own language servers on first use (versions in the lockfile).

### repowise
- Licence AGPL-3.0: running it and publishing results is unrestricted. Version 0.64.1 (2026-12-11).
- Headless on Windows: yes. `repowise init --yes --no-prose <folder>`, then `repowise mcp <folder>`.
- No model: its config records `embedder: mock` and pages are built from code. No API key was set.
- Quirks: `init --yes` writes agent config and hooks into the user's home folder and the repo, so it ran with a throwaway home. `get_context` mixes import entries into `callers` (only `edge_type: calls` kept).

### CodeGraphContext (not chosen)
- MIT, 0.6.15 (2026-12-08). Headless on Windows: yes, with its default `relate` backend. `cgc index`, `cgc mcp start`.

### jCodeMunch (not chosen)
- Dual-use licence 1.3, read in full: free for personal, academic, research and other non-commercial use; no clause against benchmarking or publishing. Commercial use needs a paid licence.
- 1.108.558 (2026-12-18). Headless on Windows: yes. `jcodemunch-mcp index <folder>`, then the MCP server.
- Quirks: a new install lists six front-door tools; the rest are reached through `order`. Some callers are `text_matched` (guesses from text), which adds class names to the answer.

### optave codegraph (not chosen)
- Apache-2.0, 3.17.0 (2026-08-17). Headless on Windows: yes. `codegraph build`, `codegraph mcp`. Its command is also called `codegraph`, so keep install folders apart.

### prism (extra row; author's own)
- Apache-2.0, v1.0.0 (2026-11-18). Python and Java. TypeScript is **not supported** (0 files indexed), which is not a score of 0.
- Headless on Windows: yes, with no models and `--no-embed`.
- Queried with `prism graph callers <name> --path <folder>`, which indexes in memory.
- **Neo4j note.** The plan assumed prism would run against Neo4j. Its CLI writes to Neo4j only when Postgres with pgvector is also running, even with `--no-embed`. Installing those wasn't in the plan. Instead `scripts/neo4j.ps1` checks the native Neo4j path through prism's own two library calls; it returned the same callers ([`neo4j.txt`](../results/phase0/prism/neo4j.txt)). Neo4j used about 1 GB and was stopped afterwards.

### PipesHub (not installed)
- Apache-2.0 except `ee/` folders (PipesHub Enterprise License); the code graph is outside `ee/`. Nothing in the licence restricts benchmarking. Version 1.3.0 (2026-11-22).
- Why not headless here: the code graph is part of a server platform. Using it through the product needs its services, an LLM, an embedding model and a GitHub connector (stated in codegraph-bench's `AGENTS.md`). Its dependency file resolves only for Linux and Apple-silicon macOS, not Windows. PipesHub's own benchmark calls the indexer in-process from a harness that uses Unix-only modules.
- Still useful as a calibration cell: compare with their published numbers on one repo, without running PipesHub.

## Toolchain

Maven 3.9.16, pyright 1.1.414, TypeScript 5.9.3 with typescript-language-server 6.1.0, Eclipse JDT LS 1.64.0, Neo4j 5.26.30 with a portable JDK 21. All under `D:\cgb-data\tools`. No Rust or MSVC was needed. pyright, typescript-language-server and JDT LS are installed but not yet used; Phase 1 builds the ground truth with them.

## Reproduce

```bash
bash scripts/install-toolchain.sh
bash scripts/install-tools.sh
uv run --no-project --python 3.13 python scripts/smoke.py codegraph codebase-memory-mcp gitnexus code-review-graph serena graphify codegraphcontext jcodemunch repowise prism optave-codegraph
uv run --no-project --python 3.13 python scripts/smoke_table.py
powershell -ExecutionPolicy Bypass -File scripts/neo4j.ps1
```

codebase-memory-mcp also needs the owner-only folders described above.

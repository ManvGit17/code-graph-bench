# Related work

Searched 2026-12-05, then again in full on **2026-12-18**. Sources: GitHub, arXiv, Hugging Face datasets, vendor blogs, dev.to. Repository facts (creation date, last push, licence, stars) come from the GitHub API on 2026-12-18. Paper facts come from each paper's abstract or HTML page. Where something wasn't confirmed, the entry says so. **Check date:** the link in each entry is its source, and every entry was last checked on 2026-12-18. The first search also named a project called Graft; its original repository couldn't be located again, so it isn't cited.

**Conflict of interest.** The author of Code Graph Bench also wrote [ManvGit17/prism](https://github.com/ManvGit17/prism), an AI code reviewer with a tree-sitter code graph (Python, Java). prism's indexer is in this benchmark as a labelled extra row, beside the seven tools chosen by the selection rules (see `tools.md`). It goes through the same adapter interface, defaults, selection rules and scoring as every other tool, and its adapter should be the one reviewers check hardest.

## 1. Benchmarks that score several existing code-graph tools

These two are the closest prior work. Both are run by a vendor whose own tool is in the comparison.

| | [repowise-bench](https://github.com/repowise-dev/repowise-bench) | [pipeshub-ai/codegraph-bench](https://github.com/pipeshub-ai/codegraph-bench) ([post](https://pipeshub.com/blog/code-graph-benchmark)) |
|---|---|---|
| Run by | Repowise (vendor, in the race) | PipesHub (vendor, in the race; says so in its README) |
| Repo | Created 2026-04-06, last push 2026-11-28, **no licence** | Created 2026-10-22, last push 2026-11-23, **MIT** |
| Tools graded | repowise, CodeGraph, Graphify, code-review-graph, codebase-memory-mcp | PipesHub, Graphify 0.9.92, codebase-memory-mcp 0.12.0, CodeGraphContext 0.6.13 |
| Languages, cross-tool oracle | Go, TypeScript (cobra, gitleaks, syft, zod, hono) | Python (requests, django, PipesHub backend), TypeScript (excalidraw, PipesHub frontend), Go (gin, client-go), Java (spring-petclinic, guava) |
| Static truth | Compiler call graphs | SCIP indexers (scip-python, scip-typescript, scip-go, scip-java) |
| Runtime truth | None | Django's test suite under a profiler, used for the answer key of its agent questions (B11), not as a second oracle for the graph-accuracy table (B1) |
| Unit scored | Edges | Edges (calls, imports, inheritance), broken down by **edge category** (direct, typed-member, inherited, alias, barrel, decorator, interface-dispatch, …) |
| Other | Per-language grading of repowise alone; rename invariance (Go); build time and memory; ContextBench file retrieval; agent loop | Build time and memory (home-assistant); graph consistency under change (B3/B3b); file localization (SWE-bench Lite/Verified, ContextBench); Claude Code with and without a graph on 300 questions each (Django, VS Code) |
| Not covered | Python and Java across tools; runtime truth; queries; neutrality | CodeGraph, GitNexus, code-review-graph, Serena, repowise, jCodeMunch; query-level scoring; runtime truth as a scored oracle; mutation invariance; neutrality. Two of nine repos are PipesHub's own code, which the authors chose by hand |

**What this means for this project.** Before 2026-12-18 the plan said nobody had a cross-tool oracle for Python or Java. PipesHub's benchmark has one (SCIP, edge-level, four tools), so that claim is withdrawn. The remaining differences are smaller and are stated as such:

1. **Neutral grader.** Neither existing benchmark is: each vendor grades itself. (This project has its own conflict, prism, disclosed above.)
2. **Tool coverage.** The most used tools by stars (CodeGraph, GitNexus, code-review-graph, Serena) are in at most one of the two, and never on Python or Java.
3. **Query-level scoring** (callers, callees, impact to depth 2, tests covering X) instead of edge-level only.
4. **Runtime truth scored as a second oracle,** separately from static truth, for all three languages.
5. **Mutation invariance** (rename and move) for Python, Java and TypeScript.
6. **Calibration cells** against both: one repowise-bench TypeScript repo and one PipesHub repo (requests or spring-petclinic) at the same pinned commits and tool versions. Agreement validates both pipelines; disagreement gets explained before anything is published.

PipesHub's MIT licence would allow reuse with attribution. The plan is still to re-implement, so that the benchmark doesn't inherit another vendor's choices without checking them; where an idea is taken (edge categories, the answer-key conventions), it is credited.

## 2. Agent studies with code-graph tools (Track B prior work)

| Work | Who | What it found | Limits |
|---|---|---|---|
| [nefayran/code-graph-vs-grep](https://github.com/nefayran/code-graph-vs-grep) (MIT, last push 2026-10-27) | One developer | 252 headless Claude Code runs, codebase-memory-mcp raw and through the author's wrapper vs Read/Grep. The graph wasn't cheaper; its one win was Haiku's accuracy on structural questions on a large repo | One tool, author's own wrapper, token-focused |
| [dev.to: CodeGraph on hono](https://dev.to/harrisonsec/i-tested-codegraph-on-hono-the-tool-call-savings-reproduce-the-cost-savings-dont-389p) | One developer | The first run silently had the MCP server disconnected, so every "CodeGraph" run was plain grep. After the fix, fewer tool calls reproduced but cost savings didn't | One tool, one repo. A real example of the silent-failure risk this plan guards against |
| PipesHub B11 (above) | Vendor | Claude Code alone, + Graphify, + PipesHub, three models, 600 questions | Vendor in the race |
| [arXiv 2603.27277](https://arxiv.org/abs/2603.27277) Codebase-Memory (Mar 2026) | Academic authors (Berlin/Heidelberg); not confirmed to be the codebase-memory-mcp maintainers | Graph agent vs file-exploration agent on 31 repos: 83% vs 92% answer quality, about 10× fewer tokens | Graded by the first author against hand-written answers; no call-graph oracle |
| [arXiv 2602.20048](https://arxiv.org/abs/2602.20048) CodeCompass (Feb 2026) | Independent researcher | Own MCP graph server vs vanilla Claude Code vs BM25, 30 FastAPI tasks: large gain on "hidden dependency" tasks | Own tool only, one repo |
| [arXiv 2611.07286](https://arxiv.org/abs/2611.07286) "How Should Agents See Code?" (Nov 2026) | Academic | Representations the authors built (AST, call graph, …) on several task suites | No third-party MCP servers, no graph accuracy |
| [arXiv 2611.21616](https://arxiv.org/abs/2611.21616) Revision-consistent context (2026) | Independent researcher | Whether a tool answers from a mixed old/new graph during edits. CodeGraph 1.5.0 and codebase-memory-mcp 0.9.0 gave mixed answers in 30/30 rename probes before converging | Go only, one probe for third-party tools; consistency, not accuracy |
| Vendor READMEs ([cgraphy](https://github.com/pmgarg/cgraphy), [mbenhamd/codegraph](https://github.com/mbenhamd/codegraph), [polycodegraph](https://github.com/smochan/polycodegraph), [code-cortex-mcp](https://github.com/tigercosmos/code-cortex-mcp), [code-crawler PR #94](https://github.com/nithin554/code-crawler/pull/94)) | Vendors | Self-reported SWE-bench or cost gains | Not reproduced; listed for completeness only |
| ServiceNow Touchstone ([blog](https://www.servicenow.com/community/developer-blog/benchmarking-coding-agents-on-the-now-platform-codebase/ba-p/3617861)) | Company, internal codebase | Reported that headless agents did best with no extra repository context, which also raised cost | Internal code, no third-party graph tools confirmed |

## 3. Repository-context retrieval benchmarks (file level)

[ContextBench](https://github.com/EuniAI/ContextBench) ([2602.05892](https://arxiv.org/abs/2602.05892)), [Agent Retrieval Bench](https://arxiv.org/abs/2607.24882) (427 samples, 25 repos; baselines are BM25, RepoMap-style and embeddings, no third-party graph servers), [SWE Context Bench](https://arxiv.org/abs/2602.08316). These score which **files** a retriever or agent finds, not call-graph answers. Not overlapping with Track A; relevant background for Track B.

## 4. Call-graph ground truth and method

| Work | Use here |
|---|---|
| [TraceEval, arXiv 2605.11006](https://arxiv.org/abs/2605.11006) (SMU, Monash et al., May 2026) | Execution-verified call-graph benchmark, Python/JavaScript/Java, 10,583 single-file programs, scores LLMs not tools. Its tracing method (sys.settrace; Java method injection) is a reference for our runtime truth. Its programs are single files with generated drivers, so not a corpus for us. Code link printed in the abstract; not checked |
| PyCG ([2103.00587](https://arxiv.org/abs/2103.00587)), JARVIS ([2305.05949](https://arxiv.org/abs/2305.05949)), JS missing edges ([2205.06780](https://arxiv.org/abs/2205.06780)), LLM call-graph study ([2410.00603](https://arxiv.org/abs/2410.00603)) | Static call-graph precision/recall; PyCG's micro-benchmark is a source of tricky constructs. TraceEval reports errors in PyCG's hand labels: a reason to hand-check our own truth |
| [DyPyBench, 2403.00539](https://arxiv.org/abs/2403.00539) | 50 executable Python projects, static vs dynamic call graphs: candidate Python corpus with known-working test setups |
| [NYXCorpus, 2402.07294](https://arxiv.org/abs/2402.07294) | Java corpus with dynamic call graphs from test runs |
| [GraphCode-Bench-500](https://huggingface.co/datasets/VittorioRossi/GraphCode-Bench-500-v0) (Hugging Face) | Small upstream/downstream call questions for Python and TypeScript, LSP truth. Not checked further |
| CodexGraph ([2408.03910](https://arxiv.org/abs/2408.03910)), RepoGraph ([2410.14684](https://arxiv.org/abs/2410.14684)), LocAgent ([2503.09089](https://arxiv.org/abs/2503.09089)) | Each builds its own graph and reports task gains; not tool comparisons |

## 5. Lessons carried into the method

From repowise-bench (cite, don't copy: no licence), PipesHub's benchmark, and the agent studies:

1. Grade a known-correct and a known-wrong prediction first.
2. Check adapters against stored raw output (repowise-bench once scored a competitor 45× too low through a regex).
3. Check each tool really ran: path-length limits, missing keys and a disconnected MCP server have all produced silent results in prior work.
4. Always print recall and the number of answers emitted beside precision.
5. Write down every per-tool normalization.
6. When a tool uses the same machinery as the oracle, don't score it against that oracle (PipesHub excluded CodeGraphContext's SCIP mode for this; here, Serena against language-server truth).
7. Track B: randomize arm order, report output and priced tokens, and count or deny subagent turns.

## Stop check

The rule for this phase: stop if a **maintained, neutral** benchmark already covers this. None does. Both cross-tool benchmarks are run by vendors grading their own tool. PipesHub's does narrow the gap (see §1), and that is reported to the user before building further.

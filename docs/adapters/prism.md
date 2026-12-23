# Adapter: prism 1.0.0

Asked through: CLI: `prism graph callers/callees/tests --path <repo>`. Code: `adapters/prism.py`.

- **Written by the author of this benchmark.** Same adapter interface and rules as every other tool.
- No index step: each question indexes the repository again in memory, so its query time includes indexing.
- Naming: dotted module name plus qualified name (a leading `src.` removed); if unknown, the qualified name alone; if ambiguous, the candidate in the same file and line range.
- tests: its `tests` command, which lists direct test callers only.
- impact2: not supported (`neighbours` follows both directions, so it is not a caller query).
- Its MCP tools are review tools with no caller query, which is why the CLI is used.
- `#n` after a name (same-named definitions) is removed.
- On `httpx` every one of the 84 questions asked before the run was stopped passed the 60 s limit. One query timed by hand afterwards, without the limit, finished in 148 s: slow, not hung. Cell recorded as stopped early.

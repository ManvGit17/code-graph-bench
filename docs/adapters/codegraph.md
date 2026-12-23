# Adapter: codegraph 1.6.7

Asked through: MCP: `codegraph_callers`, `codegraph_callees`, `codegraph_impact`. Code: `adapters/codegraph.py`.

- Index: `codegraph init -y <repo>`.
- Setting: `CODEGRAPH_MCP_TOOLS=callers,callees,impact` (documented; by default only `codegraph_explore` is listed). Server flag `--no-telemetry`.
- Naming: short name plus `file`. With several definitions in that file, the block whose line is in the symbol's range.
- `limit` raised to 1000 (default 20).
- Entries marked `via import` or `via reference` are dropped: they are not calls. `via callback registration` and `via instantiation` are kept. In impact output a file entry cannot be told from an import, so file entries are dropped there.
- impact2: depth 2. tests: depth 10, filtered to test functions (it has no query for covering test functions; `affected` lists files).
- The MCP replies are Markdown text. The CLI's `--json` was not used: the plan puts the MCP tool first.

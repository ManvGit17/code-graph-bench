# Adapter: codebase-memory-mcp 0.13.0

Asked through: MCP: `search_graph`, `trace_path`. Code: `adapters/codebase_memory.py`.

- Index: `index_repository`, after deleting any earlier project for the same folder. Needs the owner-only cache folders in `docs/tools.md`.
- Naming: `search_graph` with `^name$`, then the hit in the same file and line range.
- `include_tests` true (default false, which hides test callers); `limit` 5000 and `max_output_tokens` 1000000; `format` json.
- Depth: callers and callees 1, impact2 2, tests 15, filtered to test functions.
- Names outside the project prefix (such as `builtins.str`) are library calls and are left out.

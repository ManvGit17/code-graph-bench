# Adapter: graphify 0.9.131

Asked through: MCP: `get_node`, `get_neighbors`, `affected`. Code: `adapters/graphify.py`.

- Index: `graphify update <repo>` (no model).
- Naming: `get_node` with `path::name()` (`.name()` for a method, `name` for a class). Among several ids, the one whose source line is in the symbol's range.
- callers, callees: `get_neighbors`, `token_budget` 100000. Only `calls` and `indirect_call` edges are kept.
- `get_neighbors` names a callee without its file. A shared name is settled by asking each node with that name whether it is called from that line. A node with no source file (a library) is left out.
- impact2: `affected`, `relations` = calls, indirect_call, depth 2. tests: the same at depth 10.
- On `httpx` its replies hold no `calls` edge from tests that write `httpx.Client()` or `httpx.Response()`, so callers recall is low there. Checked on those two classes' raw replies; not an adapter loss.

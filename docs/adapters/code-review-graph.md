# Adapter: code-review-graph 2.4.0.1

Asked through: MCP: `query_graph_tool`. Code: `adapters/code_review_graph.py`.

- Index: `code-review-graph build --repo <repo>`.
- Naming: `<absolute path>::Qualified.name`.
- callers_of, callees_of, tests_for; `max_results` 100000.
- Results marked `target_resolution: unresolved` (names it could not bind, listed beside resolved ones) are dropped.
- impact2: not supported. Its impact query starts from changed files, not from a symbol.
- A `:S<hash>` suffix (same-named definitions) is removed.

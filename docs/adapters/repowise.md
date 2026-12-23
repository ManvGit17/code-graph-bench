# Adapter: repowise 0.64.1

Asked through: MCP: `get_context`. Code: `adapters/repowise.py`.

- Index: `repowise init --yes --no-prose <repo>` with a throwaway home folder. No model, no API key.
- Naming: `path::Qualified.name`. A reply that falls back to the file's card is `not_found`.
- Only entries with `edge_type: calls` are kept (imports are mixed in).
- impact2, tests: not supported (no symbol query).

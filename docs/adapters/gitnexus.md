# Adapter: gitnexus 1.6.12

Asked through: MCP: `context`, `impact`. Code: `adapters/gitnexus.py`.

- Index: `gitnexus analyze --index-only <repo>` (`--skip-git` only for the fixture, which has no `.git`).
- Naming: `context` with `name` and `file_path`; an ambiguous reply is settled by line, then asked by `uid`.
- callers, callees: `context` `incoming.calls` and `outgoing.calls`.
- impact2, tests: `impact` upstream with `relationTypes` CALLS, `includeTests` true, `limit` 10000, `maxDepth` 2 or 32.
- Open: whether `context` shortens long lists. Check on the pilot's raw output.
- On `requests` its replies report call sites dropped because the receiver's type was unknown (for example 23 for `get`). That is the tool's answer, not an adapter loss.

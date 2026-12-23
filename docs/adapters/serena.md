# Adapter: serena 2.1.0

Asked through: MCP: `serena_repl` running `s.lsp.find_referencing_symbols`. Code: `adapters/serena.py`.

- Index: `serena project create <repo> --language python --index`. Dashboard and log window off.
- Naming: name path (`Class/method`) plus file.
- A reference's caller is the function around the referenced line, or the module. References on import lines are dropped.
- It answers references, not calls: passing a function as a value counts as a caller.
- callees, impact2, tests: not supported. **Scored against runtime truth only**: it asks a language server, so static truth would be circular.
- It follows the repository's own Pyright settings. `requests` sets `[tool.pyright] include = ["src/requests"]`, so on the pilot it reported no caller in `tests/`. Left as is (default settings).

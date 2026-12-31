# Adapter: serena 2.1.0

Asked through: MCP: `serena_repl` running `s.lsp.find_referencing_symbols`. Code: `adapters/serena.py`.

- Index: `serena project create <repo> --language <language> --index`. Dashboard and log window off.
- Naming: name path (`Class/method`) plus file.
- A reference's caller is the function around the referenced line, or the module. References on import lines are dropped.
- It answers references, not calls: passing a function as a value counts as a caller.
- callees, impact2, tests: not supported. **Scored against runtime truth only**: it asks a language server, so static truth would be circular.
- It follows the repository's own Pyright settings. `requests` sets `[tool.pyright] include = ["src/requests"]`, so on the pilot it reported no caller in `tests/`. Left as is (default settings).

## TypeScript and Java (Phase 3b Part 4)

- **Language servers:** the ones Serena downloaded in Phase 0 (versions in `tools.lock.toml`) are copied into each run's empty home, so nothing is downloaded again.
- **Changed settings, Java only,** both documented by Serena: `maven_user_settings` points at `D:\cgb-data\m2`, because the default writes to the user's own home folder; `gradle_import_enabled` is off, because the Java key is made with Maven and spring-petclinic has files for both.
- **gson** is one Maven module. Its parent's `pom.xml` is put beside the copy, as in a checkout.
- **Names:** when Serena finds no symbol, or several, for our name, the adapter looks the short name up in the file and takes the symbol on the asked line. This covers overloads (`parse[1]`) and functions inside unnamed functions.
- **Left out:** imports, re-exports (`export { x } from ...`), and lines that are only a comment (`* {@link Lib#over}`). They mention a name and do not use it.
- **A long answer** comes back as line numbers without code. It is read the same way.
- **A race in Java.** Serena asks its Java server about a file 1 ms after opening it. On commons-cli the server then answers for the class around the method; spring-petclinic and gson are not affected. This is scored as it is. [What it costs](../results/track-a-serena.md) is measured separately.
- **Asked twice (2026-12-29):** zustand, spring-petclinic and gson gave the same answers every time. commons-cli changed one answer (`AmbiguousOptionException.createMessage`, by the race above). hono changed one: `benchmarks/jsx/src/react-jsx/hono.ts::render` had its caller in two runs and none in the scored one. Why is not established. h3 was the same in two runs. The scores use the last full run, not the best one.

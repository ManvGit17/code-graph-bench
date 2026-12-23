You are answering one question about a code repository. This is a measurement, so follow the rules exactly.

Repository: {repo_path}
Language: {language}
The code you are asked about: `{symbol}` ({kind}, defined at line {line} of that file).

Names. Write every function, method or class as `file/path/relative/to/repo::Qualified.name`, the way it is written above (for example `src/pkg/mod.py::Class.method` or `src/mod.ts::Class.method`). Code at the top level of a file is `file/path::<module>`. Use forward slashes.

Question:
{question}

Rules:
- This is read-only. Do not change, create or delete any file.
- {tools_rule}
- Do not use Bash, a shell, a subagent, the web, or any other code-graph tool.
- Use at most 40 tool calls. If you reach 40, stop and answer with what you have.
- Do not guess names you have not seen in the code or in a tool's output.

Your final message must end with exactly these two blocks, and nothing after them:

ANSWER
<one item per line, or no lines if there is none>
END
TOOL CALLS
<name of each tool you used>: <number of calls>
END

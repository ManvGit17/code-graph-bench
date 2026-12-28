"""prism (the benchmark author's own tool): its CLI, which indexes in memory on every call."""
import re

from base import Adapter, Parsed, Ref, TIMEOUT, TOOLS, holds, run

EXE = TOOLS / "prism/1.0.0/Scripts/prism.exe"
ROW = re.compile(r"^\s+[\d.]+\s+\S+\s+(\S+)\s+(.+?):(\d+)\s*$")
CANDIDATE = re.compile(r"^\s+(\S+)\s+(.+?):(\d+)\s*$")


def module_name(path):
    names = path.removesuffix(".py").removesuffix("/__init__").split("/")
    return ".".join(names[1:] if names[0] == "src" else names)


class Prism(Adapter):
    name = "prism"
    languages = ("python", "java")
    supports = ("callers", "callees", "tests")  # `neighbours` mixes both directions, so no impact

    def index(self):
        return {"output": "no index step: `--path` indexes in memory on every query"}

    def cli(self, raw, question, name):
        done = run([EXE, "graph", question, name, "--path", self.repo], self.env, self.repo,
                   self.log, timeout=TIMEOUT, check=False)
        raw["calls"].append({"tool": f"graph {question}", "args": name, "exit": done["exit"],
                             "reply": done["stdout"], "stderr": done["stderr"][-2000:]})
        return done

    def ask(self, question, symbol):
        raw = {"calls": []}
        # The path gives Python's module name but not Java's package, so that try would only miss.
        python = symbol["path"].endswith(".py")
        done = self.cli(raw, question, f"{module_name(symbol['path'])}.{symbol['qualname']}") if python else None
        if not done or done["exit"] == 1:  # no match: try the qualified name alone
            done = self.cli(raw, question, symbol["qualname"])
        if done["exit"] == 2:  # ambiguous: take the candidate in this file and line range
            for line in (done["stdout"] + done["stderr"]).splitlines():
                match = CANDIDATE.match(line)
                if match and match.group(2) == symbol["path"] and holds(symbol, int(match.group(3))):
                    self.cli(raw, question, match.group(1))
                    break
        return raw

    def parse(self, question, symbol, raw):
        call = raw["calls"][-1]
        if call["exit"] in (1, 2):
            said = call["reply"] + call["stderr"]
            if "no symbol matches" in said or "ambiguous" in said:
                return Parsed("not_found", note=said[-200:])
        if call["exit"]:
            return Parsed("error", note=(call["reply"] + call["stderr"])[-200:])
        refs = []
        for match in filter(None, map(ROW.match, call["reply"].splitlines())):
            name, row = re.sub(r"#\d+", "", match.group(1)), match.group(0).strip()
            if name.endswith(".py"):  # module-level code is listed as its file
                refs.append(Ref(name, name.rsplit("/", 1)[-1], text=row))
            else:
                refs.append(Ref(name=name, text=row))
        return Parsed("ok", refs)

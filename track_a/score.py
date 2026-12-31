"""Score stored answers against both keys. No tool is run here.

Rules (also in the generated table):
  - Headline edges are plain calls and constructor calls. An answer that the same key lists
    under another kind (decorator, module, via_external) is left out: neither right nor wrong.
    Those kinds get their own recall rows.
  - A symbol is never part of its own answer.
  - A callee given as `C.__init__` counts as the class `C` when the key lists `C` and not the
    method.
  - Asked about `C.__init__`, an answer that the key gives for the class `C` (the code that
    constructs it) is neither right nor wrong: the keys record `C()` as a call of `C`.
  - Reading a property is its own edge kind. A caller or impact answer the key reaches only
    through one is neither right nor wrong.
  - An unmapped entry is a wrong answer.
  - TypeScript and Java: an implementation of an expected method is neither right nor wrong,
    and so is an answer the key gives for the method the asked one implements. Tests are test
    files in TypeScript, test methods in Java.
  - Java: `C.<init>(...)` is treated as Python's `C.__init__`. An answer the mapper could only
    read as "some overload of this name" (`Lib.over(*)`) is right if the key expects any
    overload of that name, and counts once.
  - Java: tools name field initialisers and `static {}` blocks after the class or the file. A
    caller given as the class `C` or as the file is read as `C`'s initialiser when the key has a
    call from there: scored apart as module code, like Python's. Otherwise it is wrong.
  - Java's and TypeScript's runtime keys name the method that ran. A call written against a parent's method is the
    same call, so naming that method instead of the override is neither right nor wrong; so are
    the callers of an override when the parent's method was asked about. A method with no body
    never runs (a lambda, proxy or mock does): the runtime key does not judge it, as a callee or
    as the symbol asked about. These two rules were fixed before any runtime score of either
    language was seen.
  - No answers: no precision. Empty key: no recall. Both are counted, not hidden.
  - not_found and error answers are left out of precision and recall; "recall, all asked"
    counts them as answering nothing.
"""
import random
import re

import truth

QUESTIONS = ("callers", "callees", "impact2", "tests")
CONSTRUCTORS = (".__init__", ".constructor")
JAVA_CONSTRUCTOR = re.compile(r"\.<init>\(.*\)$")


def constructed_class(node):
    """`C.__init__`, `C.constructor` or Java's `C.<init>(int)` -> C; anything else -> None."""
    if node.endswith(CONSTRUCTORS):
        return node.rsplit(".", 1)[0]
    match = JAVA_CONSTRUCTOR.search(node)
    return node[:match.start()] if match else None


def any_overload(answer, expected):
    """Java: `Lib.over(*)` becomes an expected overload of Lib.over when there is one."""
    resolved = set()
    for node in answer:
        if node.endswith("(*)"):
            matches = sorted(e for e in expected if e.startswith(node[:-3] + "("))
            node = matches[0] if matches else node
        resolved.add(node)
    return resolved


def initialisers_meant(node, question, symbol, key):
    """Java: the initialisers that call the asked symbol from the class or file `node` names."""
    if key.language != "java" or question == "callees":
        return set()
    targets = {symbol, constructed_class(symbol), *key.declarations.get(symbol, ())}
    if question == "impact2":  # or that call one of its direct callers
        targets |= key.answer("callers", symbol)
    callers = set().union(*(key.into.get(t, {}).get("module", set()) for t in targets))
    if node.endswith("::<module>"):
        return {c for c in callers if c.split("::")[0] == node.split("::")[0]}
    return {c for c in callers if c.rpartition(".")[0] == node}


BOOTSTRAPS = 1000


def judge(record, key, repo_symbols):
    """(right, emitted, expected) for one answered question under one key."""
    answer, expected = adjusted(record, key)
    return len(answer & expected), len(answer) + len(record["unmapped"]), len(expected)


def adjusted(record, key):
    """(answer, expected) as sets, after the rules above have been applied to the answer."""
    question, symbol = record["question"], record["symbol"]
    expected = key.answer(question, symbol)
    answer = any_overload(set(record["answer"]), expected) - {symbol}
    answer = {a for a in answer if not initialisers_meant(a, question, symbol, key)}
    if question == "callees":
        for node in list(answer):
            cls = constructed_class(node)
            if cls and node not in expected and cls in expected:
                answer.discard(node)
                answer.add(cls)
        answer -= set().union(*(key.implementations.get(e, set()) for e in expected)) - expected
        if key.names_what_ran:
            parents = set().union(key.no_body, *(key.declarations.get(e, set()) for e in expected)) - expected
            answer = any_overload(answer, parents) - parents
    if question in ("callers", "callees"):
        other = set().union(*(key.answer(question, symbol, k) for k in truth.KINDS_OF[key.language][1:]))
        answer -= other - expected
    elif question == "impact2":
        answer = {a for a in answer if not a.endswith("::<module>")}
        answer -= key.impact_with_property(symbol) - expected
    elif question == "tests":
        answer = key.as_tests(answer)
    if question != "callees":
        if constructed_class(symbol):
            answer -= key.answer(question, constructed_class(symbol)) - expected
        for declared in key.declarations.get(symbol, ()):
            answer -= key.answer(question, declared) - expected
        if key.names_what_ran:
            for override in key.implementations.get(symbol, ()):
                answer -= key.answer(question, override) - expected
    return answer, expected


def ratio(rows, top, bottom):
    total = sum(r[bottom] for r in rows)
    return sum(r[top] for r in rows) / total if total else None


def interval(rows, top, bottom, seed):
    """95% bootstrap interval over symbols."""
    if ratio(rows, top, bottom) is None:
        return None
    rng = random.Random(seed)
    values = sorted(v for v in (ratio(rng.choices(rows, k=len(rows)), top, bottom)
                                for _ in range(BOOTSTRAPS)) if v is not None)
    return [round(values[int(0.025 * len(values))], 4), round(values[int(0.975 * len(values)) - 1], 4)]


def mean(values):
    return round(sum(values) / len(values), 4) if values else None


def summarize(records, keys_by_repo, key_name, seed):
    """One cell: the records of one tool, one question, one or all repositories."""
    records = [r for r in records if r["symbol"] not in keys_by_repo[r["repo"]][key_name].no_body]
    statuses = {s: sum(r["status"] == s for r in records)
                for s in ("ok", "not_found", "error", "unsupported")}
    rows, unanswered_expected = [], 0
    for r in records:
        key = keys_by_repo[r["repo"]][key_name]
        if r["status"] == "ok":
            right, emitted, expected = judge(r, key, None)
            rows.append({"right": right, "emitted": emitted, "expected": expected})
        elif r["status"] in ("not_found", "error"):
            unanswered_expected += len(key.answer(r["question"], r["symbol"]))
    quiet = [r for r in rows if not r["expected"]]
    right = sum(r["right"] for r in rows)
    all_expected = sum(r["expected"] for r in rows) + unanswered_expected
    precision, recall = ratio(rows, "right", "emitted"), ratio(rows, "right", "expected")
    return {
        **statuses, "asked": len(records),
        "emitted": sum(r["emitted"] for r in rows), "right": right,
        "expected": sum(r["expected"] for r in rows),
        "precision": None if precision is None else round(precision, 4),
        "recall": None if recall is None else round(recall, 4),
        "precision_ci": interval(rows, "right", "emitted", seed),
        "recall_ci": interval(rows, "right", "expected", seed),
        "precision_mean": mean([r["right"] / r["emitted"] for r in rows if r["emitted"]]),
        "recall_mean": mean([r["right"] / r["expected"] for r in rows if r["expected"]]),
        "recall_all_asked": round(right / all_expected, 4) if all_expected else None,
        "empty_answers": sum(not r["emitted"] for r in rows),
        "quiet_when_nothing": [sum(not r["emitted"] for r in quiet), len(quiet)],
    }


def other_kind_recall(records, keys_by_repo, key_name, kind, question):
    found = expected = 0
    for r in records:
        if r["status"] != "ok" or r["question"] != question:
            continue
        key = keys_by_repo[r["repo"]][key_name]
        want = key.answer(question, r["symbol"], kind)
        got = set(r["answer"]).union(*(initialisers_meant(a, question, r["symbol"], key)
                                       for a in r["answer"]))
        found += len(want & got)
        expected += len(want)
    return [found, expected]


def flag_reason(records, keys_by_repo):
    """The "did it really run" check for one tool on one repository (plan, section 5)."""
    asked = [r for r in records if r["status"] != "unsupported"
             and any(k.answer(r["question"], r["symbol"]) for k in keys_by_repo[r["repo"]].values())]
    if not asked:
        return "no supported question was asked"
    ok = [r for r in asked if r["status"] == "ok"]
    if len(ok) * 2 < len(asked):
        return f"only {len(ok)} of {len(asked)} questions came back ok"
    empty = sum(not r["answer"] and not r["unmapped"] for r in ok)
    if empty * 2 > len(ok):
        return f"{empty} of {len(ok)} ok answers were empty although a key had an answer"
    return ""

"""pytest plugin that records which repo function calls which, with sys.monitoring.

Loaded with `-p trace_plugin`. Environment: CGB_TRACE_ROOT (the repo) and CGB_TRACE_OUT (folder).

Events used:
  PY_START  a Python function begins: its caller is the nearest repo frame below it.
  CALL      repo code is about to call something. This is how we see constructors, generator
            creation, and calls that go into library or C code (which leave no Python frame).
  C_RETURN / C_RAISE  that library or C call has finished.
"""
import os
import sys
import threading
from pathlib import Path
from types import FunctionType, MethodType

import pytest

import common

ROOT = Path(os.environ["CGB_TRACE_ROOT"]).resolve()
OUT = Path(os.environ["CGB_TRACE_OUT"])
monitoring = sys.monitoring
TOOL = monitoring.PROFILER_ID
EVENTS = monitoring.events
getframe = sys._getframe  # bound now: a test may delete or replace sys._getframe

NEW_LOCALS = 0x2                    # set on functions, not on module or class bodies
DEFERRED = 0x20 | 0x80 | 0x200      # generator, coroutine, async generator

modules = common.index_repo(ROOT)
# (file, name line) -> class id, to turn a class object into a node
classes = {(m.rel, s["line"]): s["id"] for m in modules.values() for s in m.symbols
           if s["kind"] == "class"}
class_ids = {(m.rel, s["id"].split("::", 1)[1]): s["id"]
             for m in modules.values() for s in m.symbols if s["kind"] == "class"}

edges = {}          # (caller, callee) -> {"kinds": set, "lines": set, "direct": bool}
covering = {}       # function -> set of test ids
collected = set()
current_test = None
rel_paths = {}      # co_filename -> repo-relative path, or None
created = set()     # generator code already given an edge when it was created
pending = threading.local()


def rel_path(filename):
    try:
        return rel_paths[filename]
    except KeyError:
        found = None
        if not filename.startswith("<"):
            try:
                found = Path(filename).resolve().relative_to(ROOT).as_posix()
            except (ValueError, OSError):
                pass
        if found not in modules:  # e.g. a virtualenv inside the repo
            found = None
        rel_paths[filename] = found
        return found


def external_calls():
    """frame id -> what that frame is calling right now (only non-Python callees)."""
    try:
        return pending.calls
    except AttributeError:
        pending.calls = {}
        return pending.calls


def record(frame, callee, kind, external):
    """`frame` is the repo frame doing the calling."""
    rel = rel_path(frame.f_code.co_filename)
    # A class body folds into what surrounds it, so take the line and walk the index.
    module = modules[rel]
    code = frame.f_code
    caller = common.node_id(rel, code.co_qualname)
    if not code.co_flags & NEW_LOCALS:
        caller = module.enclosing_function(frame.f_lineno) or module.module_id
    edge = edges.setdefault((caller, callee), {"kinds": set(), "lines": set(), "direct": False})
    kinds = {kind} if kind == "ctor" else set()
    if frame.f_lineno in module.decorator_lines:
        kinds.add("decorator")
    if caller == module.module_id:
        kinds.add("module")
    edge["kinds"] |= kinds or {"call"}
    edge["lines"].add(frame.f_lineno)
    edge["direct"] = edge["direct"] or not external


def on_start(code, offset):
    rel = rel_path(code.co_filename)
    if rel is None:
        return monitoring.DISABLE
    if not code.co_flags & NEW_LOCALS:
        return None  # module or class body, not a call
    callee = common.node_id(rel, code.co_qualname)
    if code.co_name.startswith("<"):
        return None  # lambdas and generator expressions are part of the function around them
    if current_test:
        covering.setdefault(callee, set()).add(current_test)
    if code.co_flags & DEFERRED and code in created:
        return None
    frame = getframe(1).f_back
    skipped = False
    while frame is not None and rel_path(frame.f_code.co_filename) is None:
        frame, skipped = frame.f_back, True
    if frame is None:
        return None
    running = external_calls().get(id(frame))
    if running is not None:
        if running == "class" and not skipped and code.co_name in ("__init__", "__new__"):
            return None  # already recorded as a ctor edge to the class
        skipped = True
    record(frame, callee, "call", skipped)
    return None


def python_function(target):
    """The Python function a callable runs directly, or None.

    Type checks use type(), never getattr on the object: a test's mock or proxy must not
    have its own code run by the tracer."""
    if type(target) is MethodType:
        target = target.__func__
    return target if type(target) is FunctionType else None


def class_node(cls):
    name = cls.__module__
    module = sys.modules.get(name) if isinstance(name, str) else None
    filename = getattr(module, "__file__", None)
    rel = rel_path(filename) if filename else None
    if rel is None:
        return None
    qualname = cls.__qualname__.replace(".<locals>", "")
    if (rel, qualname) in class_ids:
        return class_ids[rel, qualname]
    # A package may set __module__ to its own name on what it exports (httpx does),
    # so the class is defined in another file. Take it if only one file has that name.
    same = [node for (_, name), node in class_ids.items() if name == qualname]
    return same[0] if len(same) == 1 else None


def on_call(code, offset, target, arg0):
    if rel_path(code.co_filename) is None:
        return monitoring.DISABLE
    frame = getframe(1)
    calls = external_calls()
    calls.pop(id(frame), None)
    function = python_function(target)
    if function is not None:
        inner = function.__code__
        rel = rel_path(inner.co_filename)
        if rel is not None and inner.co_flags & DEFERRED and not inner.co_name.startswith("<"):
            # A generator or coroutine starts later, maybe from somewhere else.
            # Static analysis credits whoever created it, so do the same.
            created.add(inner)
            record(frame, common.node_id(rel, inner.co_qualname), "call", False)
    elif issubclass(type(target), type):
        node = class_node(target)
        if node:
            record(frame, node, "ctor", False)
            calls[id(frame)] = "class"
        else:
            calls[id(frame)] = "c"
    elif python_function(getattr(type(target), "__call__", None)) is None:
        calls[id(frame)] = "c"
    return None


def on_c_return(code, offset, target, arg0):
    external_calls().pop(id(getframe(1)), None)


def pytest_collection_modifyitems(items):
    for item in items:
        collected.add(test_id(item))


def test_id(item):
    """Parametrized cases share one node: the test function."""
    function = getattr(item, "function", None)
    rel = rel_path(str(item.path))
    if function is None or rel is None:
        return item.nodeid
    return common.node_id(rel, function.__qualname__)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item):
    global current_test
    current_test = test_id(item)
    try:
        return (yield)
    finally:
        current_test = None


def pytest_unconfigure(config):
    monitoring.set_events(TOOL, 0)
    rows = []
    for (caller, callee), e in sorted(edges.items()):
        kinds = e["kinds"] | (set() if e["direct"] else {"via_external"})
        rows.append({"from": caller, "to": callee, "kinds": sorted(kinds),
                     "lines": sorted(e["lines"])})
    common.write_jsonl(OUT / "runtime.jsonl", rows)
    common.write_jsonl(OUT / "tests_covering.jsonl",
                       [{"function": f, "tests": sorted(t)} for f, t in sorted(covering.items())])
    common.write_json(OUT / "tests_collected.json", sorted(collected))


# Start now, not in pytest_configure: `-p` plugins load before other plugins and conftest.py,
# which usually import the package, and its module code would run unseen.
monitoring.use_tool_id(TOOL, "cgb-trace")
monitoring.register_callback(TOOL, EVENTS.PY_START, on_start)
monitoring.register_callback(TOOL, EVENTS.CALL, on_call)
monitoring.register_callback(TOOL, EVENTS.C_RETURN, on_c_return)
monitoring.register_callback(TOOL, EVENTS.C_RAISE, on_c_return)
monitoring.set_events(TOOL, EVENTS.PY_START | EVENTS.CALL)

"""List the properties of each corpus repo, from its source with `ast`.

The keys record reading a property as a call of it, and do not say which targets are
properties. Writes track_a/properties/python.json; re-run it if a corpus pin changes.
"""
import ast
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "truth" / "python"))

import common  # noqa: E402

OUT = HERE / "properties" / "python.json"


def is_property(decorator):
    """`@property`, `@cached_property`, `@functools.cached_property`, any `...property`."""
    name = getattr(decorator, "attr", getattr(decorator, "id", ""))
    return name.endswith("property")


def properties(root):
    """Node ids of the methods under a property decorator."""
    return sorted({node_id for module in common.index_repo(root).values()
                   for node_id, node in module._functions
                   if any(is_property(d) for d in node.decorator_list)})


def main():
    result = {name: {"commit": repo["commit"], "properties": properties(common.clone_dir(repo))}
              for name, repo in common.load_corpus().items()}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_bytes((json.dumps(result, indent=1) + "\n").encode())
    print({name: len(r["properties"]) for name, r in result.items()})


if __name__ == "__main__":
    main()

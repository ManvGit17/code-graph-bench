"""One example of each category, in a small repository written for the test."""
import ast

import pytest

import classify

FILES = {
    "pkg/__init__.py": "from .core import Thing, helper\n",
    "pkg/core.py": '''\
def helper():
    pass


class Base:
    def shared(self):
        pass

    def hook(self):
        pass


class Thing(Base):
    def run(self):
        self.stop()
        self.shared()

    def stop(self):
        pass

    def hook(self):
        pass
''',
    "use.py": '''\
import pkg
from pkg import helper as aid
from pkg.core import Thing, helper


def plain():
    helper()


def aliased():
    aid()


def exported():
    pkg.helper()


def build():
    Thing()


def typed(x: Thing):
    x.stop()


def untyped(y):
    y.stop()


def operator(a, b):
    a < b
''',
    "many.py": "".join(f"class C{n}:\n    def go(self):\n        pass\n\n\n" for n in range(5))
               + "def call(z):\n    z.go()\n",
}


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    root = tmp_path_factory.mktemp("repo")
    for name, text in FILES.items():
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return classify.Source(root)


def line_of(path, function):
    """The line of the first expression statement in the named function."""
    for node in ast.walk(ast.parse(FILES[path])):
        if isinstance(node, ast.FunctionDef) and node.name == function:
            return node.body[0].lineno


@pytest.mark.parametrize("caller,function,target,kinds,static,expected", [
    ("use.py::plain", "plain", "pkg/core.py::helper", ["call"], True, "direct"),
    ("use.py::aliased", "aliased", "pkg/core.py::helper", ["call"], True, "import-alias"),
    ("use.py::exported", "exported", "pkg/core.py::helper", ["call"], True, "re-export"),
    ("use.py::build", "build", "pkg/core.py::Thing", ["ctor"], True, "ctor"),
    ("use.py::typed", "typed", "pkg/core.py::Thing.stop", ["call"], True, "typed-member"),
    ("use.py::untyped", "untyped", "pkg/core.py::Thing.stop", ["call"], True, "untyped-member"),
    ("use.py::operator", "operator", "pkg/core.py::Thing.stop", ["call"], True, "other"),
    ("pkg/core.py::Thing.run", "run", "pkg/core.py::Thing.stop", ["call"], True, "self-member"),
    ("use.py::typed", "typed", "pkg/core.py::Base.shared", ["via_external"], True, "callback"),
    ("use.py::plain", "plain", "pkg/core.py::helper", ["decorator"], True, "decorator"),
    ("use.py::<module>", "plain", "pkg/core.py::helper", ["module"], True, "module-level"),
    ("use.py::untyped", "untyped", "pkg/core.py::Thing.hook", ["call"], False, "dispatch"),
    ("many.py::call", "call", "many.py::C0.go", ["call"], True, "common-name"),
])
def test_category(source, caller, function, target, kinds, static, expected):
    path = caller.split("::")[0]
    assert source.category(caller, target, kinds, [line_of(path, function)], static) == expected


def test_inherited(source):
    line = line_of("pkg/core.py", "run") + 1
    assert source.category("pkg/core.py::Thing.run", "pkg/core.py::Base.shared", ["call"], [line], True) == "inherited"

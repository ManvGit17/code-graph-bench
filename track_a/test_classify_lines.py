"""One example of each kind of call, in two small repositories written for the test."""
import pytest

from classify_lines import Source, receiver

JAVA = '''\
class Base { void shared() {} }
class Lib extends Base {
  void run(Other o) {
    stop();
    shared();
    o.go();
    make().go();
    new Other().go();
    over(1);
    new Other();
  }
  void stop() {}
  void over(int a) {}
  void over(String a) { stop(); }
}
'''
TS = '''\
import { y as z, w } from "./index.ts";
export function f(o: Other) {
  z(); w(); g(); o.go(); find().go();
}
function g() {}
'''


def symbol(path, name, line, end, kind="method"):
    return {"id": f"{path}::{name}", "kind": kind, "line": line, "start": line, "end": end}


@pytest.fixture
def java(tmp_path):
    (tmp_path / "L.java").write_text(JAVA)
    return Source("java", tmp_path, [
        symbol("L.java", "Base", 1, 1, "class"), symbol("L.java", "Base.shared()", 1, 1),
        symbol("L.java", "Lib", 2, 15, "class"), symbol("L.java", "Lib.run(Other)", 3, 11),
        symbol("L.java", "Lib.stop()", 12, 12), symbol("L.java", "Lib.over(int)", 13, 13),
        symbol("L.java", "Lib.over(String)", 14, 14)])


@pytest.mark.parametrize("target, line, wanted", [
    ("L.java::Lib.stop()", 4, "self-member"), ("L.java::Base.shared()", 5, "inherited"),
    ("O.java::Other.go()", 6, "typed-member"), ("O.java::Other.go()", 7, "untyped-member"),
    ("O.java::Other.go()", 8, "typed-member"), ("L.java::Lib.over(int)", 9, "overload"),
    ("O.java::Other.<init>()", 10, "ctor"), ("O.java::Other.stay()", 6, "other")])
def test_java(java, target, line, wanted):
    assert java.category("L.java::Lib.run(Other)", target, ["call"], [line]) == wanted


def test_java_kinds_and_the_wrong_overload_of_the_caller(java):
    assert java.category("L.java::Lib.<clinit>", "L.java::Lib.stop()", ["call", "module"], [4]) == "module-level"
    assert java.category("L.java::Lib.run(Other)", "L.java::Lib.stop()", ["reference"], [4]) == "reference"
    assert java.call_lines("L.java::Lib.over(int)", "L.java::Lib.stop()") == []
    assert java.sibling("L.java::Lib.over(int)", "L.java::Lib.stop()") == "overload"
    assert java.sibling("L.java::Lib.stop()", "L.java::Lib.over(int)") == "other"


@pytest.mark.parametrize("target, wanted", [
    ("a.ts::y", "import-alias"), ("a.ts::w", "re-export"), ("m.ts::g", "direct"),
    ("a.ts::Other.go", "typed-member")])
def test_typescript(tmp_path, target, wanted):
    (tmp_path / "m.ts").write_text(TS)
    (tmp_path / "index.ts").write_text('export { y, w } from "./a.ts";\n')
    source = Source("typescript", tmp_path, [symbol("m.ts", "f", 2, 4, "function"), symbol("m.ts", "g", 5, 5, "function")])
    assert source.category("m.ts::f", target, ["call"], [3]) == wanted


def test_receiver():
    assert receiver("  .go(", 3) == "()"
    assert receiver("a.b?.go(", 5) == "a.b"
    assert receiver("new pkg.Lib(", 8) == "new"
    assert receiver("new Lib(1).go(", 11) == "Lib"

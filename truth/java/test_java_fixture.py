"""Checks on the Java static truth, run before any real repo.

    D:\\cgb-data\\venvs\\fixture\\Scripts\\python.exe -m pytest truth/java

Needs the fixture's Maven dependencies in D:\\cgb-data\\m2 (JUnit and Maven's own plugins):
    truth\\setup_envs.ps1 -Lang java -Repo fixture
"""
import json
import re
import shutil

import pytest

import java_static
import pipeline

if not (pipeline.DATA / "envs" / "java" / "fixture.json").exists():
    pytest.skip("the fixture's Maven dependencies are missing: run "
                "truth\\setup_envs.ps1 -Lang java -Repo fixture", allow_module_level=True)

FIXTURE = pipeline.PROJECT / "fixture" / "java"
EXPECTED = json.loads((pipeline.PROJECT / "fixture" / "expected.json").read_text(
    encoding="utf-8"))["languages"]["java"]
CALLS = {(e["from"], e["to"]) for e in EXPECTED["calls"]}
SIGNATURE = re.compile(r"\(.*\)$")


def plain(node):
    """expected.json writes Checkout.checkout; the key writes Checkout.checkout(List,Discount)."""
    return SIGNATURE.sub("", node)


def under_fixture_conventions(edges):
    """expected.json lists calls between its functions: constructors drop out."""
    listed = set(EXPECTED["functions"])
    pairs = {(plain(e["from"]), plain(e["to"])) for e in edges if "ctor" not in e["kinds"]}
    return {(a, b) for a, b in pairs if a in listed and b in listed}


def assert_matches(edges, expected):
    got = under_fixture_conventions(edges)
    assert got == expected, f"missing {sorted(expected - got)}, extra {sorted(got - expected)}"


def run_static(root, out):
    java_static.extract(root, out, {}, out / "work")
    return pipeline.read_jsonl(out / "static.jsonl")


@pytest.fixture(scope="module")
def repo_copy(tmp_path_factory):
    root = tmp_path_factory.mktemp("fixture") / "java"
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns("target"))
    return root


@pytest.fixture(scope="module")
def static_out(repo_copy, tmp_path_factory):
    out = tmp_path_factory.mktemp("static")
    return run_static(repo_copy, out), out


def test_maven_import_ok(static_out):
    meta = json.loads((static_out[1] / "meta_static.json").read_text(encoding="utf-8"))
    assert meta["maven_import"]["last"] == "OK", meta["maven_import"]
    assert meta["counts"]["call_sites_without_definition"] == 0
    assert meta["maven_import"]["compile_errors"]["files"] == 0
    assert meta["maven_import"]["compile_errors"]["files_reported_on"] == meta["maven_import"]["compile_errors"]["files_listed"]


def test_static_equals_expected(static_out):
    assert_matches(static_out[0], CALLS)


def test_constructor_points_at_class(static_out):
    kinds = {(e["from"], e["to"]): e["kinds"] for e in static_out[0]}
    test = "src/test/java/shop/CheckoutTest.java::CheckoutTest.testCheckoutHalfOff()"
    assert kinds[test, "src/main/java/shop/HalfOff.java::HalfOff"] == ["ctor"]


def test_symbols_cover_expected_functions(static_out):
    symbols = {plain(r["id"]) for r in pipeline.read_jsonl(static_out[1] / "symbols.jsonl")}
    assert set(EXPECTED["functions"]) <= symbols


def test_tests_are_marked(static_out):
    marked = {plain(r["id"]) for r in pipeline.read_jsonl(static_out[1] / "symbols.jsonl")
              if r.get("test")}
    assert marked == set(EXPECTED["tests"])


def test_override_pair(static_out):
    rows = pipeline.read_jsonl(static_out[1] / "overrides.jsonl")
    assert rows == [{"declared": "src/main/java/shop/Discount.java::Discount.apply(double)",
                     "implementation": "src/main/java/shop/HalfOff.java::HalfOff.apply(double)"}]


@pytest.mark.parametrize("change", ["removed", "added"])
def test_corrupted_key_fails(change, static_out):
    """One edge removed or one wrong edge added must be caught, or the checker is useless."""
    edges = static_out[0]
    if change == "removed":
        victim = ("src/main/java/shop/Pricing.java::Pricing.subtotal",
                  "src/main/java/shop/Pricing.java::Pricing.lineTotal")
        corrupted = [e for e in edges if (plain(e["from"]), plain(e["to"])) != victim]
    else:
        corrupted = edges + [{"from": "src/main/java/shop/Report.java::Report.apply(double)",
                              "to": "src/main/java/shop/Util.java::Util.clamp(double)",
                              "kinds": ["call"]}]
    with pytest.raises(AssertionError):
        assert_matches(corrupted, CALLS)


def test_static_is_deterministic(repo_copy, static_out, tmp_path):
    run_static(repo_copy, tmp_path)
    for name in ("static.jsonl", "symbols.jsonl", "overrides.jsonl"):
        assert (tmp_path / name).read_bytes() == (static_out[1] / name).read_bytes()


LIB = """\
package t;

import java.util.List;
import java.util.function.Supplier;

public class Lib {
    static final int SEED = helper();
    final int size = count(List.of());

    static {
        helper();
    }

    public Lib() {
        this(1);
    }

    public Lib(int n) {
        helper();
    }

    public static int helper() {
        return 1;
    }

    public static int count(List<?> items) {
        return items.size();
    }

    public static int over(int a) {
        return helper();
    }

    public static int over(String... a) {
        return over(a.length);
    }

    public static <T> T pick(Supplier<T> s) {
        return s.get();
    }

    public class Inner {
        public int run() {
            return helper();
        }
    }

    public static class Nested extends Lib {
        public Nested() {
            super(2);
        }
    }
}
"""

SHAPE = """\
package t;

public interface Shape {
    double area();

    default double twice() {
        return area() * 2;
    }
}
"""

USE = """\
package t;

import static t.Lib.helper;

import java.util.List;

public class Use {
    enum Mode {
        FAST {
            @Override
            int speed() {
                return Lib.helper();
            }
        },
        SLOW;

        int speed() {
            return 0;
        }
    }

    record Point(int x, int y) {
        Point {
            Lib.helper();
        }
    }

    static int run(Shape shape, Lib lib) {
        shape.area();
        shape.twice();
        new Lib();
        new Lib.Nested();
        lib.new Inner().run();
        Runnable r = () -> helper();
        Object anon = new Object() {
            @Override
            public String toString() {
                return String.valueOf(Lib.over(1));
            }
        };
        List.of(1).forEach(Lib::over);
        new Point(1, 2);
        Lib.pick(Lib::new);
        Lib.<Integer>pick(() -> 3);
        class Local {
            int go() {
                return Lib.count(List.of());
            }
        }
        new Local().go();
        return Mode.FAST.speed();
    }
}
"""


def test_tricky_constructs(tmp_path):
    """Things the fixture doesn't have, one per rule in docs/truth-java.md."""
    root = tmp_path / "repo"
    (root / "src" / "main" / "java" / "t").mkdir(parents=True)
    shutil.copy(FIXTURE / "pom.xml", root / "pom.xml")
    for name, text in (("Lib", LIB), ("Shape", SHAPE), ("Use", USE)):
        (root / "src" / "main" / "java" / "t" / f"{name}.java").write_text(
            text, encoding="utf-8", newline="\n")
    edges = run_static(root, tmp_path / "out")
    got = {(e["from"].split("/t/")[1], e["to"].split("/t/")[1]): e["kinds"] for e in edges}
    lib, use, shape = "Lib.java::Lib", "Use.java::Use", "Shape.java::Shape"
    assert got == {
        (lib + ".<clinit>", lib + ".helper()"): ["call", "module"],      # field and static block
        (lib + ".<initializer>", lib + ".count(List)"): ["call", "module"],
        (lib + ".<init>()", lib + ".<init>(int)"): ["call"],              # this(1)
        (lib + ".<init>(int)", lib + ".helper()"): ["call"],
        (lib + ".over(int)", lib + ".helper()"): ["call"],
        (lib + ".over(String[])", lib + ".over(int)"): ["call"],          # overloads stay apart
        (lib + ".Inner.run()", lib + ".helper()"): ["call"],
        (lib + ".Nested.<init>()", lib + ".<init>(int)"): ["call"],       # super(2)
        (shape + ".twice()", shape + ".area()"): ["call"],
        (use + ".Mode.<clinit>", lib + ".helper()"): ["call", "module"],  # enum constant body
        (use + ".Point.<init>(int,int)", lib + ".helper()"): ["call"],    # compact constructor
        (use + ".run(Shape,Lib)", shape + ".area()"): ["call"],           # the declared method
        (use + ".run(Shape,Lib)", shape + ".twice()"): ["call"],
        (use + ".run(Shape,Lib)", lib): ["ctor", "reference"],            # new Lib(), Lib::new
        (use + ".run(Shape,Lib)", lib + ".Nested"): ["ctor"],
        (use + ".run(Shape,Lib)", lib + ".Inner"): ["ctor"],              # lib.new Inner()
        (use + ".run(Shape,Lib)", lib + ".Inner.run()"): ["call"],
        (use + ".run(Shape,Lib)", lib + ".helper()"): ["call"],           # in a lambda
        (use + ".run(Shape,Lib)", lib + ".over(int)"): ["call", "reference"],  # anonymous class, Lib::over
        (use + ".run(Shape,Lib)", use + ".Point"): ["ctor"],
        (use + ".run(Shape,Lib)", lib + ".pick(Supplier)"): ["call"],
        (use + ".run(Shape,Lib)", lib + ".count(List)"): ["call"],        # in a local class
        (use + ".run(Shape,Lib)", use + ".Mode.speed()"): ["call"],
    }
    symbols = {r["id"].split("/t/")[1] for r in pipeline.read_jsonl(tmp_path / "out" / "symbols.jsonl")}
    assert not any("Local" in s or "toString" in s for s in symbols), "folded code became a symbol"


def test_java_level_setting(tmp_path):
    """A repo with jdt_java_release gets its own settings file with that level; others share one."""
    assert java_static.maven_settings({"name": "x"}, tmp_path) == java_static.MAVEN_SETTINGS
    path = java_static.maven_settings({"name": "x", "jdt_java_release": "17"}, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "<maven.compiler.release>17</maven.compiler.release>" in text
    assert "<activeProfile>cgb-java-level</activeProfile>" in text
    assert "<localRepository>" in text  # still the shared repository
    settings = java_static.jdt_settings(path)
    assert settings["java"]["configuration"]["maven"]["userSettings"] == str(path)
    assert java_static.SETTINGS["java"]["configuration"]["maven"]["userSettings"] == str(java_static.MAVEN_SETTINGS)


def test_compile_errors_are_counted(tmp_path):
    """A file that does not compile is reported, so a broken import cannot pass as clean.
    The folder name has an "@", as every corpus clone's does: Python writes it as %40, JDT LS not."""
    root = tmp_path / "repo@abc123"
    (root / "src" / "main" / "java" / "b").mkdir(parents=True)
    shutil.copy(FIXTURE / "pom.xml", root / "pom.xml")
    (root / "src" / "main" / "java" / "b" / "Good.java").write_text(
        "package b;\n\npublic class Good {\n    static int one() {\n        return 1;\n    }\n\n"
        "    static int two() {\n        return one() + one();\n    }\n}\n", encoding="utf-8", newline="\n")
    (root / "src" / "main" / "java" / "b" / "Broken.java").write_text(
        "package b;\n\npublic class Broken {\n    static int three() {\n        return Missing.value();\n    }\n}\n",
        encoding="utf-8", newline="\n")
    run_static(root, tmp_path / "out")
    meta = json.loads((tmp_path / "out" / "meta_static.json").read_text(encoding="utf-8"))
    errors = meta["maven_import"]["compile_errors"]
    assert errors["files_reported_on"] == errors["files_listed"] == 2
    assert errors["files"] == 1 and "src/main/java/b/Broken.java" in errors["by_file"]

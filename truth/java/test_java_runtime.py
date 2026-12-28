"""Checks on the Java runtime truth, run before any real repo.

    D:\\cgb-data\\venvs\\fixture\\Scripts\\python.exe -m pytest truth/java/test_java_runtime.py

No Maven and no download: javac compiles each small project into target/, as Maven would, and
JUnit's own launcher runs the tests with the agent loaded. The JUnit jars come from D:\\cgb-data\\m2.
"""
import json
import os
import shutil
import subprocess

import pytest

import java_runtime
import java_static
import pipeline
from test_java_fixture import CALLS, EXPECTED, FIXTURE, LIB, SHAPE, USE, plain, under_fixture_conventions

JARS = [java_static.M2 / "repository" / path for path in (
    *(f"org/junit/jupiter/{n}/5.14.4/{n}-5.14.4.jar" for n in (
        "junit-jupiter-api", "junit-jupiter-engine", "junit-jupiter-params")),
    *(f"org/junit/platform/{n}/1.14.4/{n}-1.14.4.jar" for n in (
        "junit-platform-commons", "junit-platform-engine", "junit-platform-launcher")),
    "org/opentest4j/opentest4j/1.3.0/opentest4j-1.3.0.jar",
    "org/apiguardian/apiguardian-api/1.1.2/apiguardian-api-1.1.2.jar")]
if not all(j.exists() for j in JARS):
    pytest.skip("JUnit 5.14.4 is missing: run truth\\setup_envs.ps1 -Lang java", allow_module_level=True)

RUNNER = """\
import java.nio.file.*;
import java.util.*;
import org.junit.platform.launcher.core.*;
import org.junit.platform.launcher.listeners.*;
import static org.junit.platform.engine.discovery.DiscoverySelectors.selectClasspathRoots;

public class Runner {
    public static void main(String[] args) {
        SummaryGeneratingListener listener = new SummaryGeneratingListener();
        LauncherFactory.create().execute(LauncherDiscoveryRequestBuilder.request()
                .selectors(selectClasspathRoots(Set.of(Path.of(args[0])))).build(), listener);
        listener.getSummary().getFailures().forEach(f -> f.getException().printStackTrace());
        System.out.println("passed " + listener.getSummary().getTestsSucceededCount());
        System.exit(listener.getSummary().getTotalFailureCount() == 0 ? 0 : 1);
    }
}
"""


def javac(sources, target, classpath=(), *options):
    target.mkdir(parents=True, exist_ok=True)
    subprocess.run(["javac", "-g", "-d", str(target), "-cp", os.pathsep.join(map(str, classpath)),
                    *options, *map(str, sources)], check=True)


def traced(root, work, *command):
    """Run `java <command>` with the agent; the translated result."""
    raw = work / "raw"
    raw.mkdir(parents=True)
    jar = java_runtime.build_agent(work)
    done = subprocess.run(["java", *map(str, command)], capture_output=True, text=True,
                          env={**os.environ, "JAVA_TOOL_OPTIONS": java_runtime.agent_option(jar, root, raw)})
    assert done.returncode == 0, done.stdout + done.stderr
    listing = java_static.list_symbols(root, work / "listing.json")
    tests = {s["id"] for f in listing["files"].values() for s in f["symbols"] if s.get("test")}
    edges, covering, notes = java_runtime.translate(java_runtime.Raw(raw), java_runtime.Names(listing), tests)
    assert notes["not_matched"] == []
    return edges, {r["function"]: r["tests"] for r in covering}, notes


def run_junit(root, work, *options):
    classes, test_classes, runner = root / "target/classes", root / "target/test-classes", work / "runner"
    javac(sorted((root / "src/main/java").rglob("*.java")), classes, (), *options)
    javac(sorted((root / "src/test/java").rglob("*.java")), test_classes, [classes, *JARS], *options)
    work.mkdir(parents=True, exist_ok=True)
    (work / "Runner.java").write_text(RUNNER, encoding="utf-8")
    javac([work / "Runner.java"], runner, JARS)
    return traced(root, work, "-cp", os.pathsep.join(map(str, [classes, test_classes, runner, *JARS])),
                  "Runner", test_classes)


@pytest.fixture(scope="module")
def fixture_run(tmp_path_factory):
    root = tmp_path_factory.mktemp("fixture@1") / "java"  # an "@", as every corpus clone has
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns("target"))
    return run_junit(root, tmp_path_factory.mktemp("work"))


CHECKOUT = "src/main/java/shop/Checkout.java::Checkout.checkout"
DECLARED, REAL = (f"src/main/java/shop/{c}.java::{c}.apply" for c in ("Discount", "HalfOff"))


def test_runtime_equals_expected(fixture_run):
    """The same calls as the static key, except that dispatch shows the method that really ran."""
    assert under_fixture_conventions(fixture_run[0]) == (CALLS - {(CHECKOUT, DECLARED)}) | {(CHECKOUT, REAL)}


def test_tests_covering_equals_expected(fixture_run):
    want = {f: set(a["tests_covering"]) for f, a in EXPECTED["answers"].items() if f not in EXPECTED["tests"]}
    want[REAL], want[DECLARED] = want[DECLARED], set()
    got = {plain(f): {plain(t) for t in tests} for f, tests in fixture_run[1].items()}
    assert {f: got.get(f, set()) for f in want} == want


def test_constructor_points_at_class(fixture_run):
    kinds = {(e["from"], e["to"]): e["kinds"] for e in fixture_run[0]}
    test = "src/test/java/shop/CheckoutTest.java::CheckoutTest.testCheckoutHalfOff()"
    assert kinds[test, "src/main/java/shop/HalfOff.java::HalfOff"] == ["ctor"]


EXTRA = """\
package t;

import java.util.Comparator;

public class Extra implements Comparator<String> {
    private static class Hidden {
        private Hidden() {
            Lib.helper();
        }
    }

    public int compare(String a, String b) { return Lib.helper(); } int same(int x) { return x; }

    public static void viaBridge(Comparator<String> c) {
        c.compare("a", "b");
    }

    public static Object derived() {
        return new Derived();
    }

    public static Object hidden() {
        return new Hidden();
    }

    public static void byName() throws Exception {
        Lib.class.getMethod("helper").invoke(null);
    }

    static final Object MADE =
            new Object() {
                Lib make() {
                    return
                            (Lib)
                                    new Lib(4);
                }
            }.make();

    private abstract static class Base {
        private Base(int n) {
        }
    }

    private static class Derived extends Base {
        private Derived() {
            super(5);
        }
    }

    public static Shape shape() {
        return new Shape() {
            public double area() {
                return Lib.helper();
            }
        };
    }

    public static Lib anonymous() {
        return new Lib(3) {
            { Lib.count(java.util.List.of()); }
        };
    }
}
"""

USE_TEST = """\
package t;

import org.junit.jupiter.api.*;

class UseTest {
    @BeforeEach
    void before() {
        Lib.count(java.util.List.of());
    }

    @Test
    void runs() {
        Shape square = () -> 4;
        Use.run(square, new Lib(1));
    }

    @Test
    void extras() throws Exception {
        Extra.viaBridge(new Extra());
        Extra.hidden();
        Extra.byName();
        Extra.anonymous();
        Extra.derived();
        Extra.shape().twice();
        Thread other = new Thread(() -> Lib.over("x"));
        other.start();
        other.join();
    }
}
"""


@pytest.mark.parametrize("options", [(), ("--release", "8")], ids=["newest", "release-8"])
def test_tricky_constructs(tmp_path, options):
    """One case per rule in docs/truth-java.md. Compiled for Java 8 too, as gson is: javac then
    adds hidden accessor methods, which must be looked through."""
    root = tmp_path / "repo"
    use = USE if not options else USE.replace(  # Java 8 has no records and no List.of
        "    record Point(int x, int y) {\n        Point {\n", "    static class Point {\n        Point(int x, int y) {\n")
    fix = (lambda t: t) if not options else (
        lambda t: t.replace("java.util.List.of()", "java.util.Arrays.asList()")
        .replace("List.of(", "java.util.Arrays.asList("))
    for folder, name, text in (("main", "Lib", LIB), ("main", "Shape", SHAPE), ("main", "Use", use),
                               ("main", "Extra", EXTRA), ("test", "UseTest", USE_TEST)):
        path = root / "src" / folder / "java" / "t" / f"{name}.java"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(fix(text), encoding="utf-8", newline="\n")
    edges, covering, notes = run_junit(root, tmp_path / "work", *options)
    got = {(e["from"].split("/t/")[1], e["to"].split("/t/")[1]): e["kinds"] for e in edges}
    lib, use, shape, extra, test = ("Lib.java::Lib", "Use.java::Use", "Shape.java::Shape", "Extra.java::Extra",
                                    "UseTest.java::UseTest")
    run = use + ".run(Shape,Lib)"
    assert got == {
        (lib + ".<clinit>", lib + ".helper()"): ["call", "module"],
        (lib + ".<initializer>", lib + ".count(List)"): ["call", "module"],
        (lib + ".<init>()", lib + ".<init>(int)"): ["call"],              # this(1)
        (lib + ".<init>(int)", lib + ".helper()"): ["call"],
        (lib + ".over(int)", lib + ".helper()"): ["call"],
        (lib + ".over(String[])", lib + ".over(int)"): ["call"],
        (lib + ".Inner.run()", lib + ".helper()"): ["call"],
        (lib + ".Nested.<init>()", lib + ".<init>(int)"): ["call"],       # super(2)
        # Shape.twice() calls area(), which is a lambda in the test: no named method runs
        (use + ".Mode.<clinit>", lib + ".helper()"): ["call", "module"],  # enum constant body
        (use + ".Point.<init>(int,int)", lib + ".helper()"): ["call"],
        (run, shape + ".twice()"): ["call"],
        (run, lib): ["ctor"],
        (run, lib + ".Nested"): ["ctor"],
        (run, lib + ".Inner"): ["ctor"],
        (run, lib + ".Inner.run()"): ["call"],
        # run() also makes a lambda that calls helper() and an object whose toString() calls over(int).
        # Neither ever runs, so the first has no edge and the second only the one from forEach.
        (run, lib + ".over(int)"): ["call", "via_external"],              # forEach(Lib::over)
        (run, use + ".Point"): ["ctor"],
        (run, lib + ".pick(Supplier)"): ["call"],
        (run, lib + ".count(List)"): ["call"],                            # in a local class
        (lib + ".pick(Supplier)", lib): ["ctor"],                         # Lib::new, run by s.get()
        (test + ".before()", lib + ".count(List)"): ["call"],
        (test + ".runs()", run): ["call"],
        (test + ".runs()", lib): ["ctor"],
        (test + ".extras()", extra): ["ctor"],
        (test + ".extras()", extra + ".viaBridge(Comparator)"): ["call"],
        (extra + ".viaBridge(Comparator)", extra + ".compare(String,String)"): ["call"],
        (extra + ".compare(String,String)", lib + ".helper()"): ["call"],  # two methods on one line
        (test + ".extras()", extra + ".hidden()"): ["call"],
        (extra + ".hidden()", extra + ".Hidden"): ["ctor"],               # private constructor
        (extra + ".Hidden.<init>()", lib + ".helper()"): ["call"],
        (test + ".extras()", extra + ".byName()"): ["call"],
        (extra + ".byName()", lib + ".helper()"): ["call", "via_external"],  # reflection
        (test + ".extras()", extra + ".anonymous()"): ["call"],
        (extra + ".anonymous()", lib): ["ctor"],                          # new Lib(3) { ... }
        (extra + ".anonymous()", lib + ".count(List)"): ["call"],
        (test + ".extras()", lib + ".over(String[])"): ["call"],          # on another thread
        (extra + ".<clinit>", lib): ["ctor", "module"],                   # a static field's anonymous class
        (test + ".extras()", extra + ".derived()"): ["call"],
        (extra + ".derived()", extra + ".Derived"): ["ctor"],
        (extra + ".Derived.<init>()", extra + ".Base.<init>(int)"): ["call"],  # super(5), both private
        (test + ".extras()", extra + ".shape()"): ["call"],
        (extra + ".shape()", "Shape.java::Shape"): ["ctor"],              # new Shape() { ... }
        (test + ".extras()", shape + ".twice()"): ["call"],
        (extra + ".shape()", lib + ".helper()"): ["call"],                # in the anonymous class
    }
    covering = {f.split("/t/")[1]: {t.rsplit(".", 1)[1] for t in tests} for f, tests in covering.items()}
    assert covering[lib + ".over(int)"] == {"runs()"}  # the other thread belongs to no test
    assert covering[lib + ".pick(Supplier)"] == {"runs()"}
    assert covering[extra + ".compare(String,String)"] == {"extras()"}
    assert test + ".before()" not in covering, "set-up code belongs to no test"
    assert notes["covered_outside_a_test"] > 0


def test_named_module(tmp_path):
    """gson is a named module: its classes must still be able to call the hook."""
    root = tmp_path / "repo"
    source = root / "src/main/java"
    (source / "m").mkdir(parents=True)
    (source / "module-info.java").write_text("module m { }\n", encoding="utf-8")
    (source / "m/Main.java").write_text(
        "package m;\n\npublic class Main {\n    public static void main(String[] a) {\n        go();\n    }\n\n"
        "    static void go() {\n    }\n}\n", encoding="utf-8")
    classes = root / "target/classes"
    javac(sorted(source.rglob("*.java")), classes)
    edges, _, _ = traced(root, tmp_path / "work", "-p", classes, "-m", "m/m.Main")
    main = "src/main/java/m/Main.java::Main"
    assert [(e["from"], e["to"]) for e in edges] == [(main + ".main(String[])", main + ".go()")]


def test_a_failure_in_the_agent_stops_the_run(tmp_path):
    (tmp_path / "raw-1.tsv").write_text("X\tt/Lib: broken\nEND\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="could not change 1 classes"):
        java_runtime.Raw(tmp_path)


def test_reports_are_read(tmp_path):
    (tmp_path / "TEST-a.xml").write_text(
        '<testsuite><testcase classname="A" name="x"/><testcase classname="A" name="p(I@1f2e3d)"/>'
        '<testcase classname="A" name="x"><failure/></testcase>'
        '<testcase classname="A" name="s"><skipped/></testcase></testsuite>', encoding="utf-8")
    assert java_runtime.outcomes(tmp_path) == {
        "A::x": "passed", "A::p(I@)": "passed", "A::x #2": "failed", "A::s": "skipped"}


def test_published_static_key_uses_the_same_ids():
    """A few real rows: parameter counts from compiled types and from the written ids agree."""
    for written, compiled in (("a::B.c()", "()V"), ("a::B.c(JsonWriter,T)", "(Lx/JsonWriter;Ljava/lang/Object;)V"),
                              ("a::B.c(int[],String)", "([ILjava/lang/String;)I")):
        assert java_runtime.parameters_written(written) == java_runtime.parameter_count(compiled)

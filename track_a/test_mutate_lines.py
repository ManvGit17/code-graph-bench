"""The TypeScript and Java mutant copies, on small made-up projects with the real servers."""
import json
import random
import shutil

import pytest

import invariance
import mutate_lines as m
import table
import truth

TYPESCRIPT = {
    "tsconfig.json": '{"compilerOptions": {"module": "esnext", "moduleResolution": "bundler", "strict": true, '
                     '"noEmit": true, "allowImportingTsExtensions": true}, "include": ["src", "test"]}',
    "src/math.ts": '''import { floor, type Shape } from './base.ts'
import * as all from './base.ts'

export const LIMIT = 3
const secret = 4
export type Pair = [number, number]

/** Twice. */
export function twice(x: number, s?: Shape): Pair {
  return [floor(x) * 2, LIMIT]
}

export const usesSecret = (x: number): number => x * secret
export const inner = (): number => all.floor(twice(1)[0])
function local(x: number): number { return x }
export const callsLocal = (): number => local(1)
export function named(): string { return 'quoted' }
export function quoted(): number { return 1 }
''',
    "src/base.ts": "export interface Shape { size: number }\nexport function floor(x: number): number { return x }\n",
    "src/index.ts": "export { twice, inner } from './math.ts'\n",
    "src/other.ts": "export function unrelated(): number { return 5 }\n",
    "test/use.test.ts": "import { twice } from '../src/index.ts'\nexport function go(): number { return twice(2)[0] }\n",
}


def project_at(root, language):
    return m.Project(language, root, m.list_symbols(language, root, root.parent / "listing.json"))


@pytest.fixture(scope="module")
def typescript(tmp_path_factory):
    root = tmp_path_factory.mktemp("ts") / "repo"
    for name, text in TYPESCRIPT.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        m.write(root / name, text)
    return project_at(root, "typescript")


def changed(project, change):
    return {rel: m.apply_edits(m.read(project.root / rel), edits) for rel, edits in change["edits"].items()}


def test_words_skip_comments_and_keep_strings():
    assert m.words("""call('kept', "http://x") // gone\n/* gone */ last""") == {"call", "kept", "http", "x", "last"}


def test_typescript_move_re_exports_and_takes_its_imports(typescript, tmp_path):
    plans = m.ts_moves(typescript, ["src/math.ts::twice", "src/math.ts::usesSecret", "src/math.ts::local"], tmp_path)
    assert "secret" in plans["src/math.ts::usesSecret"]
    change = plans["src/math.ts::twice"]
    assert change["new"] == "src/_moved_twice.ts::twice"
    created = change["create"]["src/_moved_twice.ts"]
    assert created.startswith("import { floor, type Shape } from './base.ts'\n"
                              "import { LIMIT, type Pair } from './math.ts'\n\n/** Twice. */\nexport function twice")
    old = changed(typescript, change)["src/math.ts"]
    # `inner` still calls it, so it is imported as well as exported again.
    assert "import { twice } from './_moved_twice.ts'\nexport { twice }\n" in old
    local = plans["src/math.ts::local"]
    assert "export function local" in local["create"]["src/_moved_local.ts"]
    assert "export { local }" not in changed(typescript, local)["src/math.ts"]


def test_typescript_rename_follows_re_exports_and_imports(typescript, tmp_path):
    server = m.Server("typescript", typescript.root, {}, tmp_path)
    try:
        change = m.plan_rename(typescript, server, "src/math.ts::twice", "rename-unique", 0, random.Random(1), set())
        hit = m.plan_rename(typescript, server, "src/math.ts::twice", "rename-collision", 0, random.Random(1), set())
    finally:
        server.close()
    assert change["new"] == "src/math.ts::twice_zq0"
    new = changed(typescript, change)
    assert "export { twice_zq0, inner }" in new["src/index.ts"] and "return twice_zq0(2)" in new["test/use.test.ts"]
    assert hit["new"] == "src/math.ts::unrelated"  # the only function in a file the rename does not touch


def test_a_name_in_a_string_is_refused(typescript):
    assert "string" in typescript.refusal("src/math.ts::quoted")


def test_a_moved_java_file_takes_its_members_along():
    change = {"old": "a/A.java::A.f(int)", "new": "a/moved/A.java::A.f(int)", "file": ["a/A.java", "a/moved/A.java"]}
    rename = invariance.renamer([change])
    assert rename("a/A.java::A.B.g()") == "a/moved/A.java::A.B.g()"
    assert rename("a/AB.java::A.f(int)") == "a/AB.java::A.f(int)"
    assert m.renamed("a/A.java::A.f(int,B.C)", "g") == "a/A.java::A.g(int,B.C)"


def test_the_untouched_key_is_carried_over():
    table.use_language("typescript")
    try:
        same = invariance.mapped_keys("zustand", lambda node: node)
    finally:
        table.use_language("python")
    loaded = truth.load("zustand", language="typescript", typescript_runtime=True)[1]
    for name, key in loaded.items():
        assert same[name].into == key.into and same[name].no_body == key.no_body
        assert same[name].implementations == key.implementations


def test_one_long_edit_becomes_one_edit_per_word():
    text = "a();\né b(); a();\n"
    assert m.word_edits(text, (0, 0, 1, 8, "z();\né b(); z")) == {(0, 0, 0, 1, "z"), (1, 7, 1, 8, "z")}
    windows = text.replace("\n", "\r\n")  # the server answers with \n all the same
    assert m.word_edits(windows, (0, 0, 1, 8, "z();\né b(); z")) == {(0, 0, 0, 1, "z"), (1, 7, 1, 8, "z")}
    assert m.word_edits(text, (0, 0, 0, 1, "x.y")) == {(0, 0, 0, 1, "x.y")}


JAVA_EXTRA = {
    "src/main/java/shop/Money.java": '''package shop;

public class Money {
    public int cents(int whole) { return whole * 100; }
    public int getPrice() { return 1; }
    @Override public String toString() { return "price"; }
}
''',
    "src/main/java/shop/Till.java": '''package shop;

public class Till extends Money {
    public int take() { return cents(2); }
}
''',
    "src/main/java/shop/Hidden.java": '''package shop;

public class Hidden {
    static int packagePrivate() { return 1; }
    public int use() { return packagePrivate(); }
}
''',
    "src/main/java/shop/Both.java": '''package shop;

class Both {
    int first(int n) { return n == 0 ? 0 : second(n - 1); }
    int second(int n) { return n == 0 ? 0 : first(n - 1); }
    int start() { return first(3) + second(3); }
}
''',
    "src/main/java/shop/Asks.java": "package shop;\n\nclass Asks {\n    int ask() { return Hidden.packagePrivate(); }\n}\n",
}


@pytest.fixture(scope="module")
def java(tmp_path_factory):
    root = tmp_path_factory.mktemp("java") / "repo"
    shutil.copytree(truth.PROJECT / "fixture" / "java", root, ignore=shutil.ignore_patterns("target"))
    for name, text in JAVA_EXTRA.items():
        m.write(root / name, text)
    server = m.Server("java", root, {}, root.parent / "work")
    yield project_at(root, "java"), server
    server.close()


def test_java_rename(java):
    project, server = java
    money, cents = "src/main/java/shop/Money.java", "src/main/java/shop/Money.java::Money.cents(int)"
    change = m.plan_rename(project, server, cents, "rename-unique", 0, random.Random(1), set())
    assert change["new"] == f"{money}::Money.cents_zq0(int)"
    assert "return cents_zq0(2)" in changed(project, change)["src/main/java/shop/Till.java"]
    both = "src/main/java/shop/Both.java"
    first, second = (m.plan_rename(project, server, f"{both}::Both.{name}(int)", "rename-unique", number,
                                   random.Random(1), set())["edits"][both]
                     for number, name in enumerate(("first", "second"), 1))
    m.check_apart(both, first | second)
    text = m.apply_edits(m.read(project.root / both), first | second)
    assert text.count("first_zq1(") == 3 and text.count("second_zq2(") == 3 and text.count("first(") == 0
    with pytest.raises(SystemExit):
        m.check_apart(both, [(1, 0, 3, 0, "x"), (2, 0, 2, 1, "y")])
    assert "library" in project.refusal(f"{money}::Money.toString()")
    assert "bean" in project.refusal(f"{money}::Money.getPrice()")
    # `take` is unrelated by name, but its class extends Money: the rename would override it.
    names = {m.donor_for(project, cents, {}, random.Random(n), set()) for n in range(60)}
    assert "take" not in names and "use" in names


def test_java_move_keeps_only_what_compiles(java):
    project, server = java
    copies = m.Copies("java", {"name": "small"}, project.root, project.root.parent, project.root.parent)
    copies.path = lambda _: project.root  # test the server's own copy
    symbols = ["src/main/java/shop/Money.java::Money.cents(int)", "src/main/java/shop/Hidden.java::Hidden.use()"]
    changes, refused, broke = m.java_moves(server, project.root, symbols, random.Random(1), lambda: copies.tests(""))
    assert [c["new"] for c in changes] == ["src/main/java/shop/moved/Money.java::Money.cents(int)"]
    assert refused == {"the project does not compile after the move": 1} and not broke
    assert "import shop.moved.Money;" in m.read(project.root / "src/main/java/shop/Till.java")
    assert m.read(project.root / "src/main/java/shop/moved/Money.java").startswith("package shop.moved;")
    assert m.read(project.root / "src/main/java/shop/Hidden.java") == JAVA_EXTRA["src/main/java/shop/Hidden.java"]
    listing = m.list_symbols("java", project.root, project.root.parent / "after.json")
    assert json.dumps(m.queries("small", listing, changes)[0]["qualname"]) == '"Money.cents"'


def test_one_project_from_start_to_finish(tmp_path, monkeypatch):
    """Copies, tests, records and the check of the key, on the Java fixture under git."""
    clone = tmp_path / "clone"
    shutil.copytree(truth.PROJECT / "fixture" / "java", clone, ignore=shutil.ignore_patterns("target"))
    m.write(clone / "src/main/java/shop/Money.java", JAVA_EXTRA["src/main/java/shop/Money.java"])
    m.write(clone / "src/main/java/shop/Till.java", JAVA_EXTRA["src/main/java/shop/Till.java"])
    for command in (["init", "-q"], ["add", "."]):
        m.subprocess.run(["git", "-C", str(clone), *command], check=True, capture_output=True)
    repo = {"name": "small", "commit": "none"}
    copies = m.Copies("java", repo, clone, tmp_path / "mutants", tmp_path / "work")
    records = {mutation: tmp_path / f"{mutation}.json" for mutation in m.MUTATIONS}
    cents = "src/main/java/shop/Money.java::Money.cents(int)"
    monkeypatch.setattr(m, "copies_of", lambda _: copies)
    monkeypatch.setattr(m, "records_of", lambda _: records)
    monkeypatch.setattr(m, "candidates", lambda *_: [cents])
    monkeypatch.setattr(m, "MINIMUM", 1)
    m.run_one(repo, force=False)
    found = {mutation: json.loads(m.read(path)) for mutation, path in records.items()}
    assert all(r["kept"] and r["tests_mutant"] == r["tests_original"] for r in found.values())
    assert found["move"]["queries"][0]["symbol"] == "src/main/java/shop/moved/Money.java::Money.cents(int)"
    assert found["rename-unique"]["queries"][0]["name"] == "cents_zq0"
    status = m.subprocess.run(["git", "-C", str(copies.path("move")), "status", "--short"], capture_output=True,
                              text=True, check=True).stdout
    assert "A  src/main/java/shop/moved/Money.java" in status and "src/main/java/shop/Money.java" not in status
    # The untouched key, carried over, is the key of the changed copy.
    data = tmp_path / "data" / "java" / "small"
    m.java_static.extract(copies.root("original"), tmp_path / "key", repo, tmp_path / "key" / "work")
    data.mkdir(parents=True)
    (data / "static.jsonl.gz").write_bytes(m.run.gzip.compress((tmp_path / "key" / "static.jsonl").read_bytes()))
    monkeypatch.setattr(truth, "data_dir", lambda language: tmp_path / "data" / language)
    for mutation in ("move", "rename-collision"):
        m.check_key("small", mutation)
        check = json.loads(m.read(records[mutation]))["key_check"]
        assert check["edges"] > 5 and not check["only_mapped"] and not check["only_extracted_again"]


def test_a_mutant_made_again_is_asked_again(tmp_path, monkeypatch):
    out, queries = tmp_path / "cell", [{"query_id": "small-00", "symbol": "a"}]
    monkeypatch.setattr(m.run, "queries_for", lambda _: queries)
    m.run.restart_if_changed("small__move", out)
    (out / "raw").mkdir()
    m.write(out / "raw" / "small-00.callers.json.gz", "old answer")
    m.run.restart_if_changed("small__move", out)
    assert (out / "raw").exists()  # unchanged: a stopped run continues
    queries[0]["symbol"] = "b"
    m.run.restart_if_changed("small__move", out)
    assert not (out / "raw").exists()


def test_a_folder_that_fails_without_changes_stops_at_once(tmp_path, monkeypatch):
    class Copies:
        language, repo, work, baseline, built = "typescript", {"name": "small"}, tmp_path, {"passed": 2}, []

        def path(self, mutation):
            return tmp_path / mutation

        def build(self, mutation, changes, packages=True):
            self.built.append(len(changes))

        def tests(self, mutation):
            return {"passed": 1}

    monkeypatch.setattr(m, "ts_moves", lambda *_: {n: {"old": n, "new": n, "edits": {}} for n in "abcd"})
    with pytest.raises(SystemExit, match="without any change"):
        m.make(Copies(), "move", None, list("abcd"))
    assert Copies.built == [4, 0]

"""Maven dependencies for each Java repo, fetched once into D:\\cgb-data\\m2 (never ~/.m2), so
JDT LS can import the project offline and the static key never depends on the network.

    truth\\setup_envs.ps1 -Lang java [-Repo fixture|<name>|all]

`fixture` is the project's own fixture/java (JUnit and Maven's plugins), needed by
truth/java/test_java_fixture.py. It is copied out first, so nothing is written into the project.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "shared"))

import pipeline  # noqa: E402
import java_static  # noqa: E402

MAVEN_VERSION = "3.9.16"
MAVEN = pipeline.DATA / "tools" / "maven" / MAVEN_VERSION / f"apache-maven-{MAVEN_VERSION}" / "bin" / "mvn.cmd"
FIXTURE = {"name": "fixture", "commit": "-", "root": ""}


SETTINGS_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<!-- Written by truth/java/java_envs.py: every dependency goes under D:\\cgb-data\\m2. -->
<settings xmlns="http://maven.apache.org/SETTINGS/1.2.0">
  <localRepository>{repository}</localRepository>
  <interactiveMode>false</interactiveMode>
</settings>
"""


def write_settings():
    """Maven and JDT LS both read this file, so neither falls back to ~/.m2."""
    text = SETTINGS_XML.format(repository=java_static.M2 / "repository")
    path = java_static.MAVEN_SETTINGS
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def maven(*args, cwd):
    command = [str(MAVEN), "-B", "-s", str(java_static.MAVEN_SETTINGS), *args]
    print(" ".join(command[1:]), flush=True)
    subprocess.run(command, cwd=cwd, check=True, env={**os.environ, "MAVEN_OPTS": "-Xmx1g"})
    return command[1:]


def run_one(repo, force):
    key = "fixture" if repo is FIXTURE else pipeline.repo_key(repo)
    done = pipeline.DATA / "envs" / "java" / f"{key}.json"  # written last
    if done.exists() and not force:
        print("already done (use -Force to redo)")
        return
    done.unlink(missing_ok=True)
    write_settings()
    if repo is FIXTURE:
        root = pipeline.DATA / "work" / "envs-java-fixture"
        shutil.rmtree(root, ignore_errors=True)
        shutil.copytree(pipeline.PROJECT / "fixture" / "java", root)
    else:
        root = java_static.source_root(repo)
        if not (pipeline.clone_dir("java", repo) / ".git").exists():
            raise SystemExit(f"not cloned yet: {pipeline.clone_dir('java', repo)}")
    before = sum(1 for _ in (java_static.M2 / "repository").rglob("*.jar"))
    command = maven("dependency:go-offline", cwd=root)
    # go-offline misses what a plugin loads itself, such as the compiler's annotation processors
    # (gson's Error Prone), and JDT LS's offline import then fails for that project. A compile
    # fetches them. Its output goes to target/ inside the clone, which nothing else reads.
    compiled = subprocess.run([str(MAVEN), "-B", "-q", "-s", str(java_static.MAVEN_SETTINGS),
                               "-DskipTests", "test-compile"], cwd=root,
                              env={**os.environ, "MAVEN_OPTS": "-Xmx1g"}).returncode
    print(f"test-compile exit {compiled} (only its downloads matter here)", flush=True)
    after = sum(1 for _ in (java_static.M2 / "repository").rglob("*.jar"))
    version = subprocess.run([str(MAVEN), "--version"], capture_output=True, text=True,
                             check=True).stdout.splitlines()[0]
    pipeline.write_json(done, {"maven": version, "command": command, "root": str(root),
                               "test_compile_exit": compiled,
                               "jars_in_m2_before": before, "jars_in_m2_after": after,
                               "finished": pipeline.now()})
    print(f"{version}: {after - before} new jars in {java_static.M2 / 'repository'}")


if __name__ == "__main__":
    pipeline.drive(Path(__file__).resolve(), "envs-java", run_one,
                   {"fixture": FIXTURE, **pipeline.load_corpus("java")})

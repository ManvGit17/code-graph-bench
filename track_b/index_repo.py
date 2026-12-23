"""HEAVY, the user starts it: copy one repository and index it with each of the seven tools.

    python track_b/index_repo.py <repo> [tool ...]

One tool at a time (16 GB shared). Uses the Track A adapters' index commands, so a tool is
indexed exactly as in Track A, but on the shared copy and in its Track B home folder. A tool
that fails is reported and the rest go on. Serena is indexed here with the repository's
language; its first TypeScript run may download a language server (it did in Phase 0).
"""
import shutil
import sys
import time

import servers  # first: it puts the adapters folder on the path
import base  # noqa: E402
from registry import ADAPTERS  # noqa: E402


def make_copy(repo):
    from track_b_paths import corpus_clone
    target = servers.copy_of(repo)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(corpus_clone(repo), target, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    return target


def index(tool, repo, language):
    root = servers.copy_of(repo)
    work = servers.BASE / "work" / tool / repo
    work.mkdir(parents=True, exist_ok=True)
    env = servers.env_for(tool)
    if tool == "serena":
        base.run([servers.serena.EXE, "project", "create", root, "--language", language, "--index"],
                 env, root, work / "index.log")
        return
    adapter = ADAPTERS[tool](root, work, env, language)
    try:
        adapter.index()
    finally:
        adapter.close()


def main():
    repo, tools = sys.argv[1], sys.argv[2:] or list(servers.SERVERS)
    language = servers.LANGUAGE_OF[repo]
    print(f"copying {repo} ...")
    make_copy(repo)
    for tool in tools:
        started = time.monotonic()
        try:
            index(tool, repo, language)
            print(f"{tool}: indexed in {time.monotonic() - started:.0f} s")
        except Exception as error:  # report and go on: the table says which arms had no index
            print(f"{tool}: FAILED after {time.monotonic() - started:.0f} s: {error}")


if __name__ == "__main__":
    main()

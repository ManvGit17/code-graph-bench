"""node_modules for each TypeScript repo, from its lockfile, with install scripts off.

The clones and the package caches are all under D:\\cgb-data, never inside the project."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "shared"))

import pipeline  # noqa: E402

BUN = pipeline.DATA / "tools" / "bun" / "1.2.20" / "package" / "bin" / "bun.exe"
CACHE = pipeline.DATA / "cache"


def install_command(manager):
    if manager == "pnpm":
        return [shutil.which("pnpm"), "install", "--frozen-lockfile", "--ignore-scripts",
                "--store-dir", str(CACHE / "pnpm")]
    return [str(BUN), "install", "--frozen-lockfile", "--ignore-scripts"]


def run_one(repo, force):
    root = pipeline.clone_dir("typescript", repo)
    done = pipeline.DATA / "envs" / "typescript" / f"{pipeline.repo_key(repo)}.json"  # written last
    if done.exists() and not force:
        print("already done (use -Force to redo)")
        return
    manager = repo["package_manager"]
    if manager == "bun" and not BUN.exists():
        print(f"SKIPPED: {repo['name']} needs bun, which is not installed ({BUN})")
        return
    done.unlink(missing_ok=True)
    command = install_command(manager)
    env = {**os.environ,
           "pnpm_config_pm_on_fail": "ignore",  # use the pinned pnpm, don't download the repo's
           "BUN_INSTALL_CACHE_DIR": str(CACHE / "bun")}
    subprocess.run(command, cwd=root, env=env, check=True)
    version = subprocess.run([command[0], "--version"], env=env, cwd=pipeline.DATA,
                             capture_output=True, text=True, check=True).stdout.strip()
    pipeline.write_json(done, {"package_manager": manager, "version": version,
                               "command": command[1:], "finished": pipeline.now()})
    print(f"installed with {manager} {version}")


if __name__ == "__main__":
    pipeline.drive(Path(__file__).resolve(), "envs-typescript", run_one,
                   pipeline.load_corpus("typescript"))

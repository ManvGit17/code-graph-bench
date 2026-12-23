"""One virtual environment per repo, with the repo installed (editable) and its test tools."""
import os
import subprocess
from pathlib import Path

import common


def run_one(repo, force):
    key = common.repo_key(repo)
    venv = common.VENV_DIR / key
    freeze = common.VENV_DIR / f"{key}.freeze.txt"  # written last: marks the env as finished
    if freeze.exists() and not force:
        print("already done (use -Force to redo)")
        return
    env = {**os.environ,
           "UV_CACHE_DIR": str(common.DATA / "cache" / "uv"),
           "UV_PYTHON_INSTALL_DIR": str(common.DATA / "tools" / "python")}
    freeze.unlink(missing_ok=True)
    python = str(common.venv_python(venv))
    subprocess.run(["uv", "venv", "--clear", "-p", repo["python"], str(venv)], check=True, env=env)
    subprocess.run(["uv", "pip", "install", "-p", python, *repo["install"]],
                   cwd=common.clone_dir(repo), check=True, env=env)
    frozen = subprocess.run(["uv", "pip", "freeze", "-p", python], check=True, env=env,
                            capture_output=True, text=True).stdout
    freeze.write_text(frozen, encoding="utf-8")
    print(f"{len(frozen.splitlines())} packages, list in {freeze}")


if __name__ == "__main__":
    common.drive(Path(__file__).resolve(), "envs", run_one)

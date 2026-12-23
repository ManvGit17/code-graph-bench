"""Clone the pinned corpus repos into D:\\cgb-data\\corpus and check each HEAD equals its pin."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "truth" / "shared"))
import pipeline  # noqa: E402

GIT_OPTIONS = ["-c", "core.longpaths=true", "-c", "core.autocrlf=false"]


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, stdout=subprocess.PIPE,
                          text=True).stdout.strip()


LANGUAGE = os.environ.get("CGB_LANG", "python")


def run_one(repo, force):
    target = pipeline.clone_dir(LANGUAGE, repo)
    if not (target / ".git").exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        git("clone", *GIT_OPTIONS, "--no-checkout", repo["url"], str(target))
        git("checkout", "--detach", repo["commit"], cwd=target)
    elif force:
        git("checkout", "--force", "--detach", repo["commit"], cwd=target)
    head = git("rev-parse", "HEAD", cwd=target)
    if head != repo["commit"]:
        raise SystemExit(f"HEAD is {head}, pin is {repo['commit']}")
    print(f"HEAD == pin: {head} at {target}")


if __name__ == "__main__":
    pipeline.drive(Path(__file__).resolve(), f"fetch-{LANGUAGE}", run_one,
                   pipeline.load_corpus(LANGUAGE))

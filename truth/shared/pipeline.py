"""Parts of the truth pipeline that do not depend on the language: files, run metadata and
the command line of the heavy steps."""
import argparse
import csv
import ctypes
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("CGB", "D:/cgb-data"))


# --- corpus ---------------------------------------------------------------

def load_corpus(language):
    with open(PROJECT / "corpus" / f"{language}.toml", "rb") as f:
        return {r["name"]: r for r in tomllib.load(f)["repo"]}


def repo_key(repo):
    return f"{repo['name']}@{repo['commit'][:12]}"


def clone_dir(language, repo):
    return DATA / "corpus" / language / repo_key(repo)


# --- files and hashes -------------------------------------------------------

def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)
    path.write_bytes(text.encode("utf-8"))


def read_jsonl(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"))


# --- run metadata -----------------------------------------------------------

class _IoCounters(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in "abcdef"]


class _BasicLimits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("Basic", _BasicLimits), ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class MemoryMeter:
    """Peak committed memory of this process and every child it starts (a Windows job object)."""

    def __init__(self):
        self.job = None
        if os.name != "nt":
            return
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
        job = k32.CreateJobObjectW(None, None)
        if job and k32.AssignProcessToJobObject(job, k32.GetCurrentProcess()):
            self.k32, self.job = k32, job

    def peak_mb(self):
        if not self.job:
            return None
        info = _ExtendedLimits()
        ok = self.k32.QueryInformationJobObject(
            self.job, 9, ctypes.byref(info), ctypes.sizeof(info), None)
        return round(info.PeakJobMemoryUsed / 2**20) if ok else None


def busiest_processes(top=10):
    """What else was running: the largest processes by memory."""
    if os.name != "nt":
        return []
    out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True,
                         text=True, errors="replace").stdout
    totals = {}
    for row in csv.reader(io.StringIO(out)):
        if len(row) == 5:
            digits = "".join(c for c in row[4] if c.isdigit())
            totals[row[0]] = totals.get(row[0], 0) + int(digits or 0) // 1024
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])[:top]
    return [{"name": n, "mb": mb} for n, mb in ranked]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- command line shared by the heavy steps ---------------------------------

def publish(language, name, files):
    """Gzipped copies inside the project (decision 3 of the Phase 1 plan: under 20 MB)."""
    target = PROJECT / "truth" / "data" / language / name
    target.mkdir(parents=True, exist_ok=True)
    for path in files:
        data = path.read_bytes()
        if path.name.startswith("meta"):  # the process list stays on this machine
            meta = json.loads(data)
            meta.pop("other_processes", None)
            data = (json.dumps(meta, indent=2, sort_keys=True) + "\n").encode()
        (target / (path.name + ".gz")).write_bytes(gzip.compress(data, mtime=0))
    total = sum(p.stat().st_size for p in target.parents[1].rglob("*.gz"))
    if total > 20 * 2**20:
        print(f"WARNING: truth/data is {total / 2**20:.1f} MB, over the 20 MB limit")


def drive(script, step, run_one, corpus):
    """`--repo <name|all> --max-jobs N --force`. Each repo runs in its own process,
    logs to D:\\cgb-data\\logs, and is skipped if it already finished."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default="all")
    parser.add_argument("--max-jobs", type=int, default=1)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--one", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.one:
        run_one(corpus[args.one], args.force)
        return
    names = list(corpus) if args.repo == "all" else args.repo.split(",")
    unknown = [n for n in names if n not in corpus]
    if unknown:
        parser.error(f"unknown repo {unknown}; choose from {list(corpus)}")
    logs = DATA / "logs"
    logs.mkdir(parents=True, exist_ok=True)

    def start(name):
        log = logs / f"{step}-{name}.log"
        command = [sys.executable, str(script), "--one", name] + (["--force"] if args.force else [])
        print(f"[{step}] {name} ... (log: {log})", flush=True)
        with open(log, "w", encoding="utf-8") as out:
            code = subprocess.run(command, stdout=out, stderr=subprocess.STDOUT,
                                  env={**os.environ, "PYTHONUTF8": "1"}).returncode
        tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-4:]
        print(f"[{step}] {name}: {'done' if code == 0 else f'FAILED ({code})'}")
        print("\n".join("    " + line for line in tail), flush=True)
        return code

    meter, clock = MemoryMeter(), time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, args.max_jobs)) as pool:
        codes = list(pool.map(start, names))
    print(f"[{step}] wall time {time.monotonic() - clock:.0f}s, peak memory {meter.peak_mb()} MB")
    sys.exit(1 if any(codes) else 0)

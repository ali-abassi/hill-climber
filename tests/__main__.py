"""Run each test in its own process, several at once: `python3 -m tests [name filter]`.

`python3 -m unittest discover -s tests -t .` still runs the same tests one by one.
"""
import os
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_ids(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from test_ids(item)
        else:
            yield item.id()


def run(test_id):
    started = time.monotonic()
    result = subprocess.run([sys.executable, "-m", "unittest", test_id], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return test_id, result.returncode, time.monotonic() - started, result.stdout


def skip_git_launcher():
    """macOS's /usr/bin/git only finds the real Git and starts it, which adds up over
    thousands of calls. Put the folder that holds that same Git first on PATH."""
    folder = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
    if (Path(folder) / "git").exists():
        os.environ["PATH"] = folder + os.pathsep + os.environ["PATH"]


def main():
    wanted = sys.argv[1] if len(sys.argv) > 1 else ""
    ids = [i for i in test_ids(unittest.defaultTestLoader.discover("tests", top_level_dir=".")) if wanted in i]
    if not ids:
        sys.exit(f"no tests match {wanted!r}")
    skip_git_launcher()
    started, failed = time.monotonic(), []
    # Tests mostly wait on git and disk syncs, so one worker per core is safe.
    with ThreadPoolExecutor(int(os.environ.get("HEAVY_WORKERS") or os.cpu_count() or 2)) as pool:
        for done in as_completed([pool.submit(run, i) for i in ids]):
            test_id, code, seconds, output = done.result()
            print(f"{'ok  ' if code == 0 else 'FAIL'} {seconds:5.1f}s {test_id}", flush=True)
            if code:
                failed.append(test_id)
                print(output, flush=True)
    print(f"\n{len(ids) - len(failed)} of {len(ids)} tests passed in {time.monotonic() - started:.1f}s")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    os.chdir(ROOT)
    main()

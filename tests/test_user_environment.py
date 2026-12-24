"""Runs the real CLI under conditions a user's own machine creates: personal Git
configuration, large repositories, spaces in paths, signals and a fresh clone."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.test_hill_climber import CLI, EVALUATOR, FAKE_SDK, ROOT, git


def alive(pid: int) -> bool:
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], text=True, capture_output=True, check=False).stdout.strip()
    return bool(state) and not state.startswith("Z")


class UserEnvironmentTests(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.repo = self.root / "source"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        (self.repo / "solution.txt").write_text("0\n", encoding="utf-8")
        self.commit()
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        (fake_bin / "codex").write_text("#!/bin/sh\necho 'Logged in using ChatGPT'\n", encoding="utf-8")
        (fake_bin / "codex").chmod(0o755)
        self.env = {**os.environ, "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
                    "HILL_CLIMBER_CODEX_MODULE": str(FAKE_SDK), "HILL_CLIMBER_FAKE_SCENARIO": "easy"}

    def commit(self) -> None:
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "baseline")

    def command(self, out: Path, evaluator: str | None = None, cli: Path = CLI) -> list[str]:
        grade = lambda phase: evaluator or shlex.join([sys.executable, str(EVALUATOR), "easy", phase])
        return [sys.executable, str(cli), "run", "--workspace", str(self.repo), "--task", "Improve the score",
                "--mutable", "solution.txt", "--candidates", "1", "--out", str(out),
                "--eval", grade("development"), "--holdout-eval", grade("holdout")]

    def climb(self, *extra: str, out: Path | None = None, **kwargs) -> subprocess.CompletedProcess[str]:
        return subprocess.run([*self.command(out or self.root / "experiment", **kwargs), *extra],
                              env=self.env, text=True, capture_output=True, timeout=90, check=False)

    def test_personal_git_configuration_cannot_break_a_promoted_patch(self) -> None:
        settings = {"diff.noprefix": "true", "diff.mnemonicPrefix": "true", "diff.external": "/usr/bin/true",
                    "color.diff": "always", "diff.context": "0"}
        for index, (key, value) in enumerate(settings.items()):
            with self.subTest(setting=key):
                config = self.root / f"gitconfig-{index}"
                git(self.repo, "config", "-f", str(config), key, value)
                self.env["GIT_CONFIG_GLOBAL"] = str(config)
                result = self.climb("--json", out=self.root / f"experiment-{index}")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue(json.loads(result.stdout)["result"]["applied"])
                self.assertEqual((self.repo / "solution.txt").read_text(), "1\n")
                git(self.repo, "checkout", "-q", "--", ".")

    def test_repository_with_a_large_file_listing_can_be_climbed(self) -> None:
        data = self.repo / "data"
        data.mkdir()
        for index in range(12000):
            (data / f"{'x' * 180}{index:05d}").touch()
        self.commit()
        result = self.climb("--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_printed_next_command_survives_a_path_with_spaces(self) -> None:
        out = self.root / "my experiment"
        for evaluator, stream in ((None, "stdout"), ("false", "stderr")):
            with self.subTest(stream=stream):
                target = out if evaluator is None else self.root / "my failed experiment"
                result = self.climb("--no-apply", out=target, evaluator=evaluator)
                line = next(row for row in getattr(result, stream).splitlines() if row.lower().startswith("next "))
                self.assertIn(str(target), shlex.split(line))

    def interrupted(self, send) -> tuple[int, str, dict, bool, bool]:
        evaluator = self.root / "slow evaluator.py"
        marker = self.root / "evaluator.pid"
        evaluator.write_text(
            "import os, pathlib, signal, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            f"pathlib.Path({str(marker)!r}).write_text(str(os.getpid()))\n"
            "time.sleep(60)\n", encoding="utf-8")
        experiment = self.root / "experiment"
        process = subprocess.Popen(self.command(experiment, shlex.join([sys.executable, str(evaluator)])),
                                   env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   start_new_session=True)
        pids = [process.pid]
        try:
            deadline = time.monotonic() + 30
            while not (marker.is_file() and marker.read_text()):
                self.assertLess(time.monotonic(), deadline, "evaluator never started")
                time.sleep(0.05)
            pids.append(int(marker.read_text()))
            pids.append(json.loads((experiment / "run.lock").read_text())["pid"])
            send(process.pid)
            _, stderr = process.communicate(timeout=20)
            time.sleep(0.2)
            state = json.loads((experiment / "state.json").read_text())
            return process.returncode, stderr, state, (experiment / "run.lock").exists(), alive(pids[1])
        finally:
            for pid in pids:
                if alive(pid):
                    os.kill(pid, signal.SIGKILL)

    def test_ctrl_c_checkpoints_and_leaves_no_evaluator_running(self) -> None:
        # A terminal delivers Ctrl-C to the whole foreground process group.
        code, stderr, state, locked, orphan = self.interrupted(lambda pid: os.killpg(pid, signal.SIGINT))
        self.assertEqual((state["status"], locked, orphan), ("interrupted", False, False), stderr)
        self.assertEqual(code, 130)
        self.assertIn("hill-climber resume", stderr)

    def test_terminating_the_cli_stops_the_controller_too(self) -> None:
        _, stderr, state, locked, orphan = self.interrupted(lambda pid: os.kill(pid, signal.SIGTERM))
        self.assertEqual((state["status"], locked, orphan), ("interrupted", False, False), stderr)

    def test_running_before_npm_ci_names_the_missing_step(self) -> None:
        checkout = self.root / "fresh clone"
        for folder in ("bin", "scripts"):
            shutil.copytree(ROOT / folder, checkout / folder)
        result = self.climb("--json", cli=checkout / "bin" / "hill-climber")
        self.assertEqual(result.returncode, 2)
        self.assertIn("npm ci", json.loads(result.stdout)["next_action"])
        self.assertNotIn("node:internal", result.stderr)


if __name__ == "__main__":
    unittest.main()

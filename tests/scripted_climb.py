"""Run the real CLI on a throwaway repository with edits written down by the test."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin" / "hill-climber"
FIXTURES = ROOT / "tests" / "fixtures"
# Scores the number in solution.txt.
SCORE = 'import json\nprint(json.dumps({"score": int(open("solution.txt").read()), "gates": {"tests": True}}))\n'


class ScriptedClimb(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / "source"
        self.experiment = self.root / "experiment"
        codex = self.root / "bin" / "codex"
        codex.parent.mkdir()
        codex.write_text("#!/bin/sh\necho 'Logged in using ChatGPT'\n")
        codex.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{codex.parent}{os.pathsep}{os.environ['PATH']}",
                    "HILL_CLIMBER_CODEX_MODULE": str(FIXTURES / "scripted_codex_sdk.mjs")}

    def commit(self, files: dict[str, str | bytes]) -> None:
        for name, content in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode())
        for arguments in (["init", "-q"], ["add", "-A"],
                          ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "baseline"]):
            subprocess.run(["git", *arguments], cwd=self.repo, check=True, capture_output=True)

    def script(self, name: str, source: str) -> list[str]:
        """Save an evaluator outside the repository and return its command."""
        path = self.root / name
        path.write_text(source)
        return [sys.executable, str(path)]

    def cli(self, *arguments: str, **env: str) -> tuple[subprocess.CompletedProcess[str], dict]:
        run = subprocess.run([sys.executable, str(CLI), *arguments, "--json"], cwd=self.root, text=True,
                             capture_output=True, timeout=90, env={**self.env, **env})
        return run, json.loads(run.stdout) if run.stdout else {}

    def climb(self, edits: dict, evaluate: list[str], holdout: list[str], mutable: list[str], *options: str, **env: str):
        self.env["HILL_CLIMBER_FAKE_EDITS"] = json.dumps(edits)
        candidates = max(int(name.split("c")[1]) for name in edits)
        return self.cli("run", "--workspace", str(self.repo), "--task", "Improve the score",
                        "--eval", shlex.join(evaluate), "--holdout-eval", shlex.join(holdout),
                        *(f"--mutable={pattern}" for pattern in mutable), "--candidates", str(candidates),
                        "--out", str(self.experiment), *options, **env)

    def events(self, *types: str) -> list[dict]:
        lines = (self.experiment / "events.jsonl").read_text().splitlines()
        return [event for event in map(json.loads, lines) if not types or event["type"] in types]

    def decisions(self) -> dict[str, str]:
        return {event["payload"]["candidate_id"]: event["payload"].get("reason") or event["payload"].get("error")
                for event in self.events("candidate_kept", "candidate_rejected", "candidate_invalid")}

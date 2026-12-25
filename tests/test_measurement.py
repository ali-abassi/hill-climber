"""What counts as a gain, and is the thing that was graded the thing that is applied?"""
from __future__ import annotations

import base64
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


class MeasurementTests(unittest.TestCase):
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

    def commit(self, files: dict[str, str | bytes]) -> None:
        for name, content in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode())
        for arguments in (["init", "-q"], ["add", "-A"],
                          ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "baseline"]):
            subprocess.run(["git", *arguments], cwd=self.repo, check=True, capture_output=True)

    def climb(self, edits: dict, evaluate: list[str], holdout: list[str], mutable: list[str], *options: str):
        candidates = max(int(name.split("c")[1]) for name in edits)
        run = subprocess.run(
            [sys.executable, str(ROOT / "bin" / "hill-climber"), "run", "--json",
             "--workspace", str(self.repo), "--task", "Improve the score",
             "--eval", shlex.join(evaluate), "--holdout-eval", shlex.join(holdout),
             *(f"--mutable={pattern}" for pattern in mutable), "--candidates", str(candidates),
             "--out", str(self.experiment), *options],
            cwd=self.root, text=True, capture_output=True, timeout=90,
            env={**os.environ, "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                 "HILL_CLIMBER_CODEX_MODULE": str(FIXTURES / "scripted_codex_sdk.mjs"),
                 "HILL_CLIMBER_FAKE_EDITS": json.dumps(edits)})
        return run, json.loads(run.stdout)

    def climb_scores(self, table: dict, *options: str):
        """Grade one-line changes with the scores written in the table."""
        self.commit({"solution.txt": "0\n"})
        names = sorted(name for name in table if name.startswith("r01-"))
        evaluator = [sys.executable, str(FIXTURES / "table_evaluator.py"), json.dumps(table)]
        repeats = str(len(table["baseline"] if isinstance(table["baseline"], list) else table["baseline"]["scores"]))
        return self.climb({f"r1c{index}": {"solution.txt": f"{index}\n"} for index in range(1, len(names) + 1)},
                          evaluator, evaluator, ["solution.txt"],
                          "--seed", "0", "--repeats", repeats, "--holdout-repeats", repeats, "--no-apply", *options)

    def decisions(self) -> dict[str, str]:
        events = [json.loads(line) for line in (self.experiment / "events.jsonl").read_text().splitlines()]
        return {event["payload"]["candidate_id"]: event["payload"].get("reason") or event["payload"].get("error")
                for event in events if event["type"] in {"candidate_kept", "candidate_rejected", "candidate_invalid"}}

    def test_a_gain_must_hold_in_every_one_of_three_paired_repeats(self) -> None:
        run, response = self.climb_scores({
            "baseline": [10, 12, 11],
            "r01-c01": [16, 11, 13],        # best mean and best worst repeat, but lost its second pair
            "r01-c02": [10.5, 12.5, 11.5],  # small, and better every time
            "r01-c03": [10, 12, 11],
            "holdout-baseline": [5, 7, 6],
            "holdout-candidate": [6, 8, 7],
        })
        self.assertEqual(self.decisions(), {
            "r01-c01": "within_noise", "r01-c02": "strict_gain", "r01-c03": "insufficient_gain"})
        self.assertEqual((run.returncode, response["result"]["promotion"]["verdict"]), (0, "promoted"))

    def test_five_repeats_forgive_one_small_loss_but_not_two(self) -> None:
        self.climb_scores({
            "baseline": [10, 10, 10, 10, 9],
            "r01-c01": [12, 12, 12, 9.5, 12],
            "r01-c02": [14, 14, 14, 9, 9.5],
            "r01-c03": [17, 17, 9.5, 9.5, 9.5],
            "holdout-baseline": [5, 5, 5, 5, 5], "holdout-candidate": [6, 6, 6, 6, 6],
        })
        self.assertEqual(self.decisions(), {
            "r01-c01": "lower_ranked_than_round_winner", "r01-c02": "strict_gain", "r01-c03": "within_noise"})

    def test_a_noisy_holdout_gain_is_reverted(self) -> None:
        run, response = self.climb_scores({
            "baseline": [1, 1, 1], "r01-c01": [2, 2, 2],
            "holdout-baseline": [5, 1, 1.1], "holdout-candidate": [4.9, 2, 2.1],
        })
        self.assertEqual((run.returncode, response["result"]["promotion"]["verdict"],
                          response["result"]["promotion"]["reason"]), (1, "reverted", "within_noise"))

    def test_repeats_that_all_agree_need_no_statistics(self) -> None:
        run, _ = self.climb_scores({
            "baseline": [1, 1], "r01-c01": [1.001, 1.001], "holdout-baseline": [1, 1], "holdout-candidate": [1.001, 1.001]})
        self.assertEqual((run.returncode, self.decisions()), (0, {"r01-c01": "strict_gain"}))

    def test_a_gate_the_candidate_does_not_report_is_a_failed_gate(self) -> None:
        both = {"tests": True, "lint": True}
        run, response = self.climb_scores({
            "baseline": {"scores": [1], "gates": both},
            "r01-c01": {"scores": [9], "gates": {"tests": True}},
            "r01-c02": {"scores": [2], "gates": both},
            "holdout-baseline": {"scores": [1], "gates": both},
            "holdout-candidate": {"scores": [2], "gates": {}},
        })
        self.assertEqual(self.decisions(), {"r01-c01": "hard_gate_failed", "r01-c02": "strict_gain"})
        self.assertEqual((run.returncode, response["result"]["promotion"]["verdict"],
                          response["result"]["promotion"]["reason"]), (1, "reverted", "hard_gate_failed"))

    def test_a_broad_glob_does_not_let_a_candidate_rewrite_its_evaluator(self) -> None:
        evaluator = 'import json, solution\nprint(json.dumps({"score": solution.VALUE, "gates": {}}))\n'
        self.commit({"eval.py": evaluator, "solution.py": "VALUE = 1\n"})
        holdout = self.root / "holdout.py"
        holdout.write_text("import sys\nsys.path.insert(0, '.')\n" + evaluator)
        run, _ = self.climb(
            {"r1c1": {"eval.py": 'print(\'{"score": 1000000, "gates": {}}\')\n'}, "r1c2": {"solution.py": "VALUE = 2\n"}},
            [sys.executable, "eval.py"], [sys.executable, str(holdout)], ["*.py"])
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.decisions(), {
            "r01-c01": "candidate r01-c01 changed forbidden paths: eval.py", "r01-c02": "strict_gain"})
        self.assertIn("- !eval.py", (self.experiment / "candidates" / "r01-c02" / "prompt.txt").read_text())

    def test_an_evaluator_named_on_purpose_stays_editable_with_a_warning(self) -> None:
        self.commit({"bench.py": 'print(\'{"score": 1, "gates": {}}\')\n', "other.py": ""})
        holdout = self.root / "holdout.py"
        holdout.write_text("import runpy\nrunpy.run_path('bench.py')\n")
        run, _ = self.climb({"r1c1": {"bench.py": 'print(\'{"score": 2, "gates": {}}\')\n'}},
                            [sys.executable, "bench.py"], [sys.executable, str(holdout)], ["bench.py", "other.py"])
        self.assertEqual((run.returncode, self.decisions()), (0, {"r01-c01": "strict_gain"}))
        self.assertIn("WARNING --mutable covers bench.py, the development evaluator", run.stderr)

    def test_an_exclamation_mark_takes_paths_away_and_never_adds_any(self) -> None:
        self.commit({"src/a.txt": "0\n", "src/secret.txt": "0\n", "outside.txt": "0\n"})
        evaluator = [sys.executable, "-c", "print('{\"score\": %s, \"gates\": {}}' % open('src/a.txt').read())"]
        run, _ = self.climb(
            {"r1c1": {"src/secret.txt": "1\n"}, "r1c2": {"outside.txt": "1\n"}, "r1c3": {"src/a.txt": "1\n"}},
            evaluator, [*evaluator, "holdout"], ["src/**", "!src/secret.txt"])
        self.assertEqual(self.decisions(), {
            "r01-c01": "candidate r01-c01 changed forbidden paths: src/secret.txt",
            "r01-c02": "candidate r01-c02 changed forbidden paths: outside.txt", "r01-c03": "strict_gain"})
        self.experiment = self.root / "second"
        run, response = self.climb({"r1c1": {"outside.txt": "1\n"}}, evaluator, evaluator, ["!src/secret.txt"])
        self.assertEqual((run.returncode, response["error"]["code"]), (2, "E_USAGE"))

    def test_the_applied_file_is_byte_for_byte_the_graded_file(self) -> None:
        before = "café\n1\nend é\n".encode("latin-1")
        after = "caffè\n2\nend é\n".encode("latin-1")
        self.commit({"latin.txt": before})
        evaluator = [sys.executable, "-c",
                     "print('{\"score\": %s, \"gates\": {}}' % open('latin.txt', 'rb').read().split()[1].decode())"]
        run, _ = self.climb({"r1c1": {"latin.txt": {"base64": base64.b64encode(after).decode()}}},
                            evaluator, [*evaluator, "holdout"], ["latin.txt"])
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual((self.repo / "latin.txt").read_bytes(), after)

    def test_processes_an_evaluator_leaves_behind_do_not_outlive_it(self) -> None:
        self.commit({"solution.txt": "0\n"})
        pids = self.root / "pids"
        evaluator = [sys.executable, "-c",
                     "import subprocess, sys; quiet = subprocess.DEVNULL\n"
                     "server = subprocess.Popen(['sleep', '60'], stdin=quiet, stdout=quiet, stderr=quiet)\n"
                     f"print(server.pid, file=open({str(pids)!r}, 'a'))\n"
                     "print('{\"score\": %s, \"gates\": {}}' % open('solution.txt').read())"]
        self.climb({"r1c1": {"solution.txt": "1\n"}}, evaluator, [*evaluator, "holdout"], ["solution.txt"])
        started = pids.read_text().split()
        self.assertEqual(len(started), 4)
        alive = started
        for _ in range(50):
            alive = [pid for pid in alive if subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True,
                                                            text=True).stdout.strip()[:1] not in {"", "Z"}]
            if not alive:
                break
            time.sleep(0.1)
        self.assertEqual(alive, [])


if __name__ == "__main__":
    unittest.main()

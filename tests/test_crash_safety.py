"""Whatever stops a run, the best version so far must survive it."""
from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import time

from tests.scripted_climb import CLI, FIXTURES, SCORE, ScriptedClimb

EDITS = {"r1c1": {"solution.txt": "5\n"}, "r1c2": {"solution.txt": "3\n"}, "r1c3": {"solution.txt": "4\n"},
         "r2c1": {"solution.txt": "9\n"}, "r2c2": {"solution.txt": "1\n"}, "r2c3": {"solution.txt": "2\n"}}


def dying(moment: str) -> dict[str, str]:
    return {"NODE_OPTIONS": f"--require {FIXTURES / 'die_while_saving.cjs'}", "HILL_CLIMBER_FAKE_DEATH": moment}


class CrashSafetyTests(ScriptedClimb):
    def start(self, holdout: list[str] | None = None, *options: str, **env: str):
        self.commit({"solution.txt": "0\n"})
        return self.climb(EDITS, self.script("evaluate.py", SCORE), holdout or self.script("holdout.py", SCORE),
                          ["solution.txt"], "--rounds", "2", *options, **env)

    def test_a_death_while_an_event_is_saved_loses_nothing(self) -> None:
        for how, event in (("before", "candidate_kept"), ("torn", "round_selected"), ("full", "candidate_evaluated"),
                           ("after", "candidate_rejected"), ("before", "winner_applied"), ("torn", "experiment_created")):
            with self.subTest(how=how, event=event):
                self.setUp()
                run, response = self.start(**dying(f"{how}:{event}"))
                self.assertNotEqual(run.returncode, 0)
                if how == "full":  # it can still say what to do
                    self.assertEqual(response["error"]["code"], "E_SAVE")
                    self.assertIn(f"hill-climber resume {self.experiment}", response["next_action"])
                status, _ = self.cli("status", str(self.experiment))
                self.assertEqual(status.returncode, 0, status.stdout)
                resumed, response = self.cli("resume", str(self.experiment))
                self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
                result = response["result"]
                self.assertEqual((result["status"], result["incumbent"]["id"], (self.repo / "solution.txt").read_text()),
                                 ("promoted", "r02-c01", "9\n"))
                self.assertEqual((result["counts"]["candidates"], result["counts"]["kept"], result["counts"]["rejected"]), (6, 2, 4))
                decided = [event["payload"]["candidate_id"] for event in self.events("candidate_kept", "candidate_rejected")]
                self.assertEqual(sorted(decided), sorted(set(decided)))
                self.assertEqual([event["seq"] for event in self.events()], list(range(1, len(self.events()) + 1)))
                self.assertEqual([path.name for path in self.experiment.rglob("*.tmp")], [])

    def test_a_cut_off_line_that_no_crash_explains_is_damage(self) -> None:
        self.start()
        with (self.experiment / "events.jsonl").open("a") as ledger:
            ledger.write('{"seq": 99, "ty')
        run, response = self.cli("status", str(self.experiment))
        self.assertEqual((run.returncode, response["error"]["code"]), (3, "E_EVIDENCE"))

    def test_a_broken_holdout_can_be_repaired_and_the_winner_is_still_there(self) -> None:
        self.commit({"solution.txt": "0\n"})
        holdout = self.script("holdout.py", "raise SystemExit('cases.json is missing')\n")
        run, response = self.climb(EDITS, self.script("evaluate.py", SCORE), holdout, ["solution.txt"], "--rounds", "2")
        self.assertEqual((run.returncode, response["error"]["code"]), (2, "E_EVALUATOR"))
        self.assertIn("fix the evaluator", response["next_action"])
        started = len(self.events("candidate_started"))
        self.script("holdout.py", SCORE)
        run, response = self.cli("resume", str(self.experiment))
        self.assertEqual((run.returncode, response["result"]["incumbent"]["id"]), (0, "r02-c01"))
        self.assertEqual(len(self.events("candidate_started")), started)

    def test_a_winner_that_breaks_the_holdout_evaluator_is_reverted_and_kept_as_a_patch(self) -> None:
        run, response = self.start(self.script("holdout.py", SCORE + "assert int(open('solution.txt').read()) == 0, 'too high'\n"))
        promotion = response["result"]["promotion"]
        self.assertEqual((run.returncode, promotion["verdict"], promotion["reason"]), (1, "reverted", "holdout_evaluator_failed"))
        self.assertIn("too high", promotion["error"])
        self.assertEqual((self.repo / "solution.txt").read_text(), "0\n")
        subprocess.run(["git", "apply", str(self.experiment / promotion["unpromoted_patch"])], cwd=self.repo, check=True)
        self.assertEqual((self.repo / "solution.txt").read_text(), "9\n")

    def test_a_death_during_the_holdout_closes_it_but_keeps_the_winner_as_a_patch(self) -> None:
        self.start(**dying("after:holdout_started"))
        for moment in ("before:holdout_abandoned", "after:receipt_prepared"):  # and dies again while it is closed
            self.assertNotEqual(self.cli("resume", str(self.experiment), **dying(moment))[0].returncode, 1)
        run, response = self.cli("resume", str(self.experiment))
        self.assertEqual(len(self.events("holdout_abandoned")), 1)
        promotion = response["result"]["promotion"]
        self.assertEqual((run.returncode, promotion["reason"], promotion["abandoned_candidate"]),
                         (1, "holdout_interrupted_closed", "r02-c01"))
        subprocess.run(["git", "apply", str(self.experiment / promotion["unpromoted_patch"])], cwd=self.repo, check=True)
        self.assertEqual((self.repo / "solution.txt").read_text(), "9\n")

    def test_a_command_that_cannot_run_is_refused_before_anything_is_spent(self) -> None:
        self.commit({"solution.txt": "0\n"})
        good = self.script("evaluate.py", SCORE)
        for evaluate, holdout, message in (
            (good, [sys.executable, str(self.root / "holdot.py")], "--holdout-eval names a file that does not exist: "),
            (good, ["./holdout.sh"], "--holdout-eval names a file that does not exist: ./holdout.sh"),
            ([sys.executable, "evalaute.py"], good, "--eval names a file that does not exist: evalaute.py"),
            (good, ["pyhton3", "-m", "holdout"], "--holdout-eval starts with a program that is not on your PATH: pyhton3"),
        ):
            with self.subTest(message=message):
                run, response = self.climb(EDITS, evaluate, holdout, ["solution.txt"])
                self.assertEqual((run.returncode, response["error"]["code"]), (2, "E_USAGE"))
                self.assertIn(message, response["error"]["message"])
                self.assertFalse(self.experiment.exists())

    def test_a_program_that_the_setup_installs_is_not_refused(self) -> None:
        self.commit({"solution.txt": "0\n"})
        self.script("evaluate.py", SCORE)
        install = self.root / "install.sh"
        install.write_text(f"printf '#!/bin/sh\\nexec {sys.executable} {self.root}/evaluate.py\\n' > {self.root}/bin/score-it\n"
                           f"chmod +x {self.root}/bin/score-it\n")
        run, response = self.climb(EDITS, ["score-it"], [str(self.root / "bin/score-it"), "holdout"], ["solution.txt"],
                                   "--setup", f"sh {install}")
        self.assertEqual((run.returncode, response["state"]), (0, "promoted"), run.stdout + run.stderr)

    def test_a_lock_left_by_a_dead_run_does_not_block_resume(self) -> None:
        self.start(self.script("holdout.py", "raise SystemExit(1)\n"))
        lock = self.experiment / "run.lock"
        self.script("holdout.py", SCORE)
        # After a reboot the number of the dead run belongs to some other program.
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        lock.write_text(json.dumps({"pid": other.pid, "started_at": "2026-01-01T00:00:00Z", "program": "hill_climber.mjs"}))
        run, response = self.cli("resume", str(self.experiment))
        self.assertEqual((run.returncode, response["state"]), (0, "promoted"))
        # A power cut can leave the lock empty. A moment ago it could also be another run starting up.
        lock.write_text("")
        run, response = self.cli("resume", str(self.experiment))
        self.assertEqual((run.returncode, response["error"]["code"]), (4, "E_BUSY"))
        os.utime(lock, (time.time() - 60, time.time() - 60))
        run, response = self.cli("resume", str(self.experiment))
        self.assertEqual((run.returncode, response["state"]), (0, "promoted"))

    def background(self, seconds: int, **options) -> subprocess.Popen:
        """Start a climb in its own session and return once its evaluator is running."""
        self.commit({"solution.txt": "0\n"})
        self.evaluator_pid = self.root / "evaluator.pid"
        slow = self.script("evaluate.py", "import os, time\n"
                           f"print(os.getpid(), file=open({str(self.evaluator_pid)!r}, 'w'), flush=True)\n"
                           f"time.sleep({seconds})\n" + SCORE)
        self.env["HILL_CLIMBER_FAKE_EDITS"] = json.dumps(EDITS)
        running = subprocess.Popen(
            [sys.executable, str(CLI), "run", "--workspace", str(self.repo), "--task", "t", "--eval", shlex.join(slow),
             "--holdout-eval", shlex.join(self.script("holdout.py", SCORE)), "--mutable", "solution.txt",
             "--candidates", "1", "--no-apply", "--out", str(self.experiment)],
            env=self.env, stdout=subprocess.DEVNULL, start_new_session=True, **{"stderr": subprocess.DEVNULL, **options})
        self.addCleanup(lambda: running.poll() is None and os.killpg(running.pid, signal.SIGKILL))
        deadline = time.monotonic() + 30
        while not (self.evaluator_pid.exists() and self.evaluator_pid.read_text()):
            self.assertLess(time.monotonic(), deadline, "the evaluator never started")
            time.sleep(0.05)
        return running

    def test_a_live_run_keeps_its_lock(self) -> None:
        running = self.background(5)
        run, response = self.cli("resume", str(self.experiment))
        self.assertEqual((run.returncode, response["error"]["code"]), (4, "E_BUSY"))
        os.killpg(running.pid, signal.SIGINT)
        self.assertEqual(running.wait(30), 130)

    def test_closing_the_terminal_saves_a_checkpoint(self) -> None:
        running = self.background(60)
        for _ in range(3):  # the shell, the kernel and a wrapper can each send one
            os.killpg(running.pid, signal.SIGHUP)
            time.sleep(0.02)
        self.assertEqual(running.wait(30), 130)
        self.assertEqual(json.loads((self.experiment / "state.json").read_text())["status"], "interrupted")
        self.assertFalse((self.experiment / "run.lock").exists())
        with self.assertRaises(ProcessLookupError):
            os.kill(int(self.evaluator_pid.read_text()), 0)

    def test_nohup_outlives_the_terminal(self) -> None:
        running = self.background(2, preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN))
        os.killpg(running.pid, signal.SIGHUP)
        self.assertEqual(running.wait(60), 0)

    def test_a_climb_does_not_need_anyone_to_read_its_progress(self) -> None:
        reader, writer = os.pipe()
        os.close(reader)
        running = self.background(0, stderr=writer)
        os.close(writer)
        self.assertEqual(running.wait(60), 0)

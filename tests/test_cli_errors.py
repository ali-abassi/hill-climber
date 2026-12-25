"""Runs the real CLI with input it must refuse. A refusal exits 2 (1 means "no better version
found"), says what to fix and, with --json, is one document in the controller's error shape."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_hill_climber import CLI, FAKE_SDK, ROOT, git


class CliErrorTests(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.env = {**os.environ, "HC_TEST_TOKEN": "secret_like_a_name", "HC_TEST_KEY": "sk-secret-0123"}
        self.env.pop("HC_TEST_UNSET", None)

    def start(self, *args: str, cli: Path = CLI, cwd: Path | None = None, **env: str) -> subprocess.Popen[str]:
        return subprocess.Popen([sys.executable, str(cli), *args], cwd=cwd or self.root, env={**self.env, **env},
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def cli(self, *args: str, **options) -> tuple[int, str, str]:
        process = self.start(*args, **options)
        stdout, stderr = process.communicate(timeout=60)
        return process.returncode, stdout, stderr

    def climb(self, *extra: str) -> list[str]:
        # A later flag wins, so `extra` can replace any of these. The workspace is not a
        # Git repository: a command that is wrongly accepted stops there, not in a climb.
        return ["run", "--workspace", str(self.root), "--task", "t", "--eval", "true", "--holdout-eval", "false",
                "--mutable", "*", "--out", str(self.root / "experiment"), *extra]

    def refused(self, *args: str, **options) -> dict:
        """Check both forms of one refusal and return its JSON document."""
        code, stdout, plain = self.cli(*args, **options)
        self.assertEqual((code, stdout), (2, ""), plain)
        code, stdout, stderr = self.cli(*args, "--json", **options)
        self.assertEqual((code, stdout.count("\n"), stderr), (2, 1, ""), stdout)
        document = json.loads(stdout)
        self.assertIn(f"error: {document['error']['message']}\n", plain)
        if document["next_action"]:
            self.assertIn(f"NEXT {document['next_action']}\n", plain)
        return document

    def test_an_unusable_env_name_is_a_usage_error_not_a_climb_result(self) -> None:
        for command in (self.climb(), ["resume", str(self.root / "experiment")]):
            for given, code, shown in (("HC_TEST_UNSET", "E_ENV", "number 1"),
                                       ("HILL_CLIMBER_SEED=1", "E_USAGE", "HILL_CLIMBER_SEED"),
                                       ("1BAD=1", "E_USAGE", "number 1"), ("BAD\n=1", "E_USAGE", "number 1")):
                with self.subTest(action=command[0], env=given):
                    error = self.refused(*command, "--env", given)["error"]
                    self.assertEqual(error["code"], code)
                    self.assertIn(shown, error["message"])

    def test_a_secret_given_in_place_of_its_name_is_not_repeated(self) -> None:
        # The last one is a shell variable that was never exported, so nothing gives it away.
        for secret in (self.env["HC_TEST_TOKEN"], self.env["HC_TEST_KEY"], "ghp_notExported0123"):
            with self.subTest(secret=secret):
                document = self.refused(*self.climb("--env", "HOME", "--env", secret))
                self.assertNotIn(secret, json.dumps(document))
                self.assertIn("--env number 2", document["error"]["message"])

    def test_an_unreadable_details_file_is_named_and_node_is_not_blamed(self) -> None:
        binary = self.root / "binary.md"
        binary.write_bytes(b"\xff\xfe")
        for path in (self.root / "missing.md", self.root, binary):
            with self.subTest(path=path.name):
                error = self.refused(*self.climb("--details-file", str(path)))["error"]
                self.assertEqual(error["code"], "E_USAGE")
                self.assertIn(str(path), error["message"])
                self.assertNotIn("Node", error["message"])

    def test_a_path_that_cannot_be_resolved_is_named(self) -> None:
        lost = "~no_such_user_for_this_test/x"
        for args in (["status", lost], *(self.climb(flag, lost) for flag in ("--workspace", "--out", "--details-file"))):
            with self.subTest(args=args[-2:]):
                error = self.refused(*args)["error"]
                self.assertEqual(error["code"], "E_USAGE")
                self.assertIn(lost, error["message"])

    def test_bad_quoting_names_the_flag(self) -> None:
        for flag in ("--eval", "--holdout-eval", "--setup"):
            with self.subTest(flag=flag):
                error = self.refused(*self.climb(flag, "python3 'grade.py"))["error"]
                self.assertEqual(error["code"], "E_USAGE")
                self.assertIn(f"{flag}:", error["message"])

    def test_a_missing_node_or_controller_is_reported_as_such(self) -> None:
        checkout = self.root / "checkout"
        shutil.copytree(ROOT / "bin", checkout / "bin")
        for message, options in (("Node.js 20 or newer is required", {"PATH": str(checkout)}),
                                 ("controller is missing", {"cli": checkout / "bin" / "hill-climber"})):
            with self.subTest(message=message):
                error = self.refused(*self.climb(), **options)["error"]
                self.assertEqual(error["code"], "E_RUNTIME")
                self.assertIn(message, error["message"])
        code, stdout, stderr = self.cli("ui", PATH=str(checkout))
        self.assertEqual((code, stdout), (2, ""), stderr)
        self.assertIn("error: Node.js 20 or newer is required\n", stderr)

    def test_json_errors_have_the_controller_shape(self) -> None:
        experiment = str(self.root / "experiment")
        controller = json.loads(self.cli("status", experiment, "--json")[1])
        for args, expected in ((["resume", experiment], experiment), (self.climb(), None)):
            with self.subTest(action=args[0]):
                document = self.refused(*args, "--env", "HC_TEST_UNSET")
                self.assertEqual((list(document), list(document["error"])), (list(controller), list(controller["error"])))
                self.assertEqual((document["schema"], document["ok"], document["experiment"]),
                                 (controller["schema"], False, expected))
                self.assertIn("export", document["next_action"])
        abbreviated = self.cli("resume", experiment, "--js", "--env", "HC_TEST_UNSET")[1]
        self.assertEqual(json.loads(abbreviated)["error"]["code"], "E_ENV")

    def test_scores_must_be_finite_numbers(self) -> None:
        for flag in ("--min-gain", "--target-score"):
            for value in ("nan", "inf", "-inf", "1e999"):
                with self.subTest(flag=flag, value=value):
                    error = self.refused(*self.climb(f"{flag}={value}"))["error"]
                    self.assertEqual((error["code"], error["message"]), ("E_USAGE", f"argument {flag}: must be a finite number"))
        self.assertIn("required: --task", self.refused("run")["error"]["message"])
        # Negative numbers are still accepted: the controller gets as far as the workspace.
        _, stdout, stderr = self.cli(*self.climb("--min-gain=-1", "--target-score=-0.5", "--json"))
        self.assertTrue(stdout, stderr)
        self.assertNotEqual(json.loads(stdout)["error"]["code"], "E_USAGE", stdout)

    def test_a_path_meant_for_evaluators_does_not_hide_node(self) -> None:
        code, stdout, stderr = self.cli("resume", str(self.root / "none"), "--env", f"PATH={self.root}", "--json")
        self.assertEqual(code, 3, stdout + stderr)  # the controller ran and found no evidence
        self.assertEqual(json.loads(stdout)["error"]["code"], "E_EVIDENCE")

    def signed_out_climbs(self, count: int, **env: str) -> list[dict]:
        """Start climbs without --out inside a repository. Signed out of Codex, each one
        ends right after its folder is made and before any model turn."""
        self.repo = self.root / "source"
        if not self.repo.exists():
            self.repo.mkdir()
            git(self.repo, "init", "-q")
            git(self.repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                "commit", "-q", "--allow-empty", "-m", "baseline")
        codex = self.root / "codex"
        codex.write_text("#!/bin/sh\necho 'Not logged in'\nexit 1\n", encoding="utf-8")
        codex.chmod(0o755)
        env = {"HOME": str(self.root), "HILL_CLIMBER_CODEX_PATH": str(codex),
               "HILL_CLIMBER_CODEX_MODULE": str(FAKE_SDK), **env}
        started = [self.start("run", "--task", "t", "--eval", "true", "--holdout-eval", "false",
                              "--mutable", "*", "--json", cwd=self.repo, **env) for _ in range(count)]
        return [json.loads(process.communicate(timeout=60)[0]) for process in started]

    def test_an_empty_or_relative_state_folder_does_not_put_evidence_in_the_repository(self) -> None:
        for setting in ("", "state"):
            with self.subTest(XDG_STATE_HOME=setting):
                document, = self.signed_out_climbs(1, XDG_STATE_HOME=setting)
                self.assertEqual(Path(document["experiment"]).parent, self.root / ".local/state/hill-climber")
                self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_climbs_started_in_the_same_second_get_their_own_folders(self) -> None:
        documents = self.signed_out_climbs(3, XDG_STATE_HOME=str(self.root / "state"))
        self.assertEqual([document["error"]["code"] for document in documents], ["E_AUTH"] * 3)
        self.assertEqual(len({document["experiment"] for document in documents}), 3)


if __name__ == "__main__":
    unittest.main()

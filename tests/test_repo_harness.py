"""Tests for the Anthropic-style repository harness."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from core.repo_harness import RepositoryHarness
from core.security import SecurityError, validate_script


ENV = {**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/agent_harness_pyc"}


class RepoHarnessTests(unittest.TestCase):
    """Tests for init/run/status flows."""

    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.repo_path = self.root / "repo"
        self.repo_path.mkdir(parents=True, exist_ok=True)
        self.goal_file = self.root / "goal.md"
        self.goal_file.write_text(
            textwrap.dedent(
                """
                # Product Goal

                - Build a small note-taking application.
                - Allow creating notes.
                - Allow listing saved notes.
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )
        self._agent_command = os.environ.pop("AGENT_HARNESS_AGENT_COMMAND", None)

    def tearDown(self) -> None:
        if self._agent_command is not None:
            os.environ["AGENT_HARNESS_AGENT_COMMAND"] = self._agent_command
        else:
            os.environ.pop("AGENT_HARNESS_AGENT_COMMAND", None)
        self.tempdir.cleanup()

    def test_initialize_new_repo_creates_required_files(self) -> None:
        harness = RepositoryHarness(self.repo_path)
        result = harness.initialize(self.goal_file)

        self.assertGreaterEqual(result.feature_count, 3)
        self.assertTrue((self.repo_path / "project_spec.md").exists())
        self.assertTrue((self.repo_path / "feature_list.json").exists())
        self.assertTrue((self.repo_path / "claude-progress.txt").exists())
        self.assertTrue((self.repo_path / "init.sh").exists())
        self.assertTrue((self.repo_path / ".git").exists())

        catalog = json.loads((self.repo_path / "feature_list.json").read_text())
        self.assertTrue(all(not feature["passes"] for feature in catalog["features"]))

    def test_initialize_existing_repo_adds_harness_commit(self) -> None:
        self._git(["init"], cwd=self.repo_path)
        self._git(["config", "user.name", "Existing User"], cwd=self.repo_path)
        self._git(["config", "user.email", "existing@example.com"], cwd=self.repo_path)
        (self.repo_path / "README.md").write_text("# Existing repo\n", encoding="utf-8")
        self._git(["add", "README.md"], cwd=self.repo_path)
        self._git(["commit", "-m", "Initial commit"], cwd=self.repo_path)

        harness = RepositoryHarness(self.repo_path)
        result = harness.initialize(self.goal_file)

        self.assertTrue(result.commit_created)
        log_output = self._git(["log", "--oneline", "-2"], cwd=self.repo_path)
        self.assertIn("Initialize agent harness scaffolding", log_output)

    def test_run_without_agent_command_generates_prompt_and_keeps_feature_pending(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "pending_agent")
        self.assertIsNotNone(outcome.prompt_path)
        self.assertTrue(outcome.prompt_path.exists())
        catalog = json.loads((self.repo_path / "feature_list.json").read_text())
        self.assertFalse(catalog["features"][0]["passes"])
        self.assertTrue(outcome.commit_created)

    def test_run_with_agent_command_marks_feature_complete_and_leaves_repo_clean(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        agent_script = self.root / "agent_runner.py"
        agent_script.write_text(
            textwrap.dedent(
                """
                import json
                import sys
                from pathlib import Path

                feature_id = sys.argv[1]
                feature_list_path = Path("feature_list.json")
                data = json.loads(feature_list_path.read_text(encoding="utf-8"))
                for feature in data["features"]:
                    if feature["id"] == feature_id:
                        feature["passes"] = True
                        feature["last_updated"] = "test-session"
                        break
                feature_list_path.write_text(
                    json.dumps(data, indent=2) + "\\n",
                    encoding="utf-8",
                )
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )
        os.environ["AGENT_HARNESS_AGENT_COMMAND"] = (
            f"{sys.executable} {agent_script} {{feature_id}}"
        )

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "completed")
        self.assertTrue(outcome.smoke_test_passed)
        self.assertTrue(outcome.commit_created)
        status_output = self._git(["status", "--short"], cwd=self.repo_path)
        self.assertEqual(status_output.strip(), "")

    def test_baseline_failure_blocks_feature_work(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        (self.repo_path / "init.sh").write_text(
            "#!/usr/bin/env bash\nset -euo pipefail\npython3 -c \"raise SystemExit(1)\"\n",
            encoding="utf-8",
        )
        (self.repo_path / "init.sh").chmod(0o755)

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "blocked")
        self.assertFalse(outcome.smoke_test_passed)
        self.assertIsNone(outcome.feature_id)

    def test_status_reports_next_feature_and_progress(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)

        status = RepositoryHarness(self.repo_path).status()

        self.assertEqual(status.total_features, 4)
        self.assertEqual(status.passed_features, 0)
        self.assertIsNotNone(status.next_feature)
        self.assertIn("Harness initialized", status.recent_progress)

    def test_cli_init_and_status_commands(self) -> None:
        init_process = subprocess.run(
            [
                sys.executable,
                "main.py",
                "init",
                "--repo-path",
                str(self.repo_path),
                "--goal-file",
                str(self.goal_file),
            ],
            cwd=Path(__file__).resolve().parent.parent,
            check=True,
            capture_output=True,
            text=True,
            env=ENV,
        )
        status_process = subprocess.run(
            [sys.executable, "main.py", "status", "--repo-path", str(self.repo_path)],
            cwd=Path(__file__).resolve().parent.parent,
            check=True,
            capture_output=True,
            text=True,
            env=ENV,
        )

        self.assertIn("Initialized harness", init_process.stdout)
        self.assertIn("Features:", status_process.stdout)

    def _git(self, args: list[str], cwd: Path) -> str:
        process = subprocess.run(
            ["git", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
            env=ENV,
        )
        return process.stdout


class SecurityTests(unittest.TestCase):
    """Tests for the repo command safety checks."""

    def test_validate_script_blocks_destructive_git(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            script_path = repo_path / "init.sh"
            script_path.write_text(
                "#!/usr/bin/env bash\nset -euo pipefail\ngit reset --hard\n",
                encoding="utf-8",
            )

            with self.assertRaises(SecurityError):
                validate_script(script_path, repo_path)

    def test_validate_script_blocks_absolute_path_outside_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            script_path = repo_path / "init.sh"
            script_path.write_text(
                "#!/usr/bin/env bash\nset -euo pipefail\ncat /etc/hosts\n",
                encoding="utf-8",
            )

            with self.assertRaises(SecurityError):
                validate_script(script_path, repo_path)


if __name__ == "__main__":
    unittest.main()

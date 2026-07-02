"""Tests for the Anthropic-style repository harness."""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from core.repo_artifacts import FeatureItem
from core.repo_harness import RepositoryHarness
from core.security import SecurityError, validate_script


ENV = {**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/agent_relay_pyc"}
EXTENSION_ENV_VARS = (
    "AGENT_RELAY_AGENT_COMMAND",
    "AGENT_RELAY_PLANNER_COMMAND",
    "AGENT_RELAY_CONTRACT_BUILDER",
    "AGENT_RELAY_EVALUATOR",
)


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
        self._saved_env = {
            name: os.environ.pop(name, None) for name in EXTENSION_ENV_VARS
        }
        self._added_sys_path = False
        self._extension_modules: set[str] = set()

    def tearDown(self) -> None:
        for name, value in self._saved_env.items():
            if value is not None:
                os.environ[name] = value
            else:
                os.environ.pop(name, None)
        if self._added_sys_path:
            sys.path = [path for path in sys.path if path != str(self.root)]
        for module_name in self._extension_modules:
            sys.modules.pop(module_name, None)
        self.tempdir.cleanup()

    def test_initialize_new_repo_creates_required_files(self) -> None:
        harness = RepositoryHarness(self.repo_path)
        result = harness.initialize(self.goal_file)

        self.assertGreaterEqual(result.feature_count, 3)
        self.assertTrue((self.repo_path / "project_spec.md").exists())
        self.assertTrue((self.repo_path / "feature_list.json").exists())
        self.assertTrue((self.repo_path / "agent-progress.txt").exists())
        self.assertTrue((self.repo_path / "init.sh").exists())
        self.assertTrue((self.repo_path / ".git").exists())
        exclude_text = (self.repo_path / ".git" / "info" / "exclude").read_text(
            encoding="utf-8"
        )
        self.assertIn(".agent_relay/", exclude_text)
        self.assertIn(".agent_harness/", exclude_text)
        self.assertEqual(self._git(["status", "--short"], cwd=self.repo_path).strip(), "")

        catalog = json.loads((self.repo_path / "feature_list.json").read_text())
        self.assertTrue(all(not feature["passes"] for feature in catalog["features"]))
        first_feature = catalog["features"][0]
        self.assertIn("title", first_feature)
        self.assertIn("acceptance_criteria", first_feature)
        self.assertIn("verification_commands", first_feature)
        self.assertEqual(first_feature["status"], "pending")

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
        self.assertIn("Initialize agent relay scaffolding", log_output)

    def test_run_without_agent_command_generates_prompt_without_tracked_commit(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        baseline_head = self._git(["rev-parse", "HEAD"], cwd=self.repo_path)

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "prompt_ready")
        self.assertIsNotNone(outcome.prompt_path)
        self.assertTrue(outcome.prompt_path.exists())
        catalog = json.loads((self.repo_path / "feature_list.json").read_text())
        self.assertFalse(catalog["features"][0]["passes"])
        self.assertTrue(outcome.smoke_test_passed)
        self.assertIsNone(outcome.verification_passed)
        self.assertFalse(outcome.commit_created)
        self.assertFalse(outcome.qa_passed)
        self.assertIsNone(outcome.qa_failure_stage)
        self.assertEqual(self._latest_session_outcome_data()["status"], "prompt_ready")
        self.assertEqual(self._git(["rev-parse", "HEAD"], cwd=self.repo_path), baseline_head)
        self.assertEqual(self._git(["status", "--short"], cwd=self.repo_path).strip(), "")

    def test_run_migrates_legacy_progress_file_when_repo_is_clean(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        progress_path = self.repo_path / "agent-progress.txt"
        legacy_progress_path = self.repo_path / "claude-progress.txt"
        progress_path.rename(legacy_progress_path)
        self._git(["add", "-A"], cwd=self.repo_path)
        self._git(["commit", "-m", "Simulate legacy progress artifact"], cwd=self.repo_path)

        status = RepositoryHarness(self.repo_path).status()
        self.assertIn("Harness initialized", status.recent_progress)

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "prompt_ready")
        self.assertTrue(progress_path.exists())
        self.assertFalse(legacy_progress_path.exists())
        self.assertIn(
            "agent-relay: migrate progress artifact",
            self._git(["log", "--oneline", "-2"], cwd=self.repo_path),
        )
        self.assertEqual(self._git(["status", "--short"], cwd=self.repo_path).strip(), "")

    def test_run_with_agent_command_marks_feature_complete_and_leaves_repo_clean(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        agent_script = self.root / "agent_runner.py"
        agent_script.write_text(
            textwrap.dedent(
                """
                from pathlib import Path

                Path("notes_app.py").write_text("NOTES = []\\n", encoding="utf-8")
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )
        os.environ["AGENT_RELAY_AGENT_COMMAND"] = (
            f"{sys.executable} {agent_script} {{feature_id}}"
        )

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "completed")
        self.assertTrue(outcome.smoke_test_passed)
        self.assertTrue(outcome.verification_passed)
        self.assertTrue(outcome.commit_created)
        catalog = json.loads((self.repo_path / "feature_list.json").read_text())
        self.assertEqual(catalog["features"][0]["status"], "completed")
        self.assertTrue(catalog["features"][0]["passes"])
        self.assertIn("Agent Relay session", catalog["features"][0]["notes"])
        status_output = self._git(["status", "--short"], cwd=self.repo_path)
        self.assertEqual(status_output.strip(), "")

    def test_run_supports_legacy_passes_field_for_completion(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        agent_script = self.root / "legacy_agent_runner.py"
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
        os.environ["AGENT_RELAY_AGENT_COMMAND"] = (
            f"{sys.executable} {agent_script} {{feature_id}}"
        )

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "completed")
        catalog = json.loads((self.repo_path / "feature_list.json").read_text())
        self.assertEqual(catalog["features"][0]["status"], "completed")

    def test_run_blocks_when_repo_has_preexisting_dirty_changes(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        baseline_head = self._git(["rev-parse", "HEAD"], cwd=self.repo_path)
        (self.repo_path / "notes.txt").write_text("user change\n", encoding="utf-8")

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "blocked")
        self.assertIn("uncommitted changes", outcome.message)
        self.assertIsNone(outcome.smoke_test_passed)
        self.assertFalse(outcome.commit_created)
        self.assertEqual(outcome.qa_failure_stage, "repo_dirty_check")
        self.assertEqual(self._git(["rev-parse", "HEAD"], cwd=self.repo_path), baseline_head)
        status_output = self._git(["status", "--short"], cwd=self.repo_path)
        self.assertIn("?? notes.txt", status_output)
        self.assertIn(
            "repo_dirty_check=fail",
            (self.repo_path / "agent-progress.txt").read_text(encoding="utf-8"),
        )

    def test_baseline_failure_blocks_feature_work(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        (self.repo_path / "init.sh").write_text(
            "#!/usr/bin/env bash\nset -euo pipefail\npython3 -c \"raise SystemExit(1)\"\n",
            encoding="utf-8",
        )
        (self.repo_path / "init.sh").chmod(0o755)
        self._git(["add", "init.sh"], cwd=self.repo_path)
        self._git(["commit", "-m", "Break baseline"], cwd=self.repo_path)

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "blocked")
        self.assertFalse(outcome.smoke_test_passed)
        self.assertIsNone(outcome.feature_id)
        self.assertEqual(outcome.qa_failure_stage, "baseline_pre")
        self.assertIn(
            "baseline_pre=fail",
            (self.repo_path / "agent-progress.txt").read_text(encoding="utf-8"),
        )

    def test_run_fails_when_work_item_verifier_fails(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        feature_list_path = self.repo_path / "feature_list.json"
        catalog = json.loads(feature_list_path.read_text(encoding="utf-8"))
        catalog["features"][0]["verification_commands"] = [
            'python3 -c "raise SystemExit(1)"'
        ]
        feature_list_path.write_text(
            json.dumps(catalog, indent=2) + "\n",
            encoding="utf-8",
        )
        self._git(["add", "feature_list.json"], cwd=self.repo_path)
        self._git(["commit", "-m", "Update verifier commands"], cwd=self.repo_path)

        agent_script = self.root / "verifier_agent_runner.py"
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
                        feature["status"] = "completed"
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
        os.environ["AGENT_RELAY_AGENT_COMMAND"] = (
            f"{sys.executable} {agent_script} {{feature_id}}"
        )

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "verification_failed")
        self.assertTrue(outcome.smoke_test_passed)
        self.assertFalse(outcome.verification_passed)
        self.assertEqual(outcome.failure_reason, "work_item_verification_failed")
        self.assertEqual(outcome.qa_failure_stage, "verifier")
        self.assertEqual(self._latest_session_outcome_data()["qa_failure_stage"], "verifier")

    def test_initialize_uses_planner_command_from_env(self) -> None:
        planner_script = self.root / "planner_command.py"
        planner_script.write_text(
            textwrap.dedent(
                """
                import json

                print(json.dumps({
                    "project_summary": "Planner summary",
                    "work_items": [
                        {
                            "id": "plan-001",
                            "title": "Planner item",
                            "description": "Planner-generated work item",
                            "acceptance_criteria": ["Planner acceptance"],
                            "verification_commands": ["echo planner verifier"],
                            "status": "pending",
                            "notes": "planner note",
                        }
                    ],
                }))
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )
        os.environ["AGENT_RELAY_PLANNER_COMMAND"] = (
            f"{sys.executable} {planner_script}"
        )

        RepositoryHarness(self.repo_path).initialize(self.goal_file)

        catalog = json.loads((self.repo_path / "feature_list.json").read_text())
        self.assertEqual(catalog["project_summary"], "Planner summary")
        self.assertEqual(len(catalog["features"]), 1)
        self.assertEqual(catalog["features"][0]["id"], "plan-001")
        self.assertEqual(catalog["features"][0]["notes"], "planner note")
        self.assertEqual(
            catalog["features"][0]["verification_commands"],
            ["echo planner verifier"],
        )

    def test_initialize_falls_back_when_planner_command_returns_invalid_result(self) -> None:
        planner_script = self.root / "invalid_planner_command.py"
        planner_script.write_text("print('invalid json')\n", encoding="utf-8")
        os.environ["AGENT_RELAY_PLANNER_COMMAND"] = (
            f"{sys.executable} {planner_script}"
        )

        result = RepositoryHarness(self.repo_path).initialize(self.goal_file)

        self.assertGreaterEqual(result.feature_count, 3)
        catalog = json.loads((self.repo_path / "feature_list.json").read_text())
        self.assertTrue(catalog["features"][0]["id"].startswith("feat-"))

    def test_default_contract_builder_adds_session_contract_to_prompt(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        prompt_text = outcome.prompt_path.read_text(encoding="utf-8")
        self.assertIn("## Session Contract", prompt_text)
        self.assertIn("### Goal", prompt_text)
        self.assertIn("### Completion Conditions", prompt_text)
        self.assertIn("### Verification Commands", prompt_text)
        self.assertIn("### Out Of Scope", prompt_text)

    def test_evaluator_factory_can_block_completion_and_reset_feature(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        agent_script = self._write_completion_agent("completion_agent_runner.py")
        self._write_extension_module(
            "evaluator_factory_extension",
            """
            from core.extensions import EvaluationResult

            class BlockingEvaluator:
                def evaluate(self, repo_path, feature, contract, verification_report):
                    return EvaluationResult(
                        result="fail",
                        summary="Independent evaluator rejected the completed work item.",
                    )

            def build_evaluator():
                return BlockingEvaluator()
            """,
        )
        os.environ["AGENT_RELAY_AGENT_COMMAND"] = (
            f"{sys.executable} {agent_script} {{feature_id}}"
        )
        os.environ["AGENT_RELAY_EVALUATOR"] = (
            "evaluator_factory_extension:build_evaluator"
        )

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "evaluation_failed")
        self.assertEqual(outcome.failure_reason, "evaluator_failed")
        self.assertEqual(outcome.evaluator_result, "fail")
        self.assertEqual(outcome.qa_failure_stage, "evaluator")
        catalog = json.loads((self.repo_path / "feature_list.json").read_text())
        self.assertEqual(catalog["features"][0]["status"], "pending")
        self.assertFalse(catalog["features"][0]["passes"])

    def test_evaluator_needs_review_blocks_completion(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        agent_script = self._write_completion_agent("needs_review_agent_runner.py")
        self._write_extension_module(
            "needs_review_extension",
            """
            from core.extensions import EvaluationResult

            class NeedsReviewEvaluator:
                def evaluate(self, repo_path, feature, contract, verification_report):
                    return EvaluationResult(
                        result="needs_review",
                        summary="Independent evaluator requires human review.",
                    )
            """,
        )
        os.environ["AGENT_RELAY_AGENT_COMMAND"] = (
            f"{sys.executable} {agent_script} {{feature_id}}"
        )
        os.environ["AGENT_RELAY_EVALUATOR"] = "needs_review_extension:NeedsReviewEvaluator"

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "needs_review")
        self.assertEqual(outcome.failure_reason, "evaluator_needs_review")
        self.assertEqual(outcome.evaluator_result, "needs_review")
        catalog = json.loads((self.repo_path / "feature_list.json").read_text())
        self.assertEqual(catalog["features"][0]["status"], "pending")
        self.assertFalse(catalog["features"][0]["passes"])

    def test_agent_failure_is_recorded_in_progress_and_outcome(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        agent_script = self.root / "failing_agent_runner.py"
        agent_script.write_text("raise SystemExit(1)\n", encoding="utf-8")
        os.environ["AGENT_RELAY_AGENT_COMMAND"] = f"{sys.executable} {agent_script}"

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.status, "agent_failed")
        self.assertEqual(outcome.failure_reason, "agent_failed")
        self.assertEqual(outcome.qa_failure_stage, "agent_execution")
        self.assertEqual(
            self._latest_session_outcome_data()["qa_failure_stage"],
            "agent_execution",
        )
        self.assertIn(
            "agent_execution=fail",
            (self.repo_path / "agent-progress.txt").read_text(encoding="utf-8"),
        )

    def test_baseline_regression_is_recorded_in_progress_and_outcome(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        agent_script = self.root / "baseline_regression_agent_runner.py"
        agent_script.write_text(
            textwrap.dedent(
                """
                import json
                import sys
                from pathlib import Path

                feature_id = sys.argv[1]
                Path("init.sh").write_text(
                    "#!/usr/bin/env bash\\nset -euo pipefail\\npython3 -c \\"raise SystemExit(1)\\"\\n",
                    encoding="utf-8",
                )
                Path("init.sh").chmod(0o755)
                feature_list_path = Path("feature_list.json")
                data = json.loads(feature_list_path.read_text(encoding="utf-8"))
                for feature in data["features"]:
                    if feature["id"] == feature_id:
                        feature["status"] = "completed"
                        feature["passes"] = True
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
        os.environ["AGENT_RELAY_AGENT_COMMAND"] = (
            f"{sys.executable} {agent_script} {{feature_id}}"
        )

        outcome = RepositoryHarness(self.repo_path).run(max_sessions=1)[0]

        self.assertEqual(outcome.failure_reason, "baseline_regressed")
        self.assertEqual(outcome.qa_failure_stage, "baseline_post")
        self.assertIn(
            "baseline_post=fail",
            (self.repo_path / "agent-progress.txt").read_text(encoding="utf-8"),
        )

    def test_status_reports_next_feature_and_progress(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)

        status = RepositoryHarness(self.repo_path).status()

        self.assertEqual(status.total_features, 4)
        self.assertEqual(status.passed_features, 0)
        self.assertIsNotNone(status.next_feature)
        self.assertIn("Harness initialized", status.recent_progress)

    def test_status_reports_last_qa_summary(self) -> None:
        RepositoryHarness(self.repo_path).initialize(self.goal_file)
        RepositoryHarness(self.repo_path).run(max_sessions=1)

        status = RepositoryHarness(self.repo_path).status()

        self.assertEqual(status.last_session_status, "prompt_ready")
        self.assertIn("agent_execution=skipped", status.last_qa_summary)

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

        self.assertIn("Initialized Agent Relay", init_process.stdout)
        self.assertIn("Work items:", status_process.stdout)

    def test_package_cli_imports_without_path_hack(self) -> None:
        process = subprocess.run(
            [sys.executable, "-c", "from core.cli import build_parser; print('ok')"],
            cwd=Path(__file__).resolve().parent.parent,
            check=True,
            capture_output=True,
            text=True,
            env=ENV,
        )

        self.assertEqual(process.stdout.strip(), "ok")

    def test_feature_item_legacy_fields_round_trip(self) -> None:
        item = FeatureItem.from_dict(
            {
                "id": "feat-001",
                "priority": 100,
                "description": "Legacy item",
                "steps": ["Do the thing"],
                "passes": True,
            }
        )

        self.assertEqual(item.status, "completed")
        self.assertEqual(item.title, "Legacy item")
        self.assertEqual(item.acceptance_criteria, ["Do the thing"])
        self.assertTrue(item.to_dict()["passes"])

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

    def _latest_session_outcome_data(self) -> dict:
        outcome_dir = self.repo_path / ".agent_relay" / "session_outcomes"
        outcome_paths = sorted(outcome_dir.glob("*.json"))
        self.assertTrue(outcome_paths)
        return json.loads(outcome_paths[-1].read_text(encoding="utf-8"))

    def _write_completion_agent(self, filename: str) -> Path:
        agent_script = self.root / filename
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
                        feature["status"] = "completed"
                        feature["passes"] = True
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
        return agent_script

    def _write_extension_module(self, module_name: str, source: str) -> Path:
        module_path = self.root / f"{module_name}.py"
        module_path.write_text(textwrap.dedent(source).strip() + "\n", encoding="utf-8")
        if not self._added_sys_path:
            sys.path.insert(0, str(self.root))
            self._added_sys_path = True
        self._extension_modules.add(module_name)
        sys.modules.pop(module_name, None)
        importlib.invalidate_caches()
        return module_path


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

    def test_validate_script_blocks_relative_path_outside_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            script_path = repo_path / "init.sh"
            script_path.write_text(
                "#!/usr/bin/env bash\nset -euo pipefail\ncat ../outside.txt\n",
                encoding="utf-8",
            )

            with self.assertRaises(SecurityError):
                validate_script(script_path, repo_path)


if __name__ == "__main__":
    unittest.main()

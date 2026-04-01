"""Anthropic-style repository harness with initializer and coding sessions."""

from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from core.logger import setup_logger
from core.repo_artifacts import (
    FeatureCatalog,
    FeatureItem,
    RepoArtifacts,
    build_feature_catalog,
    session_timestamp,
)
from core.security import SecurityError, run_validated_script


@dataclass
class InitializationResult:
    """Result of harness initialization."""

    repo_path: Path
    feature_count: int
    commit_created: bool


@dataclass
class SessionOutcome:
    """Outcome of a single coding session."""

    session_id: str
    feature_id: str | None
    status: str
    message: str
    prompt_path: Path | None
    smoke_test_passed: bool
    commit_created: bool


@dataclass
class HarnessStatus:
    """User-facing repository status summary."""

    repo_path: Path
    total_features: int
    passed_features: int
    remaining_features: int
    next_feature: FeatureItem | None
    recent_progress: str
    recent_git_log: str
    smoke_test_passed: bool | None


class RepositoryHarness:
    """Repository-scoped Anthropic-style harness."""

    def __init__(self, repo_path: Path):
        self.repo_path = Path(repo_path).resolve()
        self.artifacts = RepoArtifacts(self.repo_path)
        self.logger = setup_logger(
            "RepositoryHarness", self.artifacts.internal_dir / "logs"
        )
        self.agent_command = os.getenv("AGENT_HARNESS_AGENT_COMMAND")

    def initialize(self, goal_file: Path) -> InitializationResult:
        """Initialize the repository with harness artifacts."""
        goal_path = Path(goal_file).resolve()
        if not goal_path.exists():
            raise FileNotFoundError(f"Goal file not found: {goal_path}")

        self.artifacts.ensure_repo()
        spec_text = goal_path.read_text(encoding="utf-8")
        catalog = build_feature_catalog(spec_text)

        self.artifacts.write_project_spec(spec_text)
        self.artifacts.save_feature_catalog(catalog)
        self.artifacts.write_init_script(self._build_init_commands())
        self.artifacts.append_progress_entry(
            title="Harness initialized",
            summary=(
                f"Created {catalog.counts()['total']} tracked features from "
                f"{goal_path.name}."
            ),
            verification="Initializer artifacts were generated.",
            risks="Feature list is heuristic and may need manual refinement.",
            next_step=(
                "Run the coding session harness to pick the next unfinished feature."
            ),
        )

        commit_created = self._initialize_git_baseline()
        return InitializationResult(
            repo_path=self.repo_path,
            feature_count=catalog.counts()["total"],
            commit_created=commit_created,
        )

    def run(self, max_sessions: int = 1) -> list[SessionOutcome]:
        """Run one or more coding sessions."""
        self.artifacts.ensure_repo()
        self.artifacts.validate_required_files()

        outcomes: list[SessionOutcome] = []
        for _ in range(max_sessions):
            outcome = self.run_session()
            outcomes.append(outcome)
            if outcome.status != "completed":
                break
        return outcomes

    def run_session(self) -> SessionOutcome:
        """Run a single coding session."""
        session_id = session_timestamp()
        catalog = self.artifacts.load_feature_catalog()
        next_feature = catalog.next_pending_feature()

        baseline_result = self._run_smoke_test()
        baseline_ok = baseline_result.returncode == 0

        if not baseline_ok:
            self.artifacts.append_progress_entry(
                title="Baseline blocked",
                session_id=session_id,
                summary="Smoke test failed before new work began.",
                verification=self._format_process_summary(baseline_result),
                risks="Repository baseline is broken; new feature work was skipped.",
                next_step="Repair the baseline and rerun the session harness.",
            )
            commit_created = self._commit_if_dirty(
                "agent-harness: record blocked baseline session"
            )
            return SessionOutcome(
                session_id=session_id,
                feature_id=None,
                status="blocked",
                message="Baseline smoke test failed.",
                prompt_path=None,
                smoke_test_passed=False,
                commit_created=commit_created,
            )

        if next_feature is None:
            self.artifacts.append_progress_entry(
                title="All tracked features passing",
                session_id=session_id,
                summary="No unfinished feature remains in feature_list.json.",
                verification="Smoke test passed.",
                risks="Manual review may still decide to add more features.",
                next_step="Review the feature list and expand it if the product scope changed.",
            )
            commit_created = self._commit_if_dirty(
                "agent-harness: confirm all tracked features passing"
            )
            return SessionOutcome(
                session_id=session_id,
                feature_id=None,
                status="complete",
                message="No unfinished feature remains.",
                prompt_path=None,
                smoke_test_passed=True,
                commit_created=commit_created,
            )

        prompt_path = self.artifacts.write_session_prompt(
            session_id,
            self._build_session_prompt(session_id, next_feature),
        )

        agent_executed = False
        agent_error: Optional[str] = None
        if self.agent_command:
            try:
                self._run_agent_command(prompt_path, next_feature)
                agent_executed = True
            except subprocess.CalledProcessError as exc:
                agent_error = self._format_process_summary(exc)
            except ValueError as exc:
                agent_error = str(exc)
        else:
            agent_error = (
                "AGENT_HARNESS_AGENT_COMMAND is not configured; only the session prompt "
                "was generated."
            )

        verification_result = self._run_smoke_test()
        verification_ok = verification_result.returncode == 0
        catalog = self.artifacts.load_feature_catalog()
        current_feature = catalog.get_feature(next_feature.id) or next_feature
        feature_passed = current_feature.passes

        if agent_executed and verification_ok and feature_passed:
            status = "completed"
            message = f"Feature {current_feature.id} passed verification."
            risks = "None recorded."
            next_step = "Pick the next unfinished feature in the next session."
        elif verification_ok and not agent_executed:
            status = "pending_agent"
            message = "Session prompt generated but no agent command was executed."
            risks = "No implementation occurred during this session."
            next_step = (
                "Configure AGENT_HARNESS_AGENT_COMMAND and rerun the harness."
            )
        else:
            status = "needs_attention"
            message = (
                f"Feature {current_feature.id} did not reach a verified passing state."
            )
            risks = "The selected feature is still failing or the repo baseline regressed."
            next_step = (
                "Inspect the session prompt, progress notes, and smoke test output "
                "before rerunning."
            )

        verification_summary = self._format_process_summary(verification_result)
        if agent_error:
            verification_summary = (
                f"{verification_summary}\nAgent execution note: {agent_error}"
            )

        self.artifacts.append_progress_entry(
            title=f"Session {status}",
            session_id=session_id,
            feature_id=current_feature.id,
            summary=message,
            verification=verification_summary,
            risks=risks,
            next_step=next_step,
        )

        commit_message = (
            f"agent-harness: {current_feature.id} "
            f"{self._slugify_description(current_feature.description)}"
        )
        commit_created = self._commit_if_dirty(commit_message)

        return SessionOutcome(
            session_id=session_id,
            feature_id=current_feature.id,
            status=status,
            message=message,
            prompt_path=prompt_path,
            smoke_test_passed=verification_ok,
            commit_created=commit_created,
        )

    def status(self) -> HarnessStatus:
        """Return current harness status for the repository."""
        self.artifacts.ensure_repo()
        self.artifacts.validate_required_files()
        catalog = self.artifacts.load_feature_catalog()
        counts = catalog.counts()
        smoke_result = self._run_smoke_test()
        return HarnessStatus(
            repo_path=self.repo_path,
            total_features=counts["total"],
            passed_features=counts["passed"],
            remaining_features=counts["remaining"],
            next_feature=catalog.next_pending_feature(),
            recent_progress=self.artifacts.read_recent_progress(),
            recent_git_log=self._git_log(limit=5),
            smoke_test_passed=smoke_result.returncode == 0,
        )

    def _build_init_commands(self) -> list[str]:
        """Create a deterministic init script for the target repo."""
        commands = ["pwd", "git status --short"]

        makefile_path = self.repo_path / "Makefile"
        if makefile_path.exists():
            makefile_text = makefile_path.read_text(encoding="utf-8")
            if "\nsmoke:" in f"\n{makefile_text}":
                commands.append("make smoke")
                return commands

        if (self.repo_path / "tests").exists():
            commands.append("python3 -m unittest discover -s tests")
            return commands

        if (self.repo_path / "package.json").exists():
            commands.append("npm test")
            return commands

        commands.append("echo No automated smoke test detected - baseline inspection only.")
        return commands

    def _build_session_prompt(self, session_id: str, feature: FeatureItem) -> str:
        """Build the session prompt used by an external coding agent."""
        recent_progress = self.artifacts.read_recent_progress()
        git_log = self._git_log(limit=10)

        return f"""
# Coding Session {session_id}

You are continuing work on a repository from a fresh context window.

## Repo
- Working directory: {self.repo_path}
- Project spec: {self.artifacts.project_spec_path}
- Feature list: {self.artifacts.feature_list_path}
- Progress notes: {self.artifacts.progress_path}
- Init script: {self.artifacts.init_script_path}

## Bearings
1. Run `pwd`.
2. Read `claude-progress.txt`, `feature_list.json`, and the recent git log.
3. Read and run `init.sh` before starting new work.
4. If the smoke test fails, repair the baseline first and do not start new feature work.

## Selected Feature
- ID: {feature.id}
- Priority: {feature.priority}
- Description: {feature.description}

### Verification Steps
{os.linesep.join(f"- {step}" for step in feature.steps)}

## Hard Rules
1. Work on this feature only, except for prerequisite bug fixes exposed by verification.
2. Do not mark `passes` to `true` until verification succeeds.
3. Update `claude-progress.txt` with what changed, how you verified it, remaining risks, and the next step.
4. Leave the repository in a clean state suitable for the next session.
5. Create a descriptive git commit before finishing.

## Recent Progress
{recent_progress or "(no prior progress notes)"}

## Recent Git Log
{git_log or "(no git history yet)"}
""".strip()

    def _run_smoke_test(self) -> subprocess.CompletedProcess:
        """Run the repository init/smoke script."""
        return run_validated_script(self.artifacts.init_script_path, self.repo_path)

    def _run_agent_command(self, prompt_path: Path, feature: FeatureItem) -> None:
        """Invoke the configured external coding agent."""
        if not self.agent_command:
            raise ValueError("AGENT_HARNESS_AGENT_COMMAND is not configured.")

        formatted = self.agent_command.format(
            repo_path=str(self.repo_path),
            prompt_path=str(prompt_path),
            feature_id=feature.id,
            feature_description=feature.description,
        )
        args = shlex.split(formatted)
        if not args:
            raise ValueError("AGENT_HARNESS_AGENT_COMMAND resolved to an empty command.")

        subprocess.run(
            args,
            cwd=self.repo_path,
            check=True,
            env={**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/agent_harness_pyc"},
        )

    def _initialize_git_baseline(self) -> bool:
        """Ensure the target repo has a git baseline commit for the harness artifacts."""
        if not (self.repo_path / ".git").exists():
            self._git(["init"])

        self._ensure_git_identity()
        self._git(["add", "project_spec.md", "feature_list.json", "claude-progress.txt", "init.sh"])

        if not self._repo_is_dirty():
            return False

        self._git(["commit", "-m", "Initialize agent harness scaffolding"])
        return True

    def _ensure_git_identity(self) -> None:
        """Set a local git identity if the repository does not have one yet."""
        name = self._git_optional(["config", "user.name"])
        email = self._git_optional(["config", "user.email"])
        if not name:
            self._git(["config", "user.name", "Agent Harness"])
        if not email:
            self._git(["config", "user.email", "agent-harness@example.invalid"])

    def _commit_if_dirty(self, message: str) -> bool:
        """Commit repository changes if there are any."""
        if not self._repo_is_dirty():
            return False
        self._ensure_git_identity()
        self._git(["add", "-A"])
        if not self._repo_is_dirty():
            return False
        self._git(["commit", "-m", message])
        return True

    def _repo_is_dirty(self) -> bool:
        """Return True when the git worktree has staged or unstaged changes."""
        status = self._git_optional(["status", "--short"])
        return bool(status.strip())

    def _git_log(self, limit: int) -> str:
        """Return recent git log output."""
        return self._git_optional(["log", "--oneline", f"-{limit}"])

    def _git(self, args: list[str]) -> str:
        """Run a git command in the target repository."""
        process = subprocess.run(
            ["git", *args],
            cwd=self.repo_path,
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/agent_harness_pyc"},
        )
        return process.stdout.strip()

    def _git_optional(self, args: list[str]) -> str:
        """Run a git command and return empty string on failure."""
        process = subprocess.run(
            ["git", *args],
            cwd=self.repo_path,
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/agent_harness_pyc"},
        )
        if process.returncode != 0:
            return ""
        return process.stdout.strip()

    @staticmethod
    def _format_process_summary(process: subprocess.CompletedProcess | subprocess.CalledProcessError) -> str:
        """Build a short stdout/stderr summary."""
        stdout = getattr(process, "stdout", "") or ""
        stderr = getattr(process, "stderr", "") or ""
        stdout_tail = stdout.strip().splitlines()[-5:]
        stderr_tail = stderr.strip().splitlines()[-5:]
        parts = [f"returncode={process.returncode}"]
        if stdout_tail:
            parts.append("stdout=" + " | ".join(stdout_tail))
        if stderr_tail:
            parts.append("stderr=" + " | ".join(stderr_tail))
        return "; ".join(parts)

    @staticmethod
    def _slugify_description(description: str, max_words: int = 8) -> str:
        """Generate a short commit suffix from a feature description."""
        words = description.strip().split()
        if not words:
            return "session-update"
        return " ".join(words[:max_words])

"""Git operations for repository-scoped harness sessions."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Iterable


DEFAULT_INTERNAL_EXCLUDES = (".agent_relay/", ".agent_harness/")
PROCESS_ENV = {**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/agent_relay_pyc"}


class RepositoryGitOps:
    """Encapsulate all git interactions for a target repository."""

    def __init__(
        self,
        repo_path: Path,
        internal_excludes: tuple[str, ...] = DEFAULT_INTERNAL_EXCLUDES,
    ):
        self.repo_path = Path(repo_path).resolve()
        self.internal_excludes = internal_excludes

    def initialize_baseline(
        self,
        tracked_paths: Iterable[str],
        message: str,
    ) -> bool:
        """Ensure the target repo has a git baseline commit for harness files."""
        if not (self.repo_path / ".git").exists():
            self.run(["init"])

        tracked = list(tracked_paths)
        self.ensure_internal_excludes()
        self.ensure_identity()
        self.run(["add", "--", *tracked])

        if not self.optional(["diff", "--cached", "--name-only", "--", *tracked]).strip():
            return False

        self.run(["commit", "-m", message, "--", *tracked])
        return True

    def ensure_identity(self) -> None:
        """Set a local git identity if the repository does not have one yet."""
        name = self.optional(["config", "user.name"])
        email = self.optional(["config", "user.email"])
        if not name:
            self.run(["config", "user.name", "Agent Relay Harness"])
        if not email:
            self.run(["config", "user.email", "agent-relay@example.invalid"])

    def ensure_internal_excludes(self) -> None:
        """Keep internal harness files out of normal user commits."""
        git_dir = self.repo_path / ".git"
        if not git_dir.exists():
            return

        exclude_path = git_dir / "info" / "exclude"
        exclude_path.parent.mkdir(parents=True, exist_ok=True)
        existing = exclude_path.read_text(encoding="utf-8") if exclude_path.exists() else ""
        existing_lines = set(existing.splitlines())
        missing_patterns = [
            pattern for pattern in self.internal_excludes if pattern not in existing_lines
        ]
        if not missing_patterns:
            return

        prefix = ""
        if existing and not existing.endswith("\n"):
            prefix = "\n"
        with exclude_path.open("a", encoding="utf-8") as handle:
            handle.write(prefix + "\n".join(missing_patterns) + "\n")

    def commit_if_dirty(self, message: str) -> bool:
        """Commit repository changes if there are any."""
        dirty_paths = self.dirty_paths()
        if not dirty_paths:
            return False

        self.ensure_identity()
        self.run(["add", "-A", "--", *dirty_paths])
        if not self.optional(["diff", "--cached", "--name-only", "--", *dirty_paths]).strip():
            return False

        self.run(["commit", "-m", message, "--", *dirty_paths])
        return True

    def repo_is_dirty(self) -> bool:
        """Return True when the worktree has staged or unstaged changes."""
        return bool(self.dirty_paths())

    def dirty_paths(self) -> list[str]:
        """Return changed paths from git status, including renames and deletions."""
        process = subprocess.run(
            ["git", "status", "--porcelain", "-z"],
            cwd=self.repo_path,
            check=False,
            capture_output=True,
            text=True,
            env=PROCESS_ENV,
        )
        if process.returncode != 0 or not process.stdout:
            return []

        entries = process.stdout.split("\0")
        paths: list[str] = []
        index = 0
        while index < len(entries):
            entry = entries[index]
            if not entry:
                break

            status = entry[:2]
            path = entry[3:]
            if path:
                paths.append(path)
            index += 1

            if "R" in status or "C" in status:
                if index < len(entries) and entries[index]:
                    paths.append(entries[index])
                index += 1

        return sorted(set(paths))

    def git_log(self, limit: int) -> str:
        """Return recent git log output."""
        return self.optional(["log", "--oneline", f"-{limit}"])

    def run(self, args: list[str]) -> str:
        """Run a git command in the target repository."""
        process = subprocess.run(
            ["git", *args],
            cwd=self.repo_path,
            check=True,
            capture_output=True,
            text=True,
            env=PROCESS_ENV,
        )
        return process.stdout.strip()

    def optional(self, args: list[str]) -> str:
        """Run a git command and return an empty string on failure."""
        process = subprocess.run(
            ["git", *args],
            cwd=self.repo_path,
            check=False,
            capture_output=True,
            text=True,
            env=PROCESS_ENV,
        )
        if process.returncode != 0:
            return ""
        return process.stdout.strip()

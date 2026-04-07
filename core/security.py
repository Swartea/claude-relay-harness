"""Safety checks for repository-scoped command execution."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path


ALLOWED_COMMANDS = {
    "pwd",
    "git",
    "python",
    "python3",
    "pytest",
    "npm",
    "node",
    "make",
    "echo",
    "ls",
    "cat",
    "head",
    "tail",
    "wc",
    "grep",
    "rg",
    "find",
    "sed",
}

DESTRUCTIVE_GIT_SUBCOMMANDS = {
    "clean",
    "checkout",
    "restore",
    "reset",
    "rebase",
    "am",
    "apply",
}

BLOCKED_SHELL_TOKENS = ("&&", "||", ";", "|", "$(", "`", ">", "<")


class SecurityError(ValueError):
    """Raised when a command or path violates harness policy."""


def ensure_within_repo(path: Path, repo_path: Path) -> Path:
    """Ensure a path stays within the repository root."""
    resolved_repo = Path(repo_path).resolve()
    resolved_path = Path(path).resolve()
    try:
        resolved_path.relative_to(resolved_repo)
    except ValueError as exc:
        raise SecurityError(
            f"Path '{resolved_path}' is outside the repository '{resolved_repo}'."
        ) from exc
    return resolved_path


def _looks_like_path_token(token: str, repo_path: Path) -> bool:
    """Return True when a command token should be treated as a path."""
    if token.startswith("/"):
        return True
    if token in {".", ".."}:
        return True
    if token.startswith("./") or token.startswith("../"):
        return True
    if "/" in token:
        return True
    return (Path(repo_path) / token).exists()


def validate_command(command: str, repo_path: Path) -> list[str]:
    """Validate a simple shell command."""
    stripped = command.strip()
    repo_root = Path(repo_path)
    if not stripped:
        raise SecurityError("Empty commands are not allowed.")

    if any(token in stripped for token in BLOCKED_SHELL_TOKENS):
        raise SecurityError(
            f"Command '{command}' contains shell control operators that are not allowed."
        )

    tokens = shlex.split(stripped)
    if not tokens:
        raise SecurityError("Empty commands are not allowed.")

    executable = Path(tokens[0]).name
    if executable not in ALLOWED_COMMANDS:
        raise SecurityError(f"Command '{executable}' is not in the allowlist.")

    if executable == "git" and len(tokens) > 1:
        subcommand = tokens[1]
        if subcommand in DESTRUCTIVE_GIT_SUBCOMMANDS:
            raise SecurityError(
                f"Git subcommand '{subcommand}' is blocked by the harness policy."
            )

    for token in tokens[1:]:
        if token.startswith("-") or not _looks_like_path_token(token, repo_root):
            continue
        if token.startswith("/"):
            ensure_within_repo(Path(token), repo_root)
            continue
        ensure_within_repo(repo_root / token, repo_root)

    return tokens


def validate_script(script_path: Path, repo_path: Path) -> None:
    """Validate each effective line in a repo-local script."""
    ensure_within_repo(Path(script_path), Path(repo_path))
    for raw_line in Path(script_path).read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("set "):
            continue
        validate_command(line, repo_path)


def run_validated_command(command: str, repo_path: Path) -> subprocess.CompletedProcess:
    """Validate and run a single allowlisted command within the repository."""
    tokens = validate_command(command, repo_path)
    return subprocess.run(
        tokens,
        cwd=Path(repo_path).resolve(),
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/agent_harness_pyc"},
    )


def run_validated_script(script_path: Path, repo_path: Path) -> subprocess.CompletedProcess:
    """Run a validated repository-local script."""
    validate_script(script_path, repo_path)
    return subprocess.run(
        ["bash", str(Path(script_path).resolve())],
        cwd=Path(repo_path).resolve(),
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/agent_harness_pyc"},
    )

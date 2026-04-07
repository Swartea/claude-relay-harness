"""Baseline and work-item verification helpers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess

from .security import run_validated_command, run_validated_script


def format_process_summary(
    process: subprocess.CompletedProcess | subprocess.CalledProcessError,
) -> str:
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


@dataclass
class VerificationReport:
    """Summary of one or more verification commands."""

    command_summaries: list[str]
    passed: bool

    def summary(self) -> str:
        """Render a compact verification summary."""
        if not self.command_summaries:
            return "No work-item verification commands were configured."
        return "\n".join(self.command_summaries)


def detect_default_verification_commands(repo_path: Path) -> list[str]:
    """Return default verification commands based on repository contents."""
    repo_path = Path(repo_path).resolve()
    makefile_path = repo_path / "Makefile"
    if makefile_path.exists():
        makefile_text = makefile_path.read_text(encoding="utf-8")
        if "\nsmoke:" in f"\n{makefile_text}":
            return ["make smoke"]

    if (repo_path / "tests").exists():
        return ["python3 -m unittest discover -s tests"]

    if (repo_path / "package.json").exists():
        return ["npm test"]

    return ["echo No automated verifier detected - baseline inspection only."]


def build_init_commands(repo_path: Path) -> list[str]:
    """Create a deterministic baseline script for the target repository."""
    return ["pwd", "git status --short", *detect_default_verification_commands(repo_path)]


def run_baseline_smoke_test(script_path: Path, repo_path: Path) -> subprocess.CompletedProcess:
    """Run the repository baseline smoke script."""
    return run_validated_script(script_path, repo_path)


def run_work_item_verification(
    commands: list[str],
    repo_path: Path,
) -> VerificationReport:
    """Run the configured work-item verification commands."""
    if not commands:
        return VerificationReport(
            command_summaries=["No work-item verification commands were configured."],
            passed=True,
        )

    command_summaries: list[str] = []
    for command in commands:
        process = run_validated_command(command, repo_path)
        command_summaries.append(f"{command}: {format_process_summary(process)}")
        if process.returncode != 0:
            return VerificationReport(command_summaries=command_summaries, passed=False)

    return VerificationReport(command_summaries=command_summaries, passed=True)

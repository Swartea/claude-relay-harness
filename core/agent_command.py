"""Execution wrapper for external coding agent commands."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

from .repo_artifacts import FeatureItem


PROCESS_ENV = {**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/agent_harness_pyc"}


class AgentCommandRunner:
    """Format and invoke the configured external coding agent."""

    def __init__(self, repo_path: Path, command_template: str | None):
        self.repo_path = Path(repo_path).resolve()
        self.command_template = command_template

    def is_configured(self) -> bool:
        """Return True when an agent command template is configured."""
        return bool(self.command_template)

    def run(self, prompt_path: Path, feature: FeatureItem) -> None:
        """Invoke the configured external coding agent."""
        if not self.command_template:
            raise ValueError("AGENT_HARNESS_AGENT_COMMAND is not configured.")

        formatted = self.command_template.format(
            repo_path=str(self.repo_path),
            prompt_path=str(prompt_path),
            feature_id=feature.id,
            feature_title=feature.title,
            feature_description=feature.description,
            work_item_id=feature.id,
            work_item_title=feature.title,
            work_item_description=feature.description,
        )
        args = shlex.split(formatted)
        if not args:
            raise ValueError("AGENT_HARNESS_AGENT_COMMAND resolved to an empty command.")

        subprocess.run(
            args,
            cwd=self.repo_path,
            check=True,
            env=PROCESS_ENV,
        )

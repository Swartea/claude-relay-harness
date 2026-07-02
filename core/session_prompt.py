"""Prompt construction helpers for coding sessions."""

from __future__ import annotations

import os
from pathlib import Path

from .extensions import SessionContract
from .repo_artifacts import FeatureItem, RepoArtifacts


def build_session_prompt(
    *,
    session_id: str,
    repo_path: Path,
    artifacts: RepoArtifacts,
    feature: FeatureItem,
    recent_progress: str,
    recent_git_log: str,
    contract: SessionContract | None = None,
) -> str:
    """Build the session prompt used by an external coding agent."""
    contract_section = ""
    if contract:
        contract_section = f"""

## Session Contract

### Goal
- {contract.goal}

### Completion Conditions
{os.linesep.join(f"- {item}" for item in contract.completion_conditions)}

### Verification Commands
{os.linesep.join(f"- `{command}`" for command in contract.verification_commands)}

### Out Of Scope
{os.linesep.join(f"- {item}" for item in contract.out_of_scope)}
"""

    verification_commands = feature.verification_commands or [
        "No work-item verification commands are configured."
    ]

    return f"""
# Coding Session {session_id}

You are continuing work on a repository from a fresh context window.

## Repo
- Working directory: {repo_path}
- Project spec: {artifacts.project_spec_path}
- Feature list: {artifacts.feature_list_path}
- Progress notes: {artifacts.progress_path}
- Init script: {artifacts.init_script_path}

## Bearings
1. Run `pwd`.
2. Read `agent-progress.txt`, `feature_list.json`, and the recent git log.
3. Read and run `init.sh` before starting new work.
4. If the smoke test fails, repair the baseline first and do not start new feature work.

## Selected Work Item
- ID: {feature.id}
- Title: {feature.title}
- Priority: {feature.priority}
- Description: {feature.description}
- Current status: {feature.status}

### Acceptance Criteria
{os.linesep.join(f"- {item}" for item in feature.acceptance_criteria)}

### Verification Commands
{os.linesep.join(f"- `{command}`" for command in verification_commands)}
{contract_section.rstrip()}

## Hard Rules
1. Work on this work item only, except for prerequisite bug fixes exposed by verification.
2. Do not edit `feature_list.json` to mark completion; the harness updates work item state after verification.
3. Do not edit `agent-progress.txt`; the harness records progress after the session.
4. Leave implementation changes in the working tree for the harness to verify and commit.
5. Do not create a git commit; the harness creates the session commit after QA passes.

## Recent Progress
{recent_progress or "(no prior progress notes)"}

## Recent Git Log
{recent_git_log or "(no git history yet)"}
""".strip()


def slugify_description(description: str, max_words: int = 8) -> str:
    """Generate a short commit suffix from a description."""
    words = description.strip().split()
    if not words:
        return "session-update"
    return " ".join(words[:max_words])

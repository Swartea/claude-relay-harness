"""Repository-scoped artifacts for the single-repo development harness."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


PROJECT_SPEC_FILENAME = "project_spec.md"
FEATURE_LIST_FILENAME = "feature_list.json"
PROGRESS_FILENAME = "agent-progress.txt"
LEGACY_PROGRESS_FILENAME = "claude-progress.txt"
INIT_SCRIPT_FILENAME = "init.sh"
INTERNAL_DIRNAME = ".agent_relay"
LEGACY_INTERNAL_DIRNAME = ".agent_harness"
SESSION_PROMPTS_DIRNAME = "session_prompts"
SESSION_OUTCOMES_DIRNAME = "session_outcomes"


WORK_ITEM_PENDING = "pending"
WORK_ITEM_IN_PROGRESS = "in_progress"
WORK_ITEM_COMPLETED = "completed"
WORK_ITEM_BLOCKED = "blocked"
WORK_ITEM_FAILED = "failed"
VALID_WORK_ITEM_STATUSES = {
    WORK_ITEM_PENDING,
    WORK_ITEM_IN_PROGRESS,
    WORK_ITEM_COMPLETED,
    WORK_ITEM_BLOCKED,
    WORK_ITEM_FAILED,
}


def utc_timestamp() -> str:
    """Return an ISO-8601 timestamp in UTC."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def session_timestamp() -> str:
    """Return a compact timestamp suitable for session ids."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


@dataclass
class FeatureItem:
    """Single work item tracked by the harness.

    The file name remains ``feature_list.json`` for compatibility, but each item
    is now structured as an executable work item with explicit acceptance and
    verification fields.
    """

    id: str
    priority: int
    title: str
    description: str
    acceptance_criteria: list[str]
    verification_commands: list[str] = field(default_factory=list)
    status: str = WORK_ITEM_PENDING
    notes: str | None = None
    last_updated: str | None = None

    @property
    def steps(self) -> list[str]:
        """Return legacy ``steps`` compatibility view."""
        return list(self.acceptance_criteria)

    @property
    def passes(self) -> bool:
        """Return legacy ``passes`` compatibility view."""
        return self.status == WORK_ITEM_COMPLETED

    @passes.setter
    def passes(self, value: bool) -> None:
        """Map legacy ``passes`` writes onto the structured status field."""
        self.status = WORK_ITEM_COMPLETED if value else WORK_ITEM_PENDING

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "priority": self.priority,
            "title": self.title,
            "description": self.description,
            "acceptance_criteria": self.acceptance_criteria,
            "verification_commands": self.verification_commands,
            "status": self.status,
            "steps": self.steps,
            "passes": self.passes,
            "notes": self.notes,
            "last_updated": self.last_updated,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "FeatureItem":
        raw_status = data.get("status")
        if bool(data.get("passes", False)):
            raw_status = WORK_ITEM_COMPLETED
        elif raw_status is None:
            raw_status = WORK_ITEM_PENDING
        normalized_status = str(raw_status).lower()
        if normalized_status not in VALID_WORK_ITEM_STATUSES:
            normalized_status = WORK_ITEM_PENDING

        description = data["description"]
        acceptance_criteria = list(
            data.get("acceptance_criteria") or data.get("steps") or []
        )
        if not acceptance_criteria:
            acceptance_criteria = [
                f"Implement the repository change required for '{description}'.",
                "Keep the repository baseline passing after the change.",
                "Record the result in progress notes and leave the repo clean.",
            ]

        return cls(
            id=data["id"],
            priority=int(data["priority"]),
            title=data.get("title") or _title_from_description(description),
            description=description,
            acceptance_criteria=acceptance_criteria,
            verification_commands=list(data.get("verification_commands", [])),
            status=normalized_status,
            notes=data.get("notes"),
            last_updated=data.get("last_updated"),
        )


@dataclass
class FeatureCatalog:
    """Persistent work item list for a repository."""

    version: int = 2
    generated_at: str = field(default_factory=utc_timestamp)
    project_summary: str = ""
    features: list[FeatureItem] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "generated_at": self.generated_at,
            "project_summary": self.project_summary,
            "features": [feature.to_dict() for feature in self.features],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "FeatureCatalog":
        return cls(
            version=int(data.get("version", 1)),
            generated_at=data.get("generated_at", utc_timestamp()),
            project_summary=data.get("project_summary", ""),
            features=[
                FeatureItem.from_dict(feature)
                for feature in data.get("features", [])
            ],
        )

    def sorted_features(self) -> list[FeatureItem]:
        """Return features ordered by priority and id."""
        return sorted(self.features, key=lambda item: (-item.priority, item.id))

    def next_pending_feature(self) -> FeatureItem | None:
        """Return the next unfinished work item."""
        for feature in self.sorted_features():
            if not feature.passes:
                return feature
        return None

    def get_feature(self, feature_id: str) -> FeatureItem | None:
        """Return a feature by id."""
        for feature in self.features:
            if feature.id == feature_id:
                return feature
        return None

    def counts(self) -> dict[str, int]:
        """Return aggregate completion counts."""
        passed = sum(1 for feature in self.features if feature.passes)
        in_progress = sum(
            1 for feature in self.features if feature.status == WORK_ITEM_IN_PROGRESS
        )
        total = len(self.features)
        return {
            "total": total,
            "passed": passed,
            "remaining": total - passed,
            "in_progress": in_progress,
        }


class RepoArtifacts:
    """Repository-scoped paths and persistence helpers."""

    def __init__(self, repo_path: Path):
        self.repo_path = Path(repo_path).resolve()

    @property
    def project_spec_path(self) -> Path:
        return self.repo_path / PROJECT_SPEC_FILENAME

    @property
    def feature_list_path(self) -> Path:
        return self.repo_path / FEATURE_LIST_FILENAME

    @property
    def progress_path(self) -> Path:
        return self.repo_path / PROGRESS_FILENAME

    @property
    def legacy_progress_path(self) -> Path:
        return self.repo_path / LEGACY_PROGRESS_FILENAME

    @property
    def init_script_path(self) -> Path:
        return self.repo_path / INIT_SCRIPT_FILENAME

    @property
    def internal_dir(self) -> Path:
        return self.repo_path / INTERNAL_DIRNAME

    @property
    def legacy_internal_dir(self) -> Path:
        return self.repo_path / LEGACY_INTERNAL_DIRNAME

    @property
    def session_prompts_dir(self) -> Path:
        return self.internal_dir / SESSION_PROMPTS_DIRNAME

    @property
    def session_outcomes_dir(self) -> Path:
        return self.internal_dir / SESSION_OUTCOMES_DIRNAME

    @property
    def legacy_session_outcomes_dir(self) -> Path:
        return self.legacy_internal_dir / SESSION_OUTCOMES_DIRNAME

    def ensure_repo(self) -> None:
        """Ensure the repository path exists."""
        self.repo_path.mkdir(parents=True, exist_ok=True)
        self.internal_dir.mkdir(parents=True, exist_ok=True)
        self.session_prompts_dir.mkdir(parents=True, exist_ok=True)
        self.session_outcomes_dir.mkdir(parents=True, exist_ok=True)

    def write_project_spec(self, spec_text: str) -> None:
        """Write the project specification."""
        self.project_spec_path.write_text(spec_text.strip() + "\n", encoding="utf-8")

    def read_project_spec(self) -> str:
        """Read the project specification."""
        return self.project_spec_path.read_text(encoding="utf-8")

    def save_feature_catalog(self, catalog: FeatureCatalog) -> None:
        """Persist the feature catalog."""
        self.feature_list_path.write_text(
            json.dumps(catalog.to_dict(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def load_feature_catalog(self) -> FeatureCatalog:
        """Load the persisted feature catalog."""
        data = json.loads(self.feature_list_path.read_text(encoding="utf-8"))
        return FeatureCatalog.from_dict(data)

    def append_progress_entry(
        self,
        *,
        title: str,
        summary: str,
        verification: str,
        risks: str,
        next_step: str,
        feature_id: str | None = None,
        session_id: str | None = None,
        qa_summary: str | None = None,
    ) -> None:
        """Append a structured progress entry."""
        lines = [
            f"## {utc_timestamp()} | {title}",
            f"- Session: {session_id or 'n/a'}",
            f"- Feature: {feature_id or 'n/a'}",
            f"- Summary: {summary}",
            f"- QA: {qa_summary or 'overall=not_run; failure_stage=n/a'}",
            f"- Verification: {verification}",
            f"- Risks: {risks}",
            f"- Next: {next_step}",
            "",
        ]
        with self.progress_path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines))

    def read_recent_progress(self, max_lines: int = 60) -> str:
        """Return a tail excerpt from the progress file."""
        path = self.progress_path
        if not path.exists() and self.legacy_progress_path.exists():
            path = self.legacy_progress_path
        if not path.exists():
            return ""
        lines = path.read_text(encoding="utf-8").splitlines()
        return "\n".join(lines[-max_lines:])

    def needs_progress_migration(self) -> bool:
        """Return True when only the legacy progress artifact exists."""
        return self.legacy_progress_path.exists() and not self.progress_path.exists()

    def migrate_legacy_progress_file(self) -> bool:
        """Rename the old progress artifact to the new neutral filename."""
        if not self.needs_progress_migration():
            return False
        self.legacy_progress_path.rename(self.progress_path)
        return True

    def write_init_script(self, commands: Iterable[str]) -> None:
        """Write the repo-local init script."""
        lines = ["#!/usr/bin/env bash", "set -euo pipefail", *commands, ""]
        self.init_script_path.write_text("\n".join(lines), encoding="utf-8")
        self.init_script_path.chmod(0o755)

    def write_session_prompt(self, session_id: str, content: str) -> Path:
        """Write a session prompt under the internal workspace."""
        prompt_path = self.session_prompts_dir / f"{session_id}.md"
        prompt_path.write_text(content.strip() + "\n", encoding="utf-8")
        return prompt_path

    def write_session_outcome_data(self, session_id: str, data: dict[str, Any]) -> Path:
        """Persist a structured session outcome under the internal workspace."""
        outcome_path = self.session_outcomes_dir / f"{session_id}.json"
        outcome_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return outcome_path

    def load_latest_session_outcome_data(self) -> dict[str, Any] | None:
        """Load the most recent persisted session outcome."""
        outcome_paths = sorted(self.session_outcomes_dir.glob("*.json"))
        if not outcome_paths and self.legacy_session_outcomes_dir.exists():
            outcome_paths = sorted(self.legacy_session_outcomes_dir.glob("*.json"))
        if not outcome_paths:
            return None
        return json.loads(outcome_paths[-1].read_text(encoding="utf-8"))

    def validate_required_files(self) -> None:
        """Raise if required harness files are missing."""
        missing = [
            path.name
            for path in (
                self.project_spec_path,
                self.feature_list_path,
                self.init_script_path,
            )
            if not path.exists()
        ]
        if not self.progress_path.exists() and not self.legacy_progress_path.exists():
            missing.append(self.progress_path.name)
        if missing:
            raise FileNotFoundError(
                f"Missing harness artifacts in {self.repo_path}: {', '.join(missing)}"
            )


def _normalized_spec_lines(spec_text: str) -> list[str]:
    """Convert markdown-ish text into candidate feature descriptions."""
    candidates: list[str] = []
    for raw_line in spec_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = re.sub(r"^[-*+]\s+", "", line)
        line = re.sub(r"^\d+[.)]\s+", "", line)
        if not line:
            continue
        candidates.append(line)

    if candidates:
        return candidates

    sentence_candidates = [
        sentence.strip()
        for sentence in re.split(r"(?<=[。！？.!?])\s+", spec_text)
        if sentence.strip()
    ]
    return sentence_candidates


def _title_from_description(description: str, max_words: int = 8) -> str:
    """Build a short title for display from a longer description."""
    words = re.split(r"\s+", description.strip())
    title = " ".join(word for word in words if word)[:80].strip()
    if not title:
        return "Untitled work item"
    if len(words) > max_words:
        return " ".join(words[:max_words])
    return title


def build_feature_catalog(
    spec_text: str,
    default_verification_commands: Iterable[str] | None = None,
) -> FeatureCatalog:
    """Generate a deterministic work item catalog from the project spec."""
    raw_items = _normalized_spec_lines(spec_text)
    seen: set[str] = set()
    features: list[FeatureItem] = []
    verification_commands = list(default_verification_commands or [])

    for index, item in enumerate(raw_items, start=1):
        normalized = re.sub(r"\s+", " ", item).strip()
        if len(normalized) < 6 or normalized.lower() in seen:
            continue
        seen.add(normalized.lower())
        features.append(
            FeatureItem(
                id=f"feat-{index:03d}",
                priority=max(1, 100 - index),
                title=_title_from_description(normalized),
                description=normalized,
                acceptance_criteria=[
                    f"The repository behavior required for '{normalized}' is implemented.",
                    "The selected work item passes its configured verification commands.",
                    "Progress notes and git history reflect the completed work item.",
                ],
                verification_commands=verification_commands,
            )
        )

    if not features:
        fallback = "Implement the project specification in incremental, verified steps."
        features.append(
            FeatureItem(
                id="feat-001",
                priority=100,
                title="Incremental verified implementation",
                description=fallback,
                acceptance_criteria=[
                    "Inspect the existing repository baseline.",
                    "Implement the highest-value missing functionality.",
                    "Verify the baseline and leave the repo in a clean state.",
                ],
                verification_commands=verification_commands,
            )
        )

    summary = features[0].title
    return FeatureCatalog(project_summary=summary, features=features)

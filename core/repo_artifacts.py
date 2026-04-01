"""Repository-scoped artifacts for the Anthropic-style harness."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


PROJECT_SPEC_FILENAME = "project_spec.md"
FEATURE_LIST_FILENAME = "feature_list.json"
PROGRESS_FILENAME = "claude-progress.txt"
INIT_SCRIPT_FILENAME = "init.sh"
INTERNAL_DIRNAME = ".agent_harness"
SESSION_PROMPTS_DIRNAME = "session_prompts"


def utc_timestamp() -> str:
    """Return an ISO-8601 timestamp in UTC."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def session_timestamp() -> str:
    """Return a compact timestamp suitable for session ids."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


@dataclass
class FeatureItem:
    """Single end-to-end feature tracked by the harness."""

    id: str
    priority: int
    description: str
    steps: list[str]
    passes: bool = False
    notes: str | None = None
    last_updated: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "priority": self.priority,
            "description": self.description,
            "steps": self.steps,
            "passes": self.passes,
            "notes": self.notes,
            "last_updated": self.last_updated,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "FeatureItem":
        return cls(
            id=data["id"],
            priority=int(data["priority"]),
            description=data["description"],
            steps=list(data.get("steps", [])),
            passes=bool(data.get("passes", False)),
            notes=data.get("notes"),
            last_updated=data.get("last_updated"),
        )


@dataclass
class FeatureCatalog:
    """Persistent feature list for a repository."""

    version: int = 1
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
        """Return the next unfinished feature."""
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
        total = len(self.features)
        return {
            "total": total,
            "passed": passed,
            "remaining": total - passed,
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
    def init_script_path(self) -> Path:
        return self.repo_path / INIT_SCRIPT_FILENAME

    @property
    def internal_dir(self) -> Path:
        return self.repo_path / INTERNAL_DIRNAME

    @property
    def session_prompts_dir(self) -> Path:
        return self.internal_dir / SESSION_PROMPTS_DIRNAME

    def ensure_repo(self) -> None:
        """Ensure the repository path exists."""
        self.repo_path.mkdir(parents=True, exist_ok=True)
        self.internal_dir.mkdir(parents=True, exist_ok=True)
        self.session_prompts_dir.mkdir(parents=True, exist_ok=True)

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
    ) -> None:
        """Append a structured progress entry."""
        lines = [
            f"## {utc_timestamp()} | {title}",
            f"- Session: {session_id or 'n/a'}",
            f"- Feature: {feature_id or 'n/a'}",
            f"- Summary: {summary}",
            f"- Verification: {verification}",
            f"- Risks: {risks}",
            f"- Next: {next_step}",
            "",
        ]
        with self.progress_path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines))

    def read_recent_progress(self, max_lines: int = 60) -> str:
        """Return a tail excerpt from the progress file."""
        if not self.progress_path.exists():
            return ""
        lines = self.progress_path.read_text(encoding="utf-8").splitlines()
        return "\n".join(lines[-max_lines:])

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

    def validate_required_files(self) -> None:
        """Raise if required harness files are missing."""
        missing = [
            path.name
            for path in (
                self.project_spec_path,
                self.feature_list_path,
                self.progress_path,
                self.init_script_path,
            )
            if not path.exists()
        ]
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


def build_feature_catalog(spec_text: str) -> FeatureCatalog:
    """Generate a deterministic feature catalog from the project spec."""
    raw_items = _normalized_spec_lines(spec_text)
    seen: set[str] = set()
    features: list[FeatureItem] = []

    for index, item in enumerate(raw_items, start=1):
        normalized = re.sub(r"\s+", " ", item).strip()
        if len(normalized) < 6 or normalized.lower() in seen:
            continue
        seen.add(normalized.lower())
        features.append(
            FeatureItem(
                id=f"feat-{index:03d}",
                priority=max(1, 100 - index),
                description=normalized,
                steps=[
                    f"Inspect the current code paths related to '{normalized}'.",
                    f"Implement or refine the repo behavior needed for '{normalized}'.",
                    f"Verify '{normalized}' through repository smoke tests or targeted checks.",
                ],
            )
        )

    if not features:
        fallback = "Implement the project specification in incremental, verified steps."
        features.append(
            FeatureItem(
                id="feat-001",
                priority=100,
                description=fallback,
                steps=[
                    "Inspect the existing repository baseline.",
                    "Implement the highest-value missing functionality.",
                    "Verify the baseline and leave the repo in a clean state.",
                ],
            )
        )

    summary = features[0].description
    return FeatureCatalog(project_summary=summary, features=features)

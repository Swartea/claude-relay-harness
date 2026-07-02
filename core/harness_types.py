"""Shared result types for the repository harness."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .repo_artifacts import FeatureItem


QA_RESULT_PASS = "pass"
QA_RESULT_FAIL = "fail"
QA_RESULT_SKIPPED = "skipped"
VALID_QA_RESULTS = {QA_RESULT_PASS, QA_RESULT_FAIL, QA_RESULT_SKIPPED}

QA_STAGE_REPO_DIRTY_CHECK = "repo_dirty_check"
QA_STAGE_BASELINE_PRE = "baseline_pre"
QA_STAGE_AGENT_EXECUTION = "agent_execution"
QA_STAGE_BASELINE_POST = "baseline_post"
QA_STAGE_VERIFIER = "verifier"
QA_STAGE_EVALUATOR = "evaluator"
QA_STAGE_STATE_UPDATE = "state_update"
QA_STAGE_ORDER = (
    QA_STAGE_REPO_DIRTY_CHECK,
    QA_STAGE_BASELINE_PRE,
    QA_STAGE_AGENT_EXECUTION,
    QA_STAGE_BASELINE_POST,
    QA_STAGE_VERIFIER,
    QA_STAGE_EVALUATOR,
    QA_STAGE_STATE_UPDATE,
)


@dataclass
class QAResult:
    """Structured result for one QA stage."""

    stage: str
    result: str
    summary: str

    def to_dict(self) -> dict[str, str]:
        return {
            "stage": self.stage,
            "result": self.result,
            "summary": self.summary,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "QAResult":
        result = str(data.get("result", QA_RESULT_SKIPPED)).lower()
        if result not in VALID_QA_RESULTS:
            result = QA_RESULT_SKIPPED
        return cls(
            stage=str(data.get("stage", "")).strip(),
            result=result,
            summary=str(data.get("summary", "")).strip(),
        )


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
    smoke_test_passed: bool | None
    commit_created: bool
    verification_passed: bool | None = None
    evaluator_result: str | None = None
    qa_passed: bool | None = None
    qa_failure_stage: str | None = None
    qa_results: list[QAResult] | None = None
    failure_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "feature_id": self.feature_id,
            "status": self.status,
            "message": self.message,
            "prompt_path": str(self.prompt_path) if self.prompt_path else None,
            "smoke_test_passed": self.smoke_test_passed,
            "commit_created": self.commit_created,
            "verification_passed": self.verification_passed,
            "evaluator_result": self.evaluator_result,
            "qa_passed": self.qa_passed,
            "qa_failure_stage": self.qa_failure_stage,
            "qa_results": [result.to_dict() for result in self.qa_results or []],
            "failure_reason": self.failure_reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SessionOutcome":
        prompt_path = data.get("prompt_path")
        return cls(
            session_id=str(data.get("session_id", "")),
            feature_id=data.get("feature_id"),
            status=str(data.get("status", "")),
            message=str(data.get("message", "")),
            prompt_path=Path(prompt_path) if prompt_path else None,
            smoke_test_passed=data.get("smoke_test_passed"),
            commit_created=bool(data.get("commit_created", False)),
            verification_passed=data.get("verification_passed"),
            evaluator_result=data.get("evaluator_result"),
            qa_passed=data.get("qa_passed"),
            qa_failure_stage=data.get("qa_failure_stage"),
            qa_results=[
                QAResult.from_dict(result)
                for result in data.get("qa_results", [])
            ],
            failure_reason=data.get("failure_reason"),
        )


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
    last_session_id: str | None = None
    last_session_status: str | None = None
    last_session_feature_id: str | None = None
    last_qa_passed: bool | None = None
    last_qa_failure_stage: str | None = None
    last_qa_summary: str | None = None


def format_qa_summary(
    qa_results: list[QAResult],
    qa_passed: bool | None,
    qa_failure_stage: str | None,
) -> str:
    """Render a compact QA summary for CLI/progress output."""
    overall = (
        "passed"
        if qa_passed is True
        else "failed"
        if qa_passed is False
        else "not_run"
    )
    failure_stage = qa_failure_stage or "n/a"
    parts = [f"overall={overall}", f"failure_stage={failure_stage}"]
    stage_map = {result.stage: result.result for result in qa_results}
    for stage in QA_STAGE_ORDER:
        parts.append(f"{stage}={stage_map.get(stage, QA_RESULT_SKIPPED)}")
    return "; ".join(parts)

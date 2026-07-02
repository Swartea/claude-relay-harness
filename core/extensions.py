"""Extension contracts and loading helpers for planner/evaluator evolution."""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib
import json
import logging
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any, Protocol

from .harness_types import QA_RESULT_FAIL, QA_RESULT_PASS
from .repo_artifacts import (
    FeatureCatalog,
    FeatureItem,
    VALID_WORK_ITEM_STATUSES,
    WORK_ITEM_PENDING,
)
from .verifier import VerificationReport


AGENT_RELAY_AGENT_COMMAND_ENV = "AGENT_RELAY_AGENT_COMMAND"
AGENT_RELAY_PLANNER_COMMAND_ENV = "AGENT_RELAY_PLANNER_COMMAND"
AGENT_RELAY_CONTRACT_BUILDER_ENV = "AGENT_RELAY_CONTRACT_BUILDER"
AGENT_RELAY_EVALUATOR_ENV = "AGENT_RELAY_EVALUATOR"

EVALUATION_PASS = "pass"
EVALUATION_FAIL = "fail"
EVALUATION_NEEDS_REVIEW = "needs_review"
VALID_EVALUATION_RESULTS = {
    EVALUATION_PASS,
    EVALUATION_FAIL,
    EVALUATION_NEEDS_REVIEW,
}


@dataclass
class PlannedWorkItem:
    """Planner-produced work item before catalog conversion."""

    id: str
    title: str
    description: str
    acceptance_criteria: list[str]
    verification_commands: list[str]
    status: str
    priority: int | None = None
    notes: str | None = None


@dataclass
class PlannerResult:
    """Structured planner output."""

    project_summary: str
    work_items: list[PlannedWorkItem] = field(default_factory=list)


@dataclass
class SessionContract:
    """Per-session acceptance contract embedded into the prompt."""

    goal: str
    completion_conditions: list[str]
    verification_commands: list[str]
    out_of_scope: list[str]


@dataclass
class EvaluationResult:
    """Independent evaluator output."""

    result: str
    summary: str

    def qa_result(self) -> str:
        """Map evaluator decision onto QA pass/fail semantics."""
        return QA_RESULT_PASS if self.result == EVALUATION_PASS else QA_RESULT_FAIL


class Planner(Protocol):
    """Optional planner for better work-item decomposition."""

    def plan(
        self,
        repo_path: Path,
        spec_text: str,
        default_verification_commands: list[str],
    ) -> PlannerResult | None:
        """Return a structured plan or ``None`` to use the default heuristic."""


class Evaluator(Protocol):
    """Optional evaluator for independent completion decisions."""

    def evaluate(
        self,
        repo_path: Path,
        feature: FeatureItem,
        contract: SessionContract | None,
        verification_report: VerificationReport,
    ) -> EvaluationResult:
        """Return a stable evaluation result."""


class ContractBuilder(Protocol):
    """Optional builder for explicit per-session contracts."""

    def build(self, repo_path: Path, feature: FeatureItem) -> SessionContract | None:
        """Return a contract for the selected work item."""


class NullPlanner:
    """Default no-op planner."""

    def plan(
        self,
        repo_path: Path,
        spec_text: str,
        default_verification_commands: list[str],
    ) -> PlannerResult | None:
        return None


class NullEvaluator:
    """Default pass-through evaluator."""

    def evaluate(
        self,
        repo_path: Path,
        feature: FeatureItem,
        contract: SessionContract | None,
        verification_report: VerificationReport,
    ) -> EvaluationResult:
        return EvaluationResult(
            result=EVALUATION_PASS,
            summary="Default evaluator accepted the verified work item.",
        )


class DefaultContractBuilder:
    """Deterministic local contract builder."""

    def build(self, repo_path: Path, feature: FeatureItem) -> SessionContract:
        verification_commands = feature.verification_commands or [
            "No work-item verification commands are configured."
        ]
        return SessionContract(
            goal=feature.description,
            completion_conditions=list(feature.acceptance_criteria),
            verification_commands=verification_commands,
            out_of_scope=[
                "Any work item other than the selected item.",
                "Any change not required by the repository baseline or a prerequisite fix.",
            ],
        )


def build_catalog_from_planner_result(planner_result: PlannerResult) -> FeatureCatalog:
    """Convert a validated planner result into a persisted feature catalog."""
    features: list[FeatureItem] = []
    total_items = len(planner_result.work_items)
    for index, item in enumerate(planner_result.work_items, start=1):
        priority = item.priority if item.priority is not None else max(1, 100 - index)
        features.append(
            FeatureItem(
                id=item.id,
                priority=priority,
                title=item.title,
                description=item.description,
                acceptance_criteria=list(item.acceptance_criteria),
                verification_commands=list(item.verification_commands),
                status=item.status,
                notes=item.notes,
            )
        )

    project_summary = planner_result.project_summary.strip()
    if not project_summary and features:
        project_summary = features[0].title
    if not project_summary:
        project_summary = f"{total_items} planned work items"
    return FeatureCatalog(project_summary=project_summary, features=features)


def planner_result_from_dict(data: dict[str, Any]) -> PlannerResult:
    """Build planner output from command JSON."""
    work_items = []
    for raw_item in data.get("work_items", []):
        work_items.append(
            PlannedWorkItem(
                id=str(raw_item.get("id", "")).strip(),
                title=str(raw_item.get("title", "")).strip(),
                description=str(raw_item.get("description", "")).strip(),
                acceptance_criteria=list(raw_item.get("acceptance_criteria", [])),
                verification_commands=list(raw_item.get("verification_commands", [])),
                status=str(raw_item.get("status", WORK_ITEM_PENDING)).strip()
                or WORK_ITEM_PENDING,
                priority=raw_item.get("priority"),
                notes=raw_item.get("notes"),
            )
        )
    return PlannerResult(
        project_summary=str(data.get("project_summary", "")).strip(),
        work_items=work_items,
    )


def run_planner_command(
    *,
    command_template: str,
    repo_path: Path,
    goal_file: Path,
    default_verification_commands: list[str],
) -> PlannerResult:
    """Run an external planner command and parse its JSON stdout."""
    formatted = command_template.format(
        repo_path=str(Path(repo_path).resolve()),
        goal_file=str(Path(goal_file).resolve()),
        default_verification_commands_json=json.dumps(
            default_verification_commands,
            ensure_ascii=False,
        ),
    )
    args = shlex.split(formatted)
    if not args:
        raise ValueError(f"{AGENT_RELAY_PLANNER_COMMAND_ENV} resolved to an empty command.")

    process = subprocess.run(
        args,
        cwd=Path(repo_path).resolve(),
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPYCACHEPREFIX": "/tmp/agent_relay_pyc"},
    )
    parsed = json.loads(process.stdout)
    result = planner_result_from_dict(parsed)
    validate_planner_result(result)
    return result


def validate_planner_result(planner_result: PlannerResult) -> None:
    """Raise ``ValueError`` when planner output is not safe to persist."""
    if not isinstance(planner_result, PlannerResult):
        raise ValueError("Planner must return PlannerResult or None.")
    if not planner_result.work_items:
        raise ValueError("PlannerResult.work_items must not be empty.")

    seen_ids: set[str] = set()
    for index, item in enumerate(planner_result.work_items, start=1):
        if not isinstance(item, PlannedWorkItem):
            raise ValueError(f"work_items[{index}] must be PlannedWorkItem.")
        if not item.id.strip():
            raise ValueError(f"work_items[{index}] is missing id.")
        if item.id in seen_ids:
            raise ValueError(f"Duplicate planner work item id: {item.id}")
        seen_ids.add(item.id)
        if not item.title.strip():
            raise ValueError(f"work_items[{index}] is missing title.")
        if not item.description.strip():
            raise ValueError(f"work_items[{index}] is missing description.")
        if not item.acceptance_criteria:
            raise ValueError(f"work_items[{index}] must define acceptance_criteria.")
        if not item.verification_commands:
            raise ValueError(f"work_items[{index}] must define verification_commands.")
        if item.status not in VALID_WORK_ITEM_STATUSES:
            raise ValueError(
                f"work_items[{index}] has invalid status '{item.status}'."
            )


def validate_evaluation_result(evaluation: EvaluationResult) -> None:
    """Raise ``ValueError`` when evaluator output is invalid."""
    if not isinstance(evaluation, EvaluationResult):
        raise ValueError("Evaluator must return EvaluationResult.")
    if evaluation.result not in VALID_EVALUATION_RESULTS:
        raise ValueError(
            f"Evaluator result must be one of {sorted(VALID_EVALUATION_RESULTS)}."
        )
    if not evaluation.summary.strip():
        raise ValueError("Evaluator summary must not be empty.")


def validate_session_contract(contract: SessionContract) -> None:
    """Raise ``ValueError`` when contract builder output is invalid."""
    if not isinstance(contract, SessionContract):
        raise ValueError("Contract builder must return SessionContract or None.")
    if not contract.goal.strip():
        raise ValueError("SessionContract.goal must not be empty.")
    if not contract.completion_conditions:
        raise ValueError("SessionContract.completion_conditions must not be empty.")
    if not contract.verification_commands:
        raise ValueError("SessionContract.verification_commands must not be empty.")
    if not contract.out_of_scope:
        raise ValueError("SessionContract.out_of_scope must not be empty.")


def load_extension_from_env(
    env_var: str,
    logger: logging.Logger,
    extension_name: str,
) -> Any | None:
    """Load a class or zero-argument factory from ``package.module:Symbol``."""
    spec = os.getenv(env_var, "").strip()
    if not spec:
        return None

    if ":" not in spec:
        logger.warning(
            "%s=%s is invalid. Expected package.module:Symbol. Falling back.",
            env_var,
            spec,
        )
        return None

    module_name, symbol_name = spec.split(":", 1)
    try:
        module = importlib.import_module(module_name)
        symbol = getattr(module, symbol_name)
    except Exception as exc:
        logger.warning(
            "Failed to import %s extension from %s: %s. Falling back.",
            extension_name,
            spec,
            exc,
        )
        return None

    if not callable(symbol):
        logger.warning(
            "%s extension %s is not callable. Expected class or zero-arg factory.",
            extension_name,
            spec,
        )
        return None

    try:
        return symbol()
    except Exception as exc:
        logger.warning(
            "Failed to instantiate %s extension from %s: %s. Falling back.",
            extension_name,
            spec,
            exc,
        )
        return None


def planner_from_env(logger: logging.Logger) -> Planner:
    """Return the configured planner or the default no-op planner."""
    return NullPlanner()


def contract_builder_from_env(
    logger: logging.Logger,
) -> tuple[ContractBuilder, bool]:
    """Return the configured contract builder and whether it is custom."""
    builder = load_extension_from_env(
        AGENT_RELAY_CONTRACT_BUILDER_ENV,
        logger,
        "contract builder",
    )
    if builder is None:
        return DefaultContractBuilder(), False
    return builder, True


def evaluator_from_env(logger: logging.Logger) -> Evaluator:
    """Return the configured evaluator or the default pass-through evaluator."""
    evaluator = load_extension_from_env(
        AGENT_RELAY_EVALUATOR_ENV,
        logger,
        "evaluator",
    )
    return evaluator if evaluator is not None else NullEvaluator()


def reset_feature_completion(feature: FeatureItem) -> None:
    """Reset a feature to pending when evaluator blocks completion."""
    if feature.status == WORK_ITEM_PENDING and not feature.passes:
        return
    feature.status = WORK_ITEM_PENDING
    feature.passes = False

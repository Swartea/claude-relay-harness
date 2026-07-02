"""Repository-scoped harness orchestration for single-repo development workflows."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .agent_command import AgentCommandRunner
from .extensions import (
    AGENT_RELAY_AGENT_COMMAND_ENV,
    AGENT_RELAY_CONTRACT_BUILDER_ENV,
    AGENT_RELAY_EVALUATOR_ENV,
    AGENT_RELAY_PLANNER_COMMAND_ENV,
    DefaultContractBuilder,
    EvaluationResult,
    NullEvaluator,
    SessionContract,
    build_catalog_from_planner_result,
    load_extension_from_env,
    reset_feature_completion,
    run_planner_command,
    validate_evaluation_result,
    validate_session_contract,
)
from .git_ops import RepositoryGitOps
from .harness_types import (
    HarnessStatus,
    InitializationResult,
    QA_RESULT_FAIL,
    QA_RESULT_PASS,
    QA_RESULT_SKIPPED,
    QA_STAGE_AGENT_EXECUTION,
    QA_STAGE_BASELINE_POST,
    QA_STAGE_BASELINE_PRE,
    QA_STAGE_EVALUATOR,
    QA_STAGE_ORDER,
    QA_STAGE_REPO_DIRTY_CHECK,
    QA_STAGE_STATE_UPDATE,
    QA_STAGE_VERIFIER,
    QAResult,
    SessionOutcome,
    format_qa_summary,
)
from .logger import setup_logger
from .repo_artifacts import (
    WORK_ITEM_COMPLETED,
    RepoArtifacts,
    build_feature_catalog,
    session_timestamp,
    utc_timestamp,
)
from .session_prompt import build_session_prompt, slugify_description
from .verifier import (
    VerificationReport,
    build_init_commands,
    detect_default_verification_commands,
    format_process_summary,
    run_baseline_smoke_test,
    run_work_item_verification,
)


HARNESS_TRACKED_FILES = (
    "project_spec.md",
    "feature_list.json",
    "agent-progress.txt",
    "init.sh",
)


class RepositoryHarness:
    """Repository-scoped harness for multi-session software development."""

    def __init__(self, repo_path: Path):
        self.repo_path = Path(repo_path).resolve()
        self.artifacts = RepoArtifacts(self.repo_path)
        self.logger = setup_logger(
            "RepositoryHarness", self.artifacts.internal_dir / "logs"
        )
        self.git = RepositoryGitOps(self.repo_path)
        self.agent_runner = AgentCommandRunner(
            self.repo_path, os.getenv(AGENT_RELAY_AGENT_COMMAND_ENV)
        )
        self.planner_command = os.getenv(AGENT_RELAY_PLANNER_COMMAND_ENV, "").strip()

        self.default_contract_builder = DefaultContractBuilder()
        loaded_contract_builder = load_extension_from_env(
            AGENT_RELAY_CONTRACT_BUILDER_ENV,
            self.logger,
            "contract builder",
        )
        self.contract_builder = (
            loaded_contract_builder
            if loaded_contract_builder is not None
            else self.default_contract_builder
        )

        self.default_evaluator = NullEvaluator()
        loaded_evaluator = load_extension_from_env(
            AGENT_RELAY_EVALUATOR_ENV,
            self.logger,
            "evaluator",
        )
        self.evaluator = (
            loaded_evaluator if loaded_evaluator is not None else self.default_evaluator
        )

    def initialize(self, goal_file: Path) -> InitializationResult:
        """Initialize the repository with harness artifacts."""
        goal_path = Path(goal_file).resolve()
        if not goal_path.exists():
            raise FileNotFoundError(f"Goal file not found: {goal_path}")

        self.artifacts.ensure_repo()
        spec_text = goal_path.read_text(encoding="utf-8")
        verification_commands = detect_default_verification_commands(self.repo_path)
        catalog = self._build_catalog(spec_text, verification_commands, goal_path)

        self.artifacts.write_project_spec(spec_text)
        self.artifacts.save_feature_catalog(catalog)
        self.artifacts.write_init_script(build_init_commands(self.repo_path))
        self.artifacts.append_progress_entry(
            title="Harness initialized",
            summary=(
                f"Created {catalog.counts()['total']} tracked work items from "
                f"{goal_path.name}."
            ),
            verification="Initializer artifacts were generated.",
            risks="Initial work item decomposition is heuristic and may need refinement.",
            next_step="Run Agent Relay to pick the next unfinished work item.",
        )

        commit_created = self.git.initialize_baseline(
            HARNESS_TRACKED_FILES,
            "Initialize agent relay scaffolding",
        )
        return InitializationResult(
            repo_path=self.repo_path,
            feature_count=catalog.counts()["total"],
            commit_created=commit_created,
        )

    def run(self, max_sessions: int = 1) -> list[SessionOutcome]:
        """Run one or more coding sessions."""
        self.artifacts.ensure_repo()
        self.artifacts.validate_required_files()
        self.git.ensure_internal_excludes()
        if not self.git.repo_is_dirty() and self.artifacts.migrate_legacy_progress_file():
            self.git.commit_if_dirty("agent-relay: migrate progress artifact")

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
        qa_results = self._empty_qa_results()

        if self.git.repo_is_dirty():
            self._set_qa_result(
                qa_results,
                QA_STAGE_REPO_DIRTY_CHECK,
                QA_RESULT_FAIL,
                "Repository has uncommitted changes before the session started.",
            )
            outcome = SessionOutcome(
                session_id=session_id,
                feature_id=None,
                status="blocked",
                message=(
                    "Repository has uncommitted changes before the session started. "
                    "Commit, stash, or discard them before running the harness."
                ),
                prompt_path=None,
                smoke_test_passed=None,
                commit_created=False,
                verification_passed=None,
                evaluator_result=None,
                qa_passed=False,
                qa_failure_stage=QA_STAGE_REPO_DIRTY_CHECK,
                qa_results=self._ordered_qa_results(qa_results),
                failure_reason="repo_dirty",
            )
            return self._record_outcome(
                outcome,
                title="Session blocked",
                verification="Session blocked before baseline or prompt generation.",
                risks="The repository state is not clean enough for harness-managed work.",
                next_step="Commit, stash, or discard the existing changes before rerunning.",
            )

        self._set_qa_result(
            qa_results,
            QA_STAGE_REPO_DIRTY_CHECK,
            QA_RESULT_PASS,
            "Repository worktree was clean at session start.",
        )

        catalog = self.artifacts.load_feature_catalog()
        next_feature = catalog.next_pending_feature()

        baseline_result = run_baseline_smoke_test(
            self.artifacts.init_script_path, self.repo_path
        )
        baseline_ok = baseline_result.returncode == 0
        self._set_qa_result(
            qa_results,
            QA_STAGE_BASELINE_PRE,
            QA_RESULT_PASS if baseline_ok else QA_RESULT_FAIL,
            format_process_summary(baseline_result),
        )

        if not baseline_ok:
            outcome = SessionOutcome(
                session_id=session_id,
                feature_id=None,
                status="blocked",
                message="Baseline smoke test failed.",
                prompt_path=None,
                smoke_test_passed=False,
                commit_created=False,
                verification_passed=False,
                evaluator_result=None,
                qa_passed=False,
                qa_failure_stage=QA_STAGE_BASELINE_PRE,
                qa_results=self._ordered_qa_results(qa_results),
                failure_reason="baseline_failed",
            )
            return self._record_outcome(
                outcome,
                title="Baseline blocked",
                verification=format_process_summary(baseline_result),
                risks="Repository baseline is broken; new work was skipped.",
                next_step="Repair the baseline and rerun the harness.",
                commit_message="agent-relay: record blocked baseline session",
            )

        if next_feature is None:
            outcome = SessionOutcome(
                session_id=session_id,
                feature_id=None,
                status="complete",
                message="No unfinished work item remains.",
                prompt_path=None,
                smoke_test_passed=True,
                commit_created=False,
                verification_passed=True,
                evaluator_result=None,
                qa_passed=True,
                qa_failure_stage=None,
                qa_results=self._ordered_qa_results(qa_results),
                failure_reason=None,
            )
            return self._record_outcome(
                outcome,
                title="All tracked work items completed",
                verification="Baseline smoke test passed.",
                risks="Manual review may still add more work items.",
                next_step="Review the work item list if the product scope changed.",
                commit_message="agent-relay: confirm all tracked work items completed",
            )

        contract = self._build_contract(next_feature)
        prompt_path = self.artifacts.write_session_prompt(
            session_id,
            build_session_prompt(
                session_id=session_id,
                repo_path=self.repo_path,
                artifacts=self.artifacts,
                feature=next_feature,
                recent_progress=self.artifacts.read_recent_progress(),
                recent_git_log=self.git.git_log(limit=10),
                contract=contract,
            ),
        )

        agent_configured = self.agent_runner.is_configured()
        agent_error: str | None = None
        if agent_configured:
            try:
                self.agent_runner.run(prompt_path, next_feature)
                self._set_qa_result(
                    qa_results,
                    QA_STAGE_AGENT_EXECUTION,
                    QA_RESULT_PASS,
                    "External agent command completed successfully.",
                )
            except subprocess.CalledProcessError as exc:
                agent_error = format_process_summary(exc)
                self._set_qa_result(
                    qa_results,
                    QA_STAGE_AGENT_EXECUTION,
                    QA_RESULT_FAIL,
                    agent_error,
                )
            except ValueError as exc:
                agent_error = str(exc)
                self._set_qa_result(
                    qa_results,
                    QA_STAGE_AGENT_EXECUTION,
                    QA_RESULT_FAIL,
                    agent_error,
                )
        else:
            agent_error = (
                "AGENT_RELAY_AGENT_COMMAND is not configured; only the session prompt "
                "was generated."
            )
            self._set_qa_result(
                qa_results,
                QA_STAGE_AGENT_EXECUTION,
                QA_RESULT_SKIPPED,
                agent_error,
            )
            outcome = SessionOutcome(
                session_id=session_id,
                feature_id=next_feature.id,
                status="prompt_ready",
                message="Session prompt generated; no agent command was configured.",
                prompt_path=prompt_path,
                smoke_test_passed=True,
                commit_created=False,
                verification_passed=None,
                evaluator_result=None,
                qa_passed=False,
                qa_failure_stage=None,
                qa_results=self._ordered_qa_results(qa_results),
                failure_reason="agent_not_configured",
            )
            return self._record_outcome(
                outcome,
                title="Session prompt_ready",
                verification=(
                    "Baseline smoke before session: "
                    + format_process_summary(baseline_result)
                ),
                risks="No implementation occurred during this session.",
                next_step=(
                    f"Configure {AGENT_RELAY_AGENT_COMMAND_ENV} and rerun Agent Relay."
                ),
                record_progress=False,
            )

        post_smoke_result = run_baseline_smoke_test(
            self.artifacts.init_script_path, self.repo_path
        )
        smoke_ok = post_smoke_result.returncode == 0
        self._set_qa_result(
            qa_results,
            QA_STAGE_BASELINE_POST,
            QA_RESULT_PASS if smoke_ok else QA_RESULT_FAIL,
            format_process_summary(post_smoke_result),
        )

        catalog = self.artifacts.load_feature_catalog()
        current_feature = catalog.get_feature(next_feature.id) or next_feature
        if smoke_ok:
            verification_report = run_work_item_verification(
                current_feature.verification_commands,
                self.repo_path,
            )
            self._set_qa_result(
                qa_results,
                QA_STAGE_VERIFIER,
                QA_RESULT_PASS if verification_report.passed else QA_RESULT_FAIL,
                verification_report.summary(),
            )
        else:
            verification_report = VerificationReport(
                command_summaries=[
                    "Work-item verification skipped because the repository smoke test failed."
                ],
                passed=False,
            )
            self._set_qa_result(
                qa_results,
                QA_STAGE_VERIFIER,
                QA_RESULT_SKIPPED,
                verification_report.summary(),
            )

        verification_ok = smoke_ok and verification_report.passed
        evaluation_result: EvaluationResult | None = None
        state_update_summary = "State update skipped because QA did not pass."
        if agent_configured and not agent_error and verification_ok:
            evaluation_result = self._evaluate_feature(
                current_feature,
                contract,
                verification_report,
            )
            self._set_qa_result(
                qa_results,
                QA_STAGE_EVALUATOR,
                evaluation_result.qa_result(),
                evaluation_result.summary,
            )
            if evaluation_result.result != "pass" and current_feature.passes:
                reset_feature_completion(current_feature)
                state_update_summary = (
                    "Work item completion was reset because evaluator did not pass."
                )
        else:
            self._set_qa_result(
                qa_results,
                QA_STAGE_EVALUATOR,
                QA_RESULT_SKIPPED,
                "Evaluator skipped because execution or verification did not complete.",
            )
            if agent_configured and current_feature.passes:
                reset_feature_completion(current_feature)
                state_update_summary = (
                    "Work item completion was reset because verification did not pass."
                )

        if evaluation_result and evaluation_result.result == "pass":
            current_feature.status = WORK_ITEM_COMPLETED
            current_feature.last_updated = utc_timestamp()
            current_feature.notes = (
                f"Completed by Agent Relay session {session_id} after QA passed."
            )
            state_update_summary = "Work item marked completed by Agent Relay."
            self._set_qa_result(
                qa_results,
                QA_STAGE_STATE_UPDATE,
                QA_RESULT_PASS,
                state_update_summary,
            )
        elif state_update_summary.startswith("Work item completion was reset"):
            self._set_qa_result(
                qa_results,
                QA_STAGE_STATE_UPDATE,
                QA_RESULT_PASS,
                state_update_summary,
            )
        else:
            self._set_qa_result(
                qa_results,
                QA_STAGE_STATE_UPDATE,
                QA_RESULT_SKIPPED,
                state_update_summary,
            )

        self.artifacts.save_feature_catalog(catalog)

        qa_results_list = self._ordered_qa_results(qa_results)
        qa_failure_stage = self._first_failed_stage(qa_results_list)
        qa_passed = (
            agent_configured
            and agent_error is None
            and verification_ok
            and evaluation_result is not None
            and evaluation_result.result == "pass"
        )
        evaluator_result = evaluation_result.result if evaluation_result else None

        if not agent_configured:
            status = "pending_agent"
            message = "Session prompt generated but no agent command was executed."
            risks = "No implementation occurred during this session."
            next_step = "Configure AGENT_RELAY_AGENT_COMMAND and rerun Agent Relay."
            failure_reason = "agent_not_configured"
        elif agent_error:
            status = "agent_failed"
            message = (
                f"Agent command failed while executing work item {current_feature.id}."
            )
            risks = "The repository may contain partial work that needs inspection."
            next_step = "Review the prompt, logs, and repository diff before rerunning."
            failure_reason = "agent_failed"
        elif not smoke_ok:
            status = "verification_failed"
            message = "Repository smoke test failed after the session."
            risks = "The selected work item regressed the repository baseline."
            next_step = "Fix the baseline regression before rerunning the harness."
            failure_reason = "baseline_regressed"
        elif not verification_report.passed:
            status = "verification_failed"
            message = (
                f"Work item {current_feature.id} failed its configured verification commands."
            )
            risks = "The work item is implemented inconsistently with its acceptance checks."
            next_step = "Inspect the verifier output, fix the work item, and rerun."
            failure_reason = "work_item_verification_failed"
        elif evaluation_result and evaluation_result.result == "fail":
            status = "evaluation_failed"
            message = (
                f"Evaluator rejected work item {current_feature.id} after verification."
            )
            risks = "Verified output still failed the independent completion check."
            next_step = "Inspect the evaluator note, adjust the work item, and rerun."
            failure_reason = "evaluator_failed"
        elif evaluation_result and evaluation_result.result == "needs_review":
            status = "needs_review"
            message = (
                f"Evaluator marked work item {current_feature.id} as needing review."
            )
            risks = "Automated checks passed but completion still needs manual judgment."
            next_step = "Review the evaluator note before accepting the work item."
            failure_reason = "evaluator_needs_review"
        else:
            status = "completed"
            message = f"Work item {current_feature.id} passed verification."
            risks = "None recorded."
            next_step = "Pick the next unfinished work item in the next session."
            failure_reason = None

        verification_sections = [
            "Baseline smoke before session: " + format_process_summary(baseline_result),
            "Baseline smoke after session: " + format_process_summary(post_smoke_result),
            "Work-item verification:",
            verification_report.summary(),
        ]
        if agent_error:
            verification_sections.append("Agent execution note: " + agent_error)
        if evaluation_result:
            verification_sections.append(
                "Evaluator note: "
                f"{evaluation_result.result} - {evaluation_result.summary}"
            )
        verification_summary = "\n".join(verification_sections)

        outcome = SessionOutcome(
            session_id=session_id,
            feature_id=current_feature.id,
            status=status,
            message=message,
            prompt_path=prompt_path,
            smoke_test_passed=smoke_ok,
            commit_created=False,
            verification_passed=verification_ok,
            evaluator_result=evaluator_result,
            qa_passed=qa_passed,
            qa_failure_stage=qa_failure_stage,
            qa_results=qa_results_list,
            failure_reason=failure_reason,
        )
        commit_message = (
            f"agent-relay: {current_feature.id} "
            f"{slugify_description(current_feature.title)}"
        )
        return self._record_outcome(
            outcome,
            title=f"Session {status}",
            verification=verification_summary,
            risks=risks,
            next_step=next_step,
            commit_message=commit_message,
        )

    def status(self) -> HarnessStatus:
        """Return current harness status for the repository."""
        self.artifacts.ensure_repo()
        self.artifacts.validate_required_files()
        catalog = self.artifacts.load_feature_catalog()
        counts = catalog.counts()
        smoke_result = run_baseline_smoke_test(
            self.artifacts.init_script_path, self.repo_path
        )
        latest_outcome = self._load_latest_outcome()
        return HarnessStatus(
            repo_path=self.repo_path,
            total_features=counts["total"],
            passed_features=counts["passed"],
            remaining_features=counts["remaining"],
            next_feature=catalog.next_pending_feature(),
            recent_progress=self.artifacts.read_recent_progress(),
            recent_git_log=self.git.git_log(limit=5),
            smoke_test_passed=smoke_result.returncode == 0,
            last_session_id=latest_outcome.session_id if latest_outcome else None,
            last_session_status=latest_outcome.status if latest_outcome else None,
            last_session_feature_id=latest_outcome.feature_id if latest_outcome else None,
            last_qa_passed=latest_outcome.qa_passed if latest_outcome else None,
            last_qa_failure_stage=(
                latest_outcome.qa_failure_stage if latest_outcome else None
            ),
            last_qa_summary=(
                format_qa_summary(
                    latest_outcome.qa_results or [],
                    latest_outcome.qa_passed,
                    latest_outcome.qa_failure_stage,
                )
                if latest_outcome
                else None
            ),
        )

    def _build_catalog(
        self,
        spec_text: str,
        verification_commands: list[str],
        goal_path: Path,
    ):
        """Build a feature catalog with planner fallback."""
        if self.planner_command:
            try:
                planner_result = run_planner_command(
                    command_template=self.planner_command,
                    repo_path=self.repo_path,
                    goal_file=goal_path,
                    default_verification_commands=list(verification_commands),
                )
                return build_catalog_from_planner_result(planner_result)
            except Exception as exc:
                self.logger.warning(
                    "Planner command failed; falling back to heuristic catalog: %s",
                    exc,
                )

        return build_feature_catalog(
            spec_text,
            default_verification_commands=verification_commands,
        )

    def _build_contract(self, feature) -> SessionContract | None:
        """Build a session contract with fallback to the default builder."""
        try:
            contract = self.contract_builder.build(self.repo_path, feature)
            if contract is not None:
                validate_session_contract(contract)
                return contract
        except Exception as exc:
            self.logger.warning("Contract builder failed: %s", exc)

        if self.contract_builder is self.default_contract_builder:
            return None

        try:
            contract = self.default_contract_builder.build(self.repo_path, feature)
            validate_session_contract(contract)
            return contract
        except Exception as exc:
            self.logger.warning("Default contract builder failed: %s", exc)
            return None

    def _evaluate_feature(
        self,
        feature,
        contract: SessionContract | None,
        verification_report: VerificationReport,
    ) -> EvaluationResult:
        """Evaluate a verified feature with fallback to the default evaluator."""
        try:
            result = self.evaluator.evaluate(
                self.repo_path,
                feature,
                contract,
                verification_report,
            )
            validate_evaluation_result(result)
            return result
        except Exception as exc:
            self.logger.warning("Evaluator failed: %s", exc)

        result = self.default_evaluator.evaluate(
            self.repo_path,
            feature,
            contract,
            verification_report,
        )
        validate_evaluation_result(result)
        return result

    def _record_outcome(
        self,
        outcome: SessionOutcome,
        *,
        title: str,
        verification: str,
        risks: str,
        next_step: str,
        commit_message: str | None = None,
        record_progress: bool = True,
    ) -> SessionOutcome:
        """Append progress, optionally commit, and persist the structured outcome."""
        qa_summary = format_qa_summary(
            outcome.qa_results or [],
            outcome.qa_passed,
            outcome.qa_failure_stage,
        )
        if record_progress:
            self.artifacts.append_progress_entry(
                title=title,
                session_id=outcome.session_id,
                feature_id=outcome.feature_id,
                summary=outcome.message,
                qa_summary=qa_summary,
                verification=verification,
                risks=risks,
                next_step=next_step,
            )
        if commit_message:
            outcome.commit_created = self.git.commit_if_dirty(commit_message)
        self.artifacts.write_session_outcome_data(outcome.session_id, outcome.to_dict())
        return outcome

    def _load_latest_outcome(self) -> SessionOutcome | None:
        """Load the latest persisted session outcome."""
        data = self.artifacts.load_latest_session_outcome_data()
        if not data:
            return None
        try:
            return SessionOutcome.from_dict(data)
        except Exception as exc:
            self.logger.warning("Failed to parse latest session outcome: %s", exc)
            return None

    def _empty_qa_results(self) -> dict[str, QAResult]:
        """Return the default QA stage map for a session."""
        return {
            stage: QAResult(stage=stage, result=QA_RESULT_SKIPPED, summary="Not run.")
            for stage in QA_STAGE_ORDER
        }

    def _ordered_qa_results(self, qa_results: dict[str, QAResult]) -> list[QAResult]:
        """Render QA results in the canonical stage order."""
        return [qa_results[stage] for stage in QA_STAGE_ORDER]

    def _set_qa_result(
        self,
        qa_results: dict[str, QAResult],
        stage: str,
        result: str,
        summary: str,
    ) -> None:
        """Update one QA stage entry."""
        qa_results[stage] = QAResult(stage=stage, result=result, summary=summary)

    def _first_failed_stage(self, qa_results: list[QAResult]) -> str | None:
        """Return the first failed QA stage, if any."""
        for result in qa_results:
            if result.result == QA_RESULT_FAIL:
                return result.stage
        return None

"""CLI entrypoint for the repository harness."""

from __future__ import annotations

import argparse
from pathlib import Path

from .repo_harness import RepositoryHarness


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Agent Relay Harness for long-running repository coding sessions. "
            "Use 'init' to scaffold repo artifacts, 'run' to execute coding "
            "sessions, and 'status' to inspect progress."
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="Initialize repo harness files")
    init_parser.add_argument("--repo-path", type=Path, required=True)
    init_parser.add_argument("--goal-file", type=Path, required=True)

    run_parser = subparsers.add_parser("run", help="Run one or more coding sessions")
    run_parser.add_argument("--repo-path", type=Path, required=True)
    run_parser.add_argument("--max-sessions", type=int, default=1)

    status_parser = subparsers.add_parser("status", help="Show harness status")
    status_parser.add_argument("--repo-path", type=Path, required=True)

    return parser


def _format_smoke_status(passed: bool | None) -> str:
    """Render status text for smoke or verification results."""
    if passed is None:
        return "not run"
    return "passing" if passed else "failing"


def _print_status(harness: RepositoryHarness) -> None:
    """Render status output."""
    status = harness.status()
    print(f"Repository: {status.repo_path}")
    print(
        "Work items: "
        f"{status.passed_features}/{status.total_features} completed, "
        f"{status.remaining_features} remaining"
    )
    if status.next_feature:
        print(
            "Next work item: "
            f"{status.next_feature.id} (priority {status.next_feature.priority}) "
            f"{status.next_feature.title}"
        )
    else:
        print("Next work item: none")
    if status.smoke_test_passed is not None:
        print(f"Smoke test: {_format_smoke_status(status.smoke_test_passed)}")
    if status.last_session_id:
        print(
            "Last session: "
            f"{status.last_session_id} {status.last_session_status} "
            f"{status.last_session_feature_id or 'n/a'}"
        )
    if status.last_qa_summary:
        print(f"Last QA: {status.last_qa_summary}")
    if status.recent_git_log:
        print("\nRecent git log:")
        print(status.recent_git_log)
    if status.recent_progress:
        print("\nRecent progress:")
        print(status.recent_progress)


def main() -> int:
    """CLI entry point."""
    args = build_parser().parse_args()

    if args.command == "init":
        harness = RepositoryHarness(args.repo_path)
        result = harness.initialize(args.goal_file)
        print(f"Initialized Agent Relay in {result.repo_path}")
        print(f"Generated {result.feature_count} tracked work items")
        print(f"Initial commit created: {'yes' if result.commit_created else 'no'}")
        return 0

    if args.command == "run":
        harness = RepositoryHarness(args.repo_path)
        outcomes = harness.run(max_sessions=args.max_sessions)
        for outcome in outcomes:
            print(
                f"{outcome.session_id}: {outcome.status} "
                f"{outcome.feature_id or 'n/a'} - {outcome.message}"
            )
            if outcome.prompt_path:
                print(f"  prompt: {outcome.prompt_path}")
            print(
                f"  smoke test: {_format_smoke_status(outcome.smoke_test_passed)}; "
                f"verification: {_format_smoke_status(outcome.verification_passed)}; "
                f"commit created: {'yes' if outcome.commit_created else 'no'}"
            )
            print(
                f"  evaluator: {outcome.evaluator_result or 'not run'}; "
                f"qa passed: "
                f"{'yes' if outcome.qa_passed else 'no' if outcome.qa_passed is False else 'not run'}; "
                f"qa failure stage: {outcome.qa_failure_stage or 'n/a'}"
            )
        return 0

    if args.command == "status":
        harness = RepositoryHarness(args.repo_path)
        _print_status(harness)
        return 0

    return 1

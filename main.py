#!/usr/bin/env python3
"""CLI entry point for the Anthropic-style repository harness."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.repo_harness import RepositoryHarness


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Repository-scoped harness for long-running coding sessions. "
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


def _print_status(harness: RepositoryHarness) -> None:
    """Render status output."""
    status = harness.status()
    print(f"Repository: {status.repo_path}")
    print(
        "Features: "
        f"{status.passed_features}/{status.total_features} passing, "
        f"{status.remaining_features} remaining"
    )
    if status.next_feature:
        print(
            "Next feature: "
            f"{status.next_feature.id} (priority {status.next_feature.priority}) "
            f"{status.next_feature.description}"
        )
    else:
        print("Next feature: none")
    if status.smoke_test_passed is not None:
        print(f"Smoke test: {'passing' if status.smoke_test_passed else 'failing'}")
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
        print(f"Initialized harness in {result.repo_path}")
        print(f"Generated {result.feature_count} tracked features")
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
                f"  smoke test: {'passing' if outcome.smoke_test_passed else 'failing'}; "
                f"commit created: {'yes' if outcome.commit_created else 'no'}"
            )
        return 0

    if args.command == "status":
        harness = RepositoryHarness(args.repo_path)
        _print_status(harness)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

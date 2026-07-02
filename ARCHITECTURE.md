# Architecture

Developer-facing overview for Agent Relay Harness.

Agent Relay is a single-repository workflow controller. It owns session orchestration, QA state, work-item completion, progress recording, and commits. External agents are treated as implementation workers: they receive a prompt, change business code, and return control to the relay.

## Main Flow

1. Initialize or load repository artifacts.
2. Check that the git worktree is clean.
3. Migrate legacy `claude-progress.txt` to `agent-progress.txt` when safe.
4. Run repository baseline smoke checks.
5. Select one unfinished work item.
6. Generate a session prompt and contract.
7. Run the external agent, or return `prompt_ready`.
8. Run post-session baseline and work-item verification.
9. Run the evaluator.
10. Update work-item state when QA passes.
11. Write progress, persist the structured outcome, and commit tracked changes.

## Modules

- [main.py](main.py): script wrapper for the packaged CLI.
- [core/cli.py](core/cli.py): argument parsing and user-facing output.
- [core/repo_harness.py](core/repo_harness.py): session orchestration and state machine.
- [core/repo_artifacts.py](core/repo_artifacts.py): artifact paths, persistence, and legacy progress migration.
- [core/verifier.py](core/verifier.py): baseline and work-item verification.
- [core/git_ops.py](core/git_ops.py): git identity, excludes, dirty checks, logs, and commits.
- [core/agent_command.py](core/agent_command.py): external agent command formatting and execution.
- [core/session_prompt.py](core/session_prompt.py): prompt construction.
- [core/extensions.py](core/extensions.py): planner command parsing, evaluator contracts, and extension loading.

## Artifacts

### `feature_list.json`

The filename is retained for compatibility, but the file is now a work item catalog. Each item includes:

- `id`
- `priority`
- `title`
- `description`
- `acceptance_criteria`
- `verification_commands`
- `status`
- `notes`
- `last_updated`

Legacy fields `passes` and `steps` are still written for compatibility. `passes=true` maps to `status=completed` when old data is read.

### `agent-progress.txt`

Human-readable progress notes. This complements structured outcome data and includes the session summary, QA summary, verification notes, risks, and next step.

Legacy `claude-progress.txt` can be read by `status`. A clean `run` migrates it to `agent-progress.txt`.

### `.agent_relay/session_outcomes/*.json`

Structured session results containing status, evaluator result, QA stage results, failure reason, prompt path, and commit state.

Legacy `.agent_harness/session_outcomes/*.json` is read only when no new outcome exists.

### `init.sh`

Repository baseline entrypoint. It is generated from detected repo conventions and runs before and after agent execution.

## QA Stages

The canonical QA order is:

1. `repo_dirty_check`
2. `baseline_pre`
3. `agent_execution`
4. `baseline_post`
5. `verifier`
6. `evaluator`
7. `state_update`

Only verified and evaluator-approved work items are marked completed by the relay.

## Configuration

Primary environment variables:

- `AGENT_RELAY_AGENT_COMMAND`
- `AGENT_RELAY_PLANNER_COMMAND`
- `AGENT_RELAY_CONTRACT_BUILDER`
- `AGENT_RELAY_EVALUATOR`

`AGENT_RELAY_PLANNER_COMMAND` is command-based. It runs in the target repository and must write planner JSON to stdout. Invalid output falls back to the built-in planner.

Contract builders and evaluators are loaded from `package.module:Symbol`, where `Symbol` is a class or zero-argument factory.

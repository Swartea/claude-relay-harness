# Agent Relay Harness

[中文说明](README.zh.md)

Agent Relay Harness is a repository-scoped workflow controller for long-running coding sessions.

Give it a local git repository and a goal file. It turns the goal into tracked work items, prepares a focused prompt for one item at a time, runs your external coding agent, verifies the result, records progress, and commits the session outcome.

It is intentionally agent-neutral. The relay can call any CLI or wrapper script through `AGENT_RELAY_AGENT_COMMAND`.

## What It Does

- Creates `project_spec.md`, `feature_list.json`, `agent-progress.txt`, `init.sh`, and `.agent_relay/` inside the target repository.
- Runs each session against one unfinished work item.
- Keeps the repository baseline checked before and after agent execution.
- Runs work-item verification commands and an optional evaluator.
- Marks work items completed only after QA passes.
- Records structured session outcomes under `.agent_relay/session_outcomes/`.
- Commits tracked session changes with an `agent-relay:` commit prefix.

## What It Does Not Do

- It does not require a remote service.
- It does not manage multiple repositories.
- It does not create PRs, run CI, or release software.
- It does not implement code by itself unless you configure an external agent command.

## Requirements

- Python 3.9+
- git
- A local target repository
- A goal file, such as `goal.md`

## Quick Start

Install the project locally:

```bash
cd /path/to/agent-relay-harness
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
```

Check the CLI:

```bash
agent-relay --help
```

Prepare a goal file:

```md
# Goal

- Build a small todo CLI
- Support adding todos
- Support listing todos
- Support marking todos complete
```

Initialize a target repository:

```bash
agent-relay init --repo-path /path/to/your/repo --goal-file /path/to/goal.md
```

Run one session:

```bash
agent-relay run --repo-path /path/to/your/repo --max-sessions 1
```

Inspect progress:

```bash
agent-relay status --repo-path /path/to/your/repo
```

## Core Workflow

`init` runs once:

1. Reads the goal file.
2. Builds `feature_list.json`.
3. Writes `project_spec.md`, `agent-progress.txt`, and `init.sh`.
4. Creates an initialization commit.

`run` can be repeated:

1. Checks that the repository is clean.
2. Migrates a legacy `claude-progress.txt` file to `agent-progress.txt` when needed.
3. Runs the baseline script.
4. Selects the next unfinished work item.
5. Writes a session prompt and contract.
6. Calls the configured external agent, or returns `prompt_ready` if no agent is configured.
7. Runs baseline and work-item verification.
8. Runs the evaluator.
9. Marks the work item completed when QA passes.
10. Records progress, writes a structured outcome, and commits tracked changes.

## Configuration

### Agent Command

Set `AGENT_RELAY_AGENT_COMMAND` to let the relay call an external coding agent:

```bash
export AGENT_RELAY_AGENT_COMMAND='your-agent-cli --repo {repo_path} --prompt {prompt_path}'
```

Supported placeholders:

- `{repo_path}`
- `{prompt_path}`
- `{feature_id}`
- `{feature_title}`
- `{feature_description}`
- `{work_item_id}`
- `{work_item_title}`
- `{work_item_description}`

When this variable is not set, `run` still generates the prompt and stores the internal outcome, but it does not run post-session verification, update tracked progress, or create a no-op commit.

### Planner Command

Set `AGENT_RELAY_PLANNER_COMMAND` to replace the built-in deterministic planner:

```bash
export AGENT_RELAY_PLANNER_COMMAND='planner-cli --repo {repo_path} --goal {goal_file}'
```

Supported placeholders:

- `{repo_path}`
- `{goal_file}`
- `{default_verification_commands_json}`

The command runs from the target repository and must write JSON to stdout:

```json
{
  "project_summary": "Todo CLI",
  "work_items": [
    {
      "id": "todo-001",
      "title": "Add todo storage",
      "description": "Persist todos locally.",
      "acceptance_criteria": ["Todos survive process restarts."],
      "verification_commands": ["python3 -m unittest discover -s tests"],
      "status": "pending",
      "priority": 100,
      "notes": "Optional planner note"
    }
  ]
}
```

Invalid planner output falls back to the built-in planner and logs a warning.

### Evaluator And Contract Builder

Optional Python extensions still use `package.module:Symbol`:

```bash
export AGENT_RELAY_CONTRACT_BUILDER='my_ext.contracts:build_contract_builder'
export AGENT_RELAY_EVALUATOR='my_ext.evaluator:MyEvaluator'
```

If an extension fails to load or returns invalid data, Agent Relay falls back to the default implementation.

## Artifacts

- `project_spec.md`: the original goal text.
- `feature_list.json`: the work item catalog and completion state.
- `agent-progress.txt`: human-readable session notes.
- `init.sh`: repository baseline smoke check.
- `.agent_relay/session_prompts/`: generated prompts.
- `.agent_relay/session_outcomes/`: structured session outcomes.

Legacy repositories with `claude-progress.txt` are supported. `status` can read the legacy file, and `run` migrates it to `agent-progress.txt` when the repository is clean.

## Safety Rules

- The target repository must be clean before a session starts.
- Baseline checks and verifier commands run through an allowlist.
- Destructive git commands are blocked in repository scripts.
- Paths outside the target repository are rejected for validated commands.
- `.agent_relay/` and legacy `.agent_harness/` are added to `.git/info/exclude`.

## Tests

```bash
source .venv/bin/activate
pytest -q
```

## FAQ

### Why did `run` generate a prompt but not change code?

`AGENT_RELAY_AGENT_COMMAND` is not configured. The prompt is ready for an external agent, but the relay will not invent an implementation by itself.

### Who marks a work item completed?

Agent Relay does. The external agent should change business code only. After baseline, verifier, and evaluator pass, the relay updates `feature_list.json`.

### Why does the repository need to be clean?

The relay needs a clear boundary around each session so it can verify, record, and commit exactly the changes from that run.

### Why is the file still named `feature_list.json`?

The filename is kept for compatibility. Its current meaning is a structured work item catalog.

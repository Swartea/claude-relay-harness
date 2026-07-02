# Optional Integration Guide

This guide keeps vendor-specific examples outside the main quick start. Agent Relay Harness is agent-neutral; these examples are optional wrappers around `AGENT_RELAY_AGENT_COMMAND`.

## Claude Code Headless Example

The repository includes an optional wrapper:

```bash
examples/integrations/claude_code_headless.sh
```

Make it executable:

```bash
chmod +x /path/to/agent-relay-harness/examples/integrations/claude_code_headless.sh
```

Configure Agent Relay:

```bash
export AGENT_RELAY_AGENT_COMMAND="/path/to/agent-relay-harness/examples/integrations/claude_code_headless.sh {prompt_path}"
```

Then run one session:

```bash
agent-relay run --repo-path /path/to/your/repo --max-sessions 1
```

The wrapper reads the generated prompt file and runs `claude -p` with edit permissions. If the command fails, verify the vendor CLI directly before rerunning Agent Relay.

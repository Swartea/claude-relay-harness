#!/usr/bin/env bash
set -euo pipefail

PROMPT_FILE="${1:?prompt file path is required}"

if ! command -v claude >/dev/null 2>&1; then
  echo "claude command not found" >&2
  exit 127
fi

if [[ ! -f "$PROMPT_FILE" ]]; then
  echo "prompt file not found: $PROMPT_FILE" >&2
  exit 1
fi

PROMPT_CONTENT="$(cat "$PROMPT_FILE")"

exec claude -p "$PROMPT_CONTENT" --permission-mode acceptEdits

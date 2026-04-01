"""Checkpoint management for state persistence and recovery.

Anthropic principle: Checkpointing enables recovery from failures
without losing progress in long-running operations.
"""

import json
import time
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


@dataclass
class AgentState:
    """Represents the current state of the agent."""

    iteration: int = 0
    current_task: Optional[str] = None
    completed_tasks: list[str] = field(default_factory=list)
    failed_tasks: list[str] = field(default_factory=list)
    pending_tasks: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    last_checkpoint_time: float = field(default_factory=time.time)
    total_errors: int = 0
    last_error: Optional[str] = None
    uptime_seconds: float = 0.0


@dataclass
class Checkpoint:
    """A snapshot of agent state at a point in time."""

    state: AgentState
    version: str = "1.0"
    timestamp: float = field(default_factory=time.time)
    hostname: str = field(default_factory=lambda: __import__("socket").gethostname())
    pid: int = field(default_factory=lambda: __import__("os").getpid())

    def to_dict(self) -> dict:
        """Convert checkpoint to dictionary."""
        return {
            "version": self.version,
            "state": asdict(self.state),
            "timestamp": self.timestamp,
            "hostname": self.hostname,
            "pid": self.pid,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Checkpoint":
        """Create checkpoint from dictionary."""
        state = AgentState(**data["state"])
        return cls(
            version=data["version"],
            state=state,
            timestamp=data["timestamp"],
            hostname=data["hostname"],
            pid=data["pid"],
        )


class CheckpointManager:
    """Manages checkpoint creation, storage, and recovery.

    Implements the checkpointing pattern for long-running agents:
    1. Periodic checkpointing during normal operation
    2. Recovery from last checkpoint on restart
    3. Cleanup of old checkpoints to save space
    """

    def __init__(self, checkpoint_dir: Path, max_checkpoints: int = 10):
        self.checkpoint_dir = Path(checkpoint_dir)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        self.max_checkpoints = max_checkpoints

    def save(self, state: AgentState) -> Path:
        """Save a checkpoint to disk."""
        checkpoint = Checkpoint(state=state)
        timestamp = datetime.fromtimestamp(checkpoint.timestamp).strftime(
            "%Y%m%d_%H%M%S"
        )
        filename = f"checkpoint_{timestamp}_{state.iteration}.json"
        filepath = self.checkpoint_dir / filename

        with open(filepath, "w") as f:
            json.dump(checkpoint.to_dict(), f, indent=2)

        # Update latest symlink
        latest_path = self.checkpoint_dir / "latest.json"
        with open(latest_path, "w") as f:
            json.dump(checkpoint.to_dict(), f, indent=2)

        # Cleanup old checkpoints
        self._cleanup_old_checkpoints()

        return filepath

    def load_latest(self) -> Optional[AgentState]:
        """Load the most recent checkpoint if it exists."""
        latest_path = self.checkpoint_dir / "latest.json"
        if not latest_path.exists():
            return None

        try:
            with open(latest_path) as f:
                data = json.load(f)
            checkpoint = Checkpoint.from_dict(data)
            return checkpoint.state
        except (json.JSONDecodeError, KeyError) as e:
            print(f"Warning: Failed to load checkpoint: {e}")
            return None

    def get_checkpoint_history(self) -> list[dict]:
        """Get list of all checkpoints with metadata."""
        checkpoints = []
        for filepath in sorted(self.checkpoint_dir.glob("checkpoint_*.json")):
            try:
                with open(filepath) as f:
                    data = json.load(f)
                checkpoints.append(
                    {
                        "file": filepath.name,
                        "timestamp": data["timestamp"],
                        "iteration": data["state"]["iteration"],
                        "current_task": data["state"].get("current_task"),
                    }
                )
            except (json.JSONDecodeError, KeyError):
                continue
        return checkpoints

    def _cleanup_old_checkpoints(self) -> None:
        """Remove old checkpoints, keeping only the most recent ones."""
        checkpoints = sorted(
            self.checkpoint_dir.glob("checkpoint_*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )

        # Don't delete the latest.json symlink or actual files
        for checkpoint in checkpoints[self.max_checkpoints :]:
            # Only delete actual checkpoint files, not latest.json
            if checkpoint.name != "latest.json":
                checkpoint.unlink()

"""Configuration for the legacy loop and repo harness."""

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class HarnessConfig:
    """Configuration for the infinite-running agent harness.

    Based on Anthropic's principles for long-running agents:
    - Checkpointing for state recovery
    - Error handling with retries
    - Human-in-the-loop oversight
    - Resource management
    """

    # Project paths
    project_root: Path = field(
        default_factory=lambda: Path(__file__).resolve().parent.parent
    )
    checkpoint_dir: Path = field(init=False)
    log_dir: Path = field(init=False)
    task_queue_path: Path = field(init=False)

    # Checkpoint settings
    checkpoint_interval_seconds: int = 300  # Save state every 5 minutes
    max_checkpoints_to_keep: int = 10

    # Retry settings
    max_retries: int = 3
    base_retry_delay_seconds: float = 1.0
    exponential_backoff_factor: float = 2.0

    # Human-in-the-loop settings
    human_approval_required: bool = True
    human_approval_timeout_seconds: int = 3600  # 1 hour timeout

    # Agent behavior
    max_iterations_per_cycle: int = 100
    idle_wait_seconds: int = 5

    # Resource limits
    max_memory_mb: int = 512
    max_cpu_percent: int = 80

    # Observability
    log_level: str = "INFO"
    verbose: bool = True

    def __post_init__(self):
        """Initialize derived paths."""
        self.checkpoint_dir = self.project_root / "state" / "checkpoints"
        self.log_dir = self.project_root / "state" / "logs"
        self.task_queue_path = self.project_root / "state" / "queue.json"

        # Ensure directories exist
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.task_queue_path.parent.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls) -> "HarnessConfig":
        """Create config from environment variables."""
        return cls(
            checkpoint_interval_seconds=int(
                os.getenv("CHECKPOINT_INTERVAL", 300)
            ),
            max_retries=int(os.getenv("MAX_RETRIES", 3)),
            human_approval_required=os.getenv("HUMAN_APPROVAL", "true").lower() == "true",
            log_level=os.getenv("LOG_LEVEL", "INFO"),
        )

"""Task definitions and result types."""

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional


class TaskStatus(Enum):
    """Task execution status."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class TaskPriority(Enum):
    """Task priority levels."""

    LOW = 1
    NORMAL = 2
    HIGH = 3
    CRITICAL = 4


@dataclass
class Task:
    """Represents a unit of work for the agent.

    Based on Anthropic's task decomposition principles:
    - Each task should be atomic and well-defined
    - Tasks include metadata for tracking and debugging
    - Priority levels enable proper task scheduling
    """

    description: str
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    priority: TaskPriority = TaskPriority.NORMAL
    status: TaskStatus = TaskStatus.PENDING
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    metadata: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)  # Task IDs

    def __lt__(self, other: "Task") -> bool:
        """Compare tasks by priority for priority queue ordering."""
        return self.priority.value > other.priority.value

    def to_dict(self) -> dict:
        """Convert task to dictionary."""
        return {
            "id": self.id,
            "description": self.description,
            "priority": self.priority.name,
            "status": self.status.value,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "metadata": self.metadata,
            "tags": self.tags,
            "dependencies": self.dependencies,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        """Create task from dictionary."""
        priority_value = data.get("priority", "NORMAL")
        if isinstance(priority_value, int):
            priority = TaskPriority(priority_value)
        else:
            priority = TaskPriority[str(priority_value).upper()]

        status_value = data.get("status", TaskStatus.PENDING.value)
        if isinstance(status_value, TaskStatus):
            status = status_value
        else:
            normalized_status = str(status_value).lower()
            status = next(
                candidate
                for candidate in TaskStatus
                if candidate.value == normalized_status
                or candidate.name.lower() == normalized_status
            )

        return cls(
            id=data["id"],
            description=data["description"],
            priority=priority,
            status=status,
            created_at=data.get("created_at", time.time()),
            started_at=data.get("started_at"),
            completed_at=data.get("completed_at"),
            metadata=data.get("metadata", {}),
            tags=data.get("tags", []),
            dependencies=data.get("dependencies", []),
        )


@dataclass
class TaskResult:
    """Result of task execution."""

    task_id: str
    status: TaskStatus
    output: Optional[str] = None
    error: Optional[str] = None
    attempts: int = 1
    duration_seconds: Optional[float] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Convert result to dictionary."""
        return {
            "task_id": self.task_id,
            "status": self.status.value,
            "output": self.output,
            "error": self.error,
            "attempts": self.attempts,
            "duration_seconds": self.duration_seconds,
            "metadata": self.metadata,
        }

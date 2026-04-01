"""Persistent task queue with priority scheduling.

Anthropic principle: Task queuing enables reliable work management
across restarts and provides auditability of all operations.
"""

import heapq
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .task import Task, TaskPriority, TaskResult, TaskStatus


@dataclass
class QueueState:
    """Persistent state of the task queue."""

    tasks: list[dict] = field(default_factory=list)
    completed: list[str] = field(default_factory=list)  # Task IDs
    last_updated: float = field(default_factory=time.time)


class TaskQueue:
    """Priority queue for managing agent tasks.

    Features:
    - Priority-based task ordering
    - Persistent storage to disk
    - Task status tracking
    - Dependency management
    """

    def __init__(self, queue_path: Path):
        self.queue_path = Path(queue_path)
        self.queue_path.parent.mkdir(parents=True, exist_ok=True)
        self._heap: list[Task] = []
        self._task_map: dict[str, Task] = {}
        self._completed: set[str] = set()
        self._load()

    def _load(self) -> None:
        """Load queue state from disk."""
        if not self.queue_path.exists():
            return

        try:
            with open(self.queue_path) as f:
                data = json.load(f)

            # Load pending tasks
            for task_data in data.get("tasks", []):
                task = Task.from_dict(task_data)
                if task.status == TaskStatus.PENDING:
                    heapq.heappush(self._heap, task)
                    self._task_map[task.id] = task

            # Load completed task IDs
            self._completed = set(data.get("completed", []))

        except (json.JSONDecodeError, KeyError) as e:
            print(f"Warning: Failed to load queue state: {e}")

    def _save(self) -> None:
        """Save queue state to disk."""
        data = {
            "tasks": [task.to_dict() for task in self._heap],
            "completed": list(self._completed),
            "last_updated": time.time(),
        }

        with open(self.queue_path, "w") as f:
            json.dump(data, f, indent=2)

    def enqueue(self, task: Task) -> None:
        """Add a task to the queue."""
        if task.id in self._task_map:
            raise ValueError(f"Task {task.id} already exists in queue")

        heapq.heappush(self._heap, task)
        self._task_map[task.id] = task
        self._save()

    def enqueue_batch(self, tasks: list[Task]) -> None:
        """Add multiple tasks to the queue."""
        for task in tasks:
            if task.id not in self._task_map:
                heapq.heappush(self._heap, task)
                self._task_map[task.id] = task
        self._save()

    def dequeue(self) -> Optional[Task]:
        """Get the highest priority task.

        Returns None if queue is empty.
        Skips tasks with unmet dependencies.
        """
        skipped_tasks: list[Task] = []

        # Look for next available task
        while self._heap:
            task = heapq.heappop(self._heap)
            del self._task_map[task.id]

            # Check if dependencies are met
            if self._check_dependencies(task):
                task.status = TaskStatus.IN_PROGRESS
                task.started_at = time.time()
                for skipped in skipped_tasks:
                    heapq.heappush(self._heap, skipped)
                    self._task_map[skipped.id] = skipped
                self._save()
                return task

            skipped_tasks.append(task)

        for skipped in skipped_tasks:
            heapq.heappush(self._heap, skipped)
            self._task_map[skipped.id] = skipped
        if skipped_tasks:
            self._save()

        return None

    def _check_dependencies(self, task: Task) -> bool:
        """Check if all dependencies are completed."""
        for dep_id in task.dependencies:
            if dep_id not in self._completed:
                return False
        return True

    def update_status(
        self, task: Task, result: Optional[TaskResult] = None
    ) -> None:
        """Update task status after execution."""
        if result:
            task.status = result.status
            if result.duration_seconds:
                task.completed_at = task.started_at + result.duration_seconds if task.started_at else None
        else:
            task.status = TaskStatus.CANCELLED

        task.completed_at = task.completed_at or time.time()

        if task.status == TaskStatus.COMPLETED:
            self._completed.add(task.id)

        self._save()

    def get_status(self, task_id: str) -> Optional[TaskStatus]:
        """Get the status of a task."""
        if task_id in self._completed:
            return TaskStatus.COMPLETED
        if task_id in self._task_map:
            return self._task_map[task_id].status
        return None

    def get_pending_count(self) -> int:
        """Get count of pending tasks."""
        return len(self._heap)

    def get_completed_count(self) -> int:
        """Get count of completed tasks."""
        return len(self._completed)

    def clear_completed(self) -> None:
        """Clear the completed tasks list."""
        self._completed.clear()
        self._save()

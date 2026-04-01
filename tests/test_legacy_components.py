"""Regression tests for legacy components that still ship with the repo."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from core.checkpoint import AgentState, Checkpoint, CheckpointManager
from tasks.task import Task, TaskPriority, TaskStatus
from tasks.task_queue import TaskQueue


class CheckpointManagerTests(unittest.TestCase):
    """Tests for checkpoint save/load behavior."""

    def test_save_and_load_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(Path(tmpdir))
            state = AgentState(iteration=10, current_task="Test task")

            saved_path = manager.save(state)
            loaded_state = manager.load_latest()

            self.assertTrue(saved_path.exists())
            self.assertIsNotNone(loaded_state)
            self.assertEqual(loaded_state.iteration, 10)
            self.assertEqual(loaded_state.current_task, "Test task")

    def test_checkpoint_history_respects_retention_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(Path(tmpdir), max_checkpoints=3)

            for index in range(5):
                manager.save(AgentState(iteration=index))
                time.sleep(0.01)

            history = manager.get_checkpoint_history()
            self.assertEqual(len(history), 3)

    def test_checkpoint_round_trip_serialization(self) -> None:
        checkpoint = Checkpoint(
            state=AgentState(iteration=42, metadata={"key": "value"})
        )
        data = checkpoint.to_dict()
        restored = Checkpoint.from_dict(data)

        self.assertEqual(restored.state.iteration, 42)
        self.assertEqual(restored.state.metadata["key"], "value")


class TaskQueueTests(unittest.TestCase):
    """Tests for queue persistence and dependency handling."""

    def test_priority_ordering(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = TaskQueue(Path(tmpdir) / "queue.json")
            queue.enqueue(Task(description="Low", priority=TaskPriority.LOW))
            queue.enqueue(Task(description="High", priority=TaskPriority.HIGH))

            first = queue.dequeue()
            self.assertIsNotNone(first)
            self.assertEqual(first.priority, TaskPriority.HIGH)

    def test_unmet_dependencies_do_not_drop_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = TaskQueue(Path(tmpdir) / "queue.json")
            blocked = Task(description="Blocked", dependencies=["done-task"])
            queue.enqueue(blocked)

            result = queue.dequeue()

            self.assertIsNone(result)
            self.assertEqual(queue.get_pending_count(), 1)
            self.assertEqual(queue.get_status(blocked.id), TaskStatus.PENDING)

    def test_queue_persists_to_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue_path = Path(tmpdir) / "queue.json"
            queue = TaskQueue(queue_path)
            queue.enqueue(Task(description="Persist me"))

            restored = TaskQueue(queue_path)

            self.assertEqual(restored.get_pending_count(), 1)


if __name__ == "__main__":
    unittest.main()

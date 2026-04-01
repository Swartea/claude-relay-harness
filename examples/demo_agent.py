"""Demo agent implementation with actual task processing logic."""

import random
import time

from core.agent_loop import AgentLoop
from core.config import HarnessConfig
from tasks.task import Task, TaskPriority, TaskResult, TaskStatus


class DemoAgent(AgentLoop):
    """Demo agent that processes tasks with simulated work.

    This demonstrates how to extend the base AgentLoop
    with actual task processing logic.
    """

    def _process_task_logic(self, task: Task) -> TaskResult:
        """Process a task with simulated work.

        In production, this would call actual agent models,
        tools, or external services.
        """
        start_time = time.time()

        # Simulate different task types
        task_type = self._determine_task_type(task)

        try:
            if task_type == "analysis":
                result = self._run_analysis_task(task)
            elif task_type == "generation":
                result = self._run_generation_task(task)
            elif task_type == "validation":
                result = self._run_validation_task(task)
            else:
                result = self._run_default_task(task)

            duration = time.time() - start_time
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.COMPLETED,
                output=result,
                duration_seconds=duration,
                metadata={"task_type": task_type},
            )

        except Exception as e:
            duration = time.time() - start_time
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=str(e),
                duration_seconds=duration,
            )

    def _determine_task_type(self, task: Task) -> str:
        """Determine the type of task based on description/tags."""
        desc_lower = task.description.lower()
        tags_lower = [t.lower() for t in task.tags]

        if any(word in desc_lower for word in ["分析", "analyze", "检查", "review"]):
            return "analysis"
        if any(word in desc_lower for word in ["生成", "create", "build", "写", "write"]):
            return "generation"
        if any(word in desc_lower for word in ["验证", "validate", "test", "测试"]):
            return "validation"
        return "default"

    def _run_analysis_task(self, task: Task) -> str:
        """Simulate an analysis task."""
        time.sleep(random.uniform(0.5, 2.0))
        return f"Analysis complete for: {task.description[:50]}"

    def _run_generation_task(self, task: Task) -> str:
        """Simulate a generation task."""
        time.sleep(random.uniform(1.0, 3.0))
        return f"Generated content for: {task.description[:50]}"

    def _run_validation_task(self, task: Task) -> str:
        """Simulate a validation task."""
        time.sleep(random.uniform(0.3, 1.5))

        # Simulate occasional failures for validation
        if random.random() < 0.1:
            raise ValueError("Validation failed: criteria not met")

        return f"Validation passed for: {task.description[:50]}"

    def _run_default_task(self, task: Task) -> str:
        """Simulate a default task."""
        time.sleep(random.uniform(0.5, 2.0))
        return f"Completed: {task.description[:50]}"


def run_demo():
    """Run the demo agent with sample tasks."""
    config = HarnessConfig.from_env()
    agent = DemoAgent(config)

    # Add some demo tasks
    demo_tasks = [
        Task(
            description="分析代码库中的重复代码",
            priority=TaskPriority.NORMAL,
            tags=["analysis", "code"],
            metadata={"auto_approve": True},  # Auto-approve for demo
        ),
        Task(
            description="生成API接口文档",
            priority=TaskPriority.HIGH,
            tags=["generation", "docs"],
            metadata={"auto_approve": True},
        ),
        Task(
            description="验证用户输入数据",
            priority=TaskPriority.LOW,
            tags=["validation"],
            metadata={"auto_approve": False},
        ),
    ]

    from tasks.task_queue import TaskQueue

    queue = TaskQueue(config.task_queue_path)
    queue.enqueue_batch(demo_tasks)

    print("Demo tasks added to queue")
    print("Starting demo agent...")
    agent.run()


if __name__ == "__main__":
    run_demo()

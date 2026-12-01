"""Compatibility API for the retired simulated worker queue.

Real shell background jobs remain available through ShellExecutor. This module
must never claim that a goal was completed without an execution implementation.
"""


class TaskStatus:
    PENDING = 'pending'
    RUNNING = 'running'
    COMPLETED = 'completed'
    FAILED = 'failed'


class TaskManager:
    async def create_task(self, goal: str, context: dict | None = None) -> str:
        raise RuntimeError('Autonomous worker execution is unavailable. No task was started.')

    async def get_task(self, task_id: str) -> dict:
        return {}

    async def list_tasks(self) -> list:
        return []

    async def stop_task(self, task_id: str) -> bool:
        return False

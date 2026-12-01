"""Inert compatibility endpoint for the retired background-agent tool."""
from collections.abc import AsyncGenerator
from typing import Any

from intelligence.tools.base_tool import BaseTool

MESSAGE = "Autonomous worker agents are retired. No task was started or changed."


class TaskSystemTool(BaseTool):
    def __init__(self, task_manager=None):
        pass

    @property
    def name(self) -> str:
        return "task_tool"

    @property
    def description(self) -> str:
        return MESSAGE

    @property
    def input_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {}, "additionalProperties": False}

    def can_use_tool(self, **kwargs) -> bool:
        return False

    async def call(self, **kwargs) -> AsyncGenerator[dict[str, Any], None]:
        yield {"type": "error", "message": MESSAGE}

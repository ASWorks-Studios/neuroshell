"""Compatibility entrypoint for the removed simulated teammate feature."""
from intelligence.tools.base_tool import BaseTool


class TeammateTool(BaseTool):
    @property
    def name(self):
        return 'teammate_tool'

    @property
    def description(self):
        return 'Unavailable: the simulated teammate implementation has been retired.'

    @property
    def input_schema(self):
        return {'type': 'object', 'properties': {}, 'additionalProperties': False}

    def can_use_tool(self, **kwargs):
        return False

    async def call(self, **kwargs):
        yield {'type': 'error', 'message': 'Teammate execution is unavailable. No task was started.'}

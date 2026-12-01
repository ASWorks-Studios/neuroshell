"""Retirement shim: no planner, verifier or trial execution."""
from dataclasses import dataclass


@dataclass
class SwarmResult:
    final_command: str
    explanation: str
    agents_used: list[str]
    is_safe: bool = False


class SwarmOrchestrator:
    def __init__(self, llm_client=None, context_manager=None):
        pass

    def route_task(self, prompt: str) -> SwarmResult:
        return SwarmResult("", "Swarm orchestration is retired; use local commands.", [], False)

"""Inert compatibility types for the retired autonomous project agent."""
from dataclasses import dataclass, field
from enum import Enum

from extensions.error_recovery import SmartErrorRecovery as SmartErrorRecovery

MESSAGE = "Autonomous project agents are retired. Use explicit project scripts or shell commands; no action was performed."


class RetiredAgentError(RuntimeError):
    pass


def _reject(*args, **kwargs):
    raise RetiredAgentError(MESSAGE)


class StepStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    RECOVERED = "recovered"


@dataclass
class AgentStep:
    """Single step in an autonomous task."""
    description: str
    command: str
    status: StepStatus = StepStatus.PENDING
    output: str = ""
    error: str = ""
    duration_ms: float = 0
    retry_count: int = 0
    fix_applied: str = ""


@dataclass
class AgentPlan:
    """Full execution plan for an autonomous task."""
    goal: str
    steps: list[AgentStep] = field(default_factory=list)
    current_step: int = 0
    total_duration_ms: float = 0
    auto_recovery: bool = True
    max_retries: int = 2


class AutonomousAgent:
    """Compatibility tombstone; no templates, execution, retries or callbacks."""
    __init__ = _reject
    plan = _reject
    execute = _reject
    format_plan = _reject

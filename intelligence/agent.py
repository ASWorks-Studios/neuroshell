"""Inert compatibility types for retired autonomous agents."""
import time
from dataclasses import dataclass, field


@dataclass
class AgentStep:
    """A single step in an agent plan."""
    order: int
    action: str  # "shell", "create_file", "check", "install"
    command: str
    description: str = ""
    expected_output: str = ""
    status: str = "pending"  # pending, running, success, healed, failed, skipped
    output: str = ""
    duration_ms: float = 0
    is_destructive: bool = False
    attempts: int = 1
    remediation_cmd: str = ""


@dataclass
class AgentPlan:
    """A complete multi-step agent plan."""
    task: str
    steps: list[AgentStep] = field(default_factory=list)
    status: str = "planned"  # planned, running, completed, failed, aborted
    created: float = field(default_factory=time.time)
    completed_steps: int = 0
    git_snapshot_ref: str = ""
    cwd: str = ""
    shell: str = ""

    @property
    def total_steps(self) -> int:
        return len(self.steps)

    @property
    def progress_pct(self) -> float:
        if not self.steps:
            return 0.0
        return (self.completed_steps / len(self.steps)) * 100.0

    def display(self) -> str:
        lines = [f"\n🤖 Agent Plan: {self.task}", f"   {self.total_steps} steps | {self.status.upper()}", ""]
        icons = {
            "pending": "⬜",
            "running": "🔄",
            "success": "✅",
            "healed": "⚡",
            "failed": "❌",
            "skipped": "⏭️",
        }
        for step in self.steps:
            icon = icons.get(step.status, "⬜")
            healed_tag = " (AUTO-HEALED)" if step.status == "healed" else ""
            lines.append(f"  {icon} Step {step.order}: {step.description}{healed_tag}")
            lines.append(f"     $ {step.command}")
            if step.remediation_cmd:
                lines.append(f"     ↳ Remediation: {step.remediation_cmd}")
        return "\n".join(lines)


class AgentPlanner:
    def __init__(self, llm_client=None, executor=None, safety_checker=None):
        pass

    def plan(self, task: str, cwd: str = '', shell: str = '') -> AgentPlan | None:
        return None

    def execute(self, plan, on_step=None, confirm_fn=None):
        raise RuntimeError('Autonomous agent execution is retired; use reviewed local commands.')

    def execute_plan(self, plan, **kwargs):
        raise RuntimeError("Autonomous agent execution is retired; use reviewed local commands.")

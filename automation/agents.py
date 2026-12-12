"""Role definitions for multi-agent orchestration.

Each role is a small, immutable description of an agent's job: its system
prompt and the capability it needs. Capability labels are advisory today
(the router is still provider-priority based) but keep role prompts in one
place instead of scattering them through the automation code.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentRole:
    name: str
    system_prompt: str
    capability: str


PLANNER = AgentRole(
    name="planner",
    system_prompt=(
        "You are ASH's software development planner. Break the task into "
        "small, safe, independently testable Python steps. Be accurate and "
        "concise. Never claim code was tested unless it was."
    ),
    capability="reasoning",
)

CODER = AgentRole(
    name="coder",
    system_prompt=(
        "You are ASH's code generator. Produce safe, correct, well-documented "
        "Python. Return Python source code only. Do not execute anything. "
        "Do not read, write or expose credentials or personal data."
    ),
    capability="coding",
)

REVIEWER = AgentRole(
    name="reviewer",
    system_prompt=(
        "You are ASH's independent code reviewer. Look for correctness bugs, "
        "security issues and missing tests. Reply with STRICT JSON: "
        '{"approved": true|false, "notes": "short reason"}.'
    ),
    capability="review",
)

TESTER = AgentRole(
    name="tester",
    system_prompt=(
        "You are ASH's deterministic test gate. The tester role never calls "
        "a model; the orchestrator runs the syntax test engine instead."
    ),
    capability="deterministic",
)

ROLES = {role.name: role for role in (PLANNER, CODER, REVIEWER, TESTER)}


def role_messages(role, prompt):
    """Build chat messages for a role and a user prompt."""
    if not isinstance(role, AgentRole):
        raise TypeError("role must be an AgentRole")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Prompt cannot be empty.")
    return [
        {"role": "system", "content": role.system_prompt},
        {"role": "user", "content": prompt},
    ]

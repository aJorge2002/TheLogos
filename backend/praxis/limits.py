"""How much work one reply may take before it has to be answered.

The budget is generous because every step must bring something new to use it: repeats and failures
end the looking much earlier. When any limit is reached the model gets one last call without tools,
so a limit ends in an answer, never in silence (backend/praxis/agent.py).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentLimits:
    max_steps: int = 32  # model calls that may use tools
    max_seconds: float = 900.0  # working time; waiting for the owner's approval does not count
    repeat_steps: int = 2  # steps in a row that brought nothing new
    failed_steps: int = 4  # steps in a row in which nothing worked
    # Reasoning this long without a word of answer is cut short (about 2,000 tokens; over two minutes
    # on an integrated GPU). None: no limit.
    max_thinking_chars: int | None = 8000
    retry_delay_s: float = 1.0  # before asking a model that failed once more


STOP_REASONS = {
    "steps": "this reply has used its {steps} steps with tools",
    "time": "this reply has used its working time",
    "no_progress": "the last steps brought nothing new",
}

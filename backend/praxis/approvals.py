"""Approvals: a tool call waits here until the user approves or denies it.

Pending approvals live in memory. If the request that is waiting goes away (the user
closes the window, presses Stop, or the server restarts), nothing runs: an approval that is
never given is a denial.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import anyio

DEFAULT_TIMEOUT_S = 600.0


@dataclass
class PendingApproval:
    id: str
    tool: str
    arguments: dict[str, Any]
    risk: str
    reason: str
    tool_call_id: str
    conversation_id: int | None
    created_at: str
    expires_at: str
    event: anyio.Event = field(default_factory=anyio.Event, repr=False)
    approved: bool | None = None

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool": self.tool,
            "arguments": self.arguments,
            "risk": self.risk,
            "reason": self.reason,
            "tool_call_id": self.tool_call_id,
            "conversation_id": self.conversation_id,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
        }


class ApprovalBroker:
    def __init__(self, timeout_s: float = DEFAULT_TIMEOUT_S) -> None:
        self.timeout_s = timeout_s
        self._pending: dict[str, PendingApproval] = {}

    def open(
        self,
        *,
        tool: str,
        arguments: dict[str, Any],
        risk: str,
        reason: str,
        tool_call_id: str,
        conversation_id: int | None = None,
    ) -> PendingApproval:
        now = datetime.now(timezone.utc)
        approval = PendingApproval(
            id=secrets.token_urlsafe(12),
            tool=tool,
            arguments=arguments,
            risk=risk,
            reason=reason,
            tool_call_id=tool_call_id,
            conversation_id=conversation_id,
            created_at=now.isoformat(timespec="seconds"),
            expires_at=(now + timedelta(seconds=self.timeout_s)).isoformat(timespec="seconds"),
        )
        self._pending[approval.id] = approval
        return approval

    def resolve(self, approval_id: str, *, approve: bool) -> bool:
        approval = self._pending.get(approval_id)
        if approval is None or approval.approved is not None:
            return False
        approval.approved = approve
        approval.event.set()
        return True

    async def wait(self, approval: PendingApproval) -> tuple[bool, str]:
        """Return (approved, decided_by). Times out as a denial."""
        try:
            with anyio.move_on_after(self.timeout_s):
                await approval.event.wait()
            if approval.approved is None:
                return False, "timeout"
            return approval.approved, "user"
        finally:
            self._pending.pop(approval.id, None)

    def discard(self, approval_id: str) -> None:
        """Withdraw an approval whose request went away (Stop, window closed)."""
        approval = self._pending.pop(approval_id, None)
        if approval is not None and approval.approved is None:
            approval.approved = False
            approval.event.set()

    def pending(self) -> list[dict[str, Any]]:
        return [a.public() for a in self._pending.values() if a.approved is None]

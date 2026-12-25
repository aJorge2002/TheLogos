"""Whose turn it is on the graphics chip: the owner's chat goes before background work.

Departments and plans use the same chip as the chat, often with another model. Side by side both crawl,
and a chat can wait minutes for its first word. So background replies wait while a chat is being
answered, and one that has not started writing its answer yet gives way and starts over afterwards.
"""

from __future__ import annotations

import time


class ChatFirst:
    def __init__(self, grace_s: float = 8.0) -> None:
        self.grace_s = grace_s  # after a chat reply, room for the next message
        self.active = 0
        self._ended: float | None = None

    def enter(self) -> None:
        self.active += 1

    def leave(self) -> None:
        self.active -= 1
        self._ended = time.monotonic()

    @property
    def busy(self) -> bool:
        return self.active > 0 or (self._ended is not None and time.monotonic() - self._ended < self.grace_s)

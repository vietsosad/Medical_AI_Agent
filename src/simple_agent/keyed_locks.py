"""Per-key asyncio locks that clean up after themselves.

Used by the pilot routes to serialise everything that touches one case (or one
opening submission) inside this process: a retried request waits for the
original to finish and then finds its committed result instead of running a
second model turn. Across processes the database constraints still decide
(see ``uq_simple_chat_sessions_patient_submission``).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Hashable
from contextlib import asynccontextmanager


class KeyedLocks:
    def __init__(self) -> None:
        self._locks: dict[Hashable, tuple[asyncio.Lock, int]] = {}

    @asynccontextmanager
    async def hold(self, key: Hashable) -> AsyncIterator[None]:
        lock, users = self._locks.get(key, (None, 0))
        if lock is None:
            lock = asyncio.Lock()
        self._locks[key] = (lock, users + 1)
        try:
            async with lock:
                yield
        finally:
            current_lock, current_users = self._locks[key]
            if current_users <= 1:
                self._locks.pop(key, None)
            else:
                self._locks[key] = (current_lock, current_users - 1)

    def __len__(self) -> int:
        return len(self._locks)

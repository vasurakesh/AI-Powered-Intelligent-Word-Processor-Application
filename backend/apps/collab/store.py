"""Where the shared (Yjs) state of each document being co-edited lives.

The state is a list of binary Yjs updates per document. It is shared by every
web worker process, so it lives in Redis in production; without Redis (local
development, tests) a process-local store is used.

The shared state only exists while people are editing: every connected editor
refreshes its expiry, and it expires ``ROOM_TTL`` seconds after the last one
leaves. The next person to open the document starts a fresh session from the
saved HTML, so the database stays the single source of truth.
"""
from __future__ import annotations

import asyncio
import threading
import time

from django.conf import settings

from pycrdt import merge_updates

ROOM_TTL = 90           # seconds the shared state survives after the last editor leaves
SEED_LOCK_TTL = 15      # seconds one client has to load the saved document into an empty room
COMPACT_AFTER = 200     # merge the stored updates once there are more than this many


def _key(document_id: str, part: str) -> str:
    return f"wp:collab:{document_id}:{part}"


class MemoryStore:
    """Process-local store (development and tests)."""

    _lock = threading.Lock()
    _updates: dict[str, list[bytes]] = {}
    _expires: dict[str, float] = {}
    _seed: dict[str, tuple[str, float]] = {}

    def _purge(self, document_id: str):
        if self._expires.get(document_id, float("inf")) < time.monotonic():
            self._updates.pop(document_id, None)
            self._expires.pop(document_id, None)

    async def load(self, document_id: str) -> list[bytes]:
        with self._lock:
            self._purge(document_id)
            return list(self._updates.get(document_id, []))

    async def append(self, document_id: str, update: bytes) -> int:
        with self._lock:
            self._purge(document_id)
            items = self._updates.setdefault(document_id, [])
            items.append(update)
            self._expires[document_id] = time.monotonic() + ROOM_TTL
            return len(items)

    async def compact(self, document_id: str) -> None:
        with self._lock:
            items = self._updates.get(document_id)
            if items and len(items) > 1:
                self._updates[document_id] = [merge_updates(*items)]

    async def touch(self, document_id: str) -> None:
        with self._lock:
            if document_id in self._updates:
                self._expires[document_id] = time.monotonic() + ROOM_TTL

    async def acquire_seed(self, document_id: str, owner: str) -> bool:
        with self._lock:
            current = self._seed.get(document_id)
            if current and current[1] > time.monotonic() and current[0] != owner:
                return False
            self._seed[document_id] = (owner, time.monotonic() + SEED_LOCK_TTL)
            return True

    async def release_seed(self, document_id: str, owner: str) -> None:
        with self._lock:
            if self._seed.get(document_id, ("",))[0] == owner:
                self._seed.pop(document_id, None)

    def clear_sync(self, document_id: str) -> None:
        with self._lock:
            self._updates.pop(document_id, None)
            self._expires.pop(document_id, None)
            self._seed.pop(document_id, None)


class RedisStore:
    def __init__(self, url: str):
        self.url = url
        self._clients: dict[int, object] = {}
        self._sync_client = None

    def _client(self):
        import redis.asyncio as aioredis

        loop_id = id(asyncio.get_running_loop())
        client = self._clients.get(loop_id)
        if client is None:
            client = aioredis.from_url(self.url)
            self._clients[loop_id] = client
        return client

    async def load(self, document_id: str) -> list[bytes]:
        return list(await self._client().lrange(_key(document_id, "updates"), 0, -1))

    async def append(self, document_id: str, update: bytes) -> int:
        key = _key(document_id, "updates")
        async with self._client().pipeline(transaction=True) as pipe:
            pipe.rpush(key, update)
            pipe.expire(key, ROOM_TTL)
            length, _ = await pipe.execute()
        return int(length)

    async def compact(self, document_id: str) -> None:
        from redis.exceptions import WatchError

        key = _key(document_id, "updates")
        async with self._client().pipeline(transaction=True) as pipe:
            try:
                await pipe.watch(key)
                items = await pipe.lrange(key, 0, -1)
                if len(items) < 2:
                    return
                merged = merge_updates(*items)
                pipe.multi()
                pipe.delete(key)
                pipe.rpush(key, merged)
                pipe.expire(key, ROOM_TTL)
                await pipe.execute()
            except WatchError:
                pass  # someone appended meanwhile; compact next time

    async def touch(self, document_id: str) -> None:
        await self._client().expire(_key(document_id, "updates"), ROOM_TTL)

    async def acquire_seed(self, document_id: str, owner: str) -> bool:
        client = self._client()
        key = _key(document_id, "seed")
        if await client.set(key, owner, nx=True, ex=SEED_LOCK_TTL):
            return True
        current = await client.get(key)
        return current is not None and current.decode() == owner

    async def release_seed(self, document_id: str, owner: str) -> None:
        client = self._client()
        key = _key(document_id, "seed")
        current = await client.get(key)
        if current is not None and current.decode() == owner:
            await client.delete(key)

    def clear_sync(self, document_id: str) -> None:
        import redis

        if self._sync_client is None:
            self._sync_client = redis.Redis.from_url(self.url)
        self._sync_client.delete(_key(document_id, "updates"), _key(document_id, "seed"))


_store = None


def get_store():
    global _store
    if _store is None:
        url = getattr(settings, "REDIS_URL", "")
        _store = RedisStore(url) if url else MemoryStore()
    return _store


def reset_store_for_tests():
    global _store
    _store = None
    MemoryStore._updates.clear()
    MemoryStore._expires.clear()
    MemoryStore._seed.clear()

"""WebSocket endpoint for real-time AI assistance.

Protocol (JSON):
  client -> {"id": "r1", "type": "analyze"|"proofread"|"predict"|"assist"|"cancel", "payload": {...}}
  server -> {"id": "r1", "type": "...", "ok": true, "data": {...}} or {"ok": false, "error": "...", "code": "..."}

A newer request of the same type (analyze / predict) cancels the older one,
so stale results never reach the editor and the server does no wasted work.
"""
from __future__ import annotations

import asyncio
import logging
import time

from asgiref.sync import sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .service import AIError, AIService

logger = logging.getLogger("apps.ai")

MAX_MESSAGES_PER_MINUTE = 600
MAX_PAYLOAD_CHARS = 200_000


class AIConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=4401)
            return
        self.tasks: dict[str, asyncio.Task] = {}
        self.window_start = time.monotonic()
        self.window_count = 0
        await self.accept()
        await self.send_json({"type": "hello", "ok": True})

    async def disconnect(self, code):
        for task in getattr(self, "tasks", {}).values():
            task.cancel()

    def _rate_limited(self) -> bool:
        now = time.monotonic()
        if now - self.window_start > 60:
            self.window_start, self.window_count = now, 0
        self.window_count += 1
        return self.window_count > MAX_MESSAGES_PER_MINUTE

    async def receive_json(self, content, **kwargs):
        if not isinstance(content, dict):
            return
        req_id = str(content.get("id", ""))[:64]
        req_type = content.get("type")
        payload = content.get("payload") or {}
        if req_type == "ping":
            await self.send_json({"id": req_id, "type": "pong", "ok": True})
            return
        if req_type == "cancel":
            channel = payload.get("channel")
            task = self.tasks.pop(channel, None)
            if task:
                task.cancel()
            return
        if req_type not in {"analyze", "predict", "assist", "proofread"}:
            await self.send_json({"id": req_id, "type": req_type, "ok": False, "error": "Unknown request type.", "code": "invalid"})
            return
        if self._rate_limited():
            await self.send_json({"id": req_id, "type": req_type, "ok": False, "error": "Too many requests.", "code": "rate_limited"})
            return
        if sum(len(str(v)) for v in payload.values()) > MAX_PAYLOAD_CHARS:
            await self.send_json({"id": req_id, "type": req_type, "ok": False, "error": "Request too large.", "code": "too_large"})
            return
        channel = payload.get("channel") or req_type
        if req_type in {"analyze", "predict", "proofread"} or channel != "assist":
            previous = self.tasks.pop(channel, None)
            if previous and not previous.done():
                previous.cancel()
        task = asyncio.create_task(self._run(req_id, req_type, payload))
        self.tasks[channel] = task

    async def _run(self, req_id, req_type, payload):
        user = self.scope["user"]
        try:
            data = await sync_to_async(_dispatch, thread_sensitive=False)(user, req_type, payload)
            await self.send_json({"id": req_id, "type": req_type, "ok": True, "data": data})
        except asyncio.CancelledError:
            raise
        except AIError as exc:
            await self.send_json({"id": req_id, "type": req_type, "ok": False, "error": str(exc), "code": exc.code})
        except Exception:
            logger.exception("AI websocket request failed")
            await self.send_json({"id": req_id, "type": req_type, "ok": False, "error": "AI processing failed.", "code": "server_error"})


def _dispatch(user, req_type, payload):
    from django.db import close_old_connections

    close_old_connections()
    try:
        service = AIService(user)
        document_id = payload.get("document_id") or None
        if req_type == "analyze":
            return {"results": service.analyze_blocks(payload.get("blocks") or [], str(payload.get("context") or ""),
                                                      document_id=document_id)}
        if req_type == "proofread":
            return {"results": service.proofread_blocks(payload.get("blocks") or [], document_id=document_id)}
        if req_type == "predict":
            return service.predict(str(payload.get("before") or ""), str(payload.get("after") or ""),
                                   str(payload.get("context") or ""), bool(payload.get("completion", True)),
                                   bool(payload.get("next_words", True)), document_id=document_id)
        return service.assist(str(payload.get("operation") or ""), str(payload.get("text") or ""),
                              payload.get("options") or {}, str(payload.get("context") or ""), document_id=document_id)
    finally:
        close_old_connections()

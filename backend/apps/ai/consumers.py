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
import threading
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
        self.stops: dict[str, threading.Event] = {}
        self.window_start = time.monotonic()
        self.window_count = 0
        await self.accept()
        await self.send_json({"type": "hello", "ok": True})

    async def disconnect(self, code):
        for task in getattr(self, "tasks", {}).values():
            task.cancel()
        for stop in getattr(self, "stops", {}).values():
            stop.set()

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
            stop = self.stops.pop(channel, None)
            if stop:
                stop.set()  # stops the model's streaming answer in the worker thread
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
            old_stop = self.stops.pop(channel, None)
            if old_stop:
                old_stop.set()
        stop = threading.Event()
        self.stops[channel] = stop
        task = asyncio.create_task(self._run(req_id, req_type, payload, stop))
        self.tasks[channel] = task

    async def _run(self, req_id, req_type, payload, stop=None):
        user = self.scope["user"]
        loop = asyncio.get_running_loop()

        def on_delta(text):
            # Called from the worker thread while the model writes; forwards the text so far to the browser.
            if stop is None or not stop.is_set():
                asyncio.run_coroutine_threadsafe(
                    self.send_json({"id": req_id, "type": req_type, "ok": True, "partial": True, "data": {"text": text}}), loop)

        stream = req_type == "assist" and bool(payload.get("stream"))
        try:
            data = await sync_to_async(_dispatch, thread_sensitive=False)(user, req_type, payload,
                                                                          on_delta if stream else None, stop)
            await self.send_json({"id": req_id, "type": req_type, "ok": True, "data": data})
        except asyncio.CancelledError:
            raise
        except AIError as exc:
            await self.send_json({"id": req_id, "type": req_type, "ok": False, "error": str(exc), "code": exc.code})
        except Exception:
            logger.exception("AI websocket request failed")
            await self.send_json({"id": req_id, "type": req_type, "ok": False, "error": "AI processing failed.", "code": "server_error"})


def _dispatch(user, req_type, payload, on_delta=None, stop=None):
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
                              payload.get("options") or {}, str(payload.get("context") or ""), document_id=document_id,
                              on_delta=on_delta, cancelled=stop)
    finally:
        close_old_connections()


class SpeechConsumer(AsyncJsonWebsocketConsumer):
    """Dictation stream: offline speech-to-text (see apps/ai/speech.py).

    client -> {"type": "start"}                   server -> {"type": "ready", "engine": ..., "streaming": bool}
    client -> binary frames: 16 kHz mono 16-bit little-endian PCM (up to ~1 s each)
                                                  server -> {"type": "partial", "text": ...} (words so far)
                                                            {"type": "final", "text": ...} (an utterance)
    client -> {"type": "stop"}                    server -> any last "final", then {"type": "stopped"}
    errors: {"type": "error", "code": ..., "error": ...}
    """

    active_sessions = 0
    MAX_FRAME_BYTES = 64_000

    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=4401)
            return
        self.session = None
        self.counted = False
        self.started_at = 0.0
        self.lock = asyncio.Lock()
        await self.accept()

    async def disconnect(self, code):
        self._release()

    def _release(self):
        if getattr(self, "counted", False):
            SpeechConsumer.active_sessions -= 1
            self.counted = False
        self.session = None

    async def _error(self, code: str, message: str):
        await self.send_json({"type": "error", "code": code, "error": message})

    async def receive(self, text_data=None, bytes_data=None, **kwargs):
        if bytes_data is not None:
            await self._audio(bytes_data)
            return
        await super().receive(text_data=text_data, bytes_data=None, **kwargs)

    async def receive_json(self, content, **kwargs):
        from django.conf import settings

        from . import speech

        kind = content.get("type") if isinstance(content, dict) else None
        if kind == "start":
            async with self.lock:
                if self.session is not None:
                    await self.send_json({"type": "ready", "engine": speech.engine_name(), "streaming": self.session.streaming})
                    return
                if SpeechConsumer.active_sessions >= settings.SPEECH_MAX_SESSIONS:
                    await self._error("busy", "Too many people are dictating right now. Try again in a minute.")
                    return
                try:
                    session = await sync_to_async(speech.create_session, thread_sensitive=False)()
                except speech.SpeechError as exc:
                    await self._error(exc.code, str(exc))
                    return
                except Exception:
                    logger.exception("Could not start speech recognition")
                    await self._error("server_error", "Speech recognition could not start on the server.")
                    return
                SpeechConsumer.active_sessions += 1
                self.counted = True
                self.session = session
                self.started_at = time.monotonic()
                await self.send_json({"type": "ready", "engine": speech.engine_name(), "streaming": session.streaming})
        elif kind == "stop":
            async with self.lock:
                session = self.session
                if session is not None:
                    await self._run(session.finish)
                self._release()
            await self.send_json({"type": "stopped"})
        elif kind == "ping":
            await self.send_json({"type": "pong"})
        else:
            await self._error("invalid", "Unknown message type.")

    async def _audio(self, data: bytes):
        from django.conf import settings

        if self.session is None:
            return  # audio still in flight after "stop"
        if len(data) > self.MAX_FRAME_BYTES or len(data) % 2:
            await self._error("invalid", "Audio frames must be 16-bit PCM and at most 64 kB.")
            return
        if time.monotonic() - self.started_at > settings.SPEECH_MAX_SESSION_SECONDS:
            async with self.lock:
                if self.session is not None:
                    await self._run(self.session.finish)
                self._release()
            await self._error("time_limit", "Dictation stopped after the maximum session length. Start it again to continue.")
            return
        async with self.lock:
            if self.session is not None:
                await self._run(self.session.accept, data)

    async def _run(self, func, *args):
        from . import speech

        try:
            events = await sync_to_async(func, thread_sensitive=False)(*args)
        except speech.SpeechError as exc:
            await self._error(exc.code, str(exc))
            return
        except Exception:
            logger.exception("Speech recognition failed")
            await self._error("server_error", "Speech recognition failed on the server.")
            return
        for event in events:
            await self.send_json(event)

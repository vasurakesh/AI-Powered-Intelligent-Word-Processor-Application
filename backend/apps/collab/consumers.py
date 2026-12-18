"""WebSocket endpoint for real-time co-editing (Yjs over the y-websocket protocol).

One "room" per document. Every edit is a Yjs update: the consumer stores it (so
people who join later get the whole document) and relays it to everyone else in
the room through the channel layer, which spans all web worker processes.
Presence (names and cursors) is relayed but never stored.

The very first person to open a document that nobody is editing gets a "seed"
grant and loads the saved HTML into the shared document; everyone else waits
for that content to arrive. Viewers never seed and their edits are ignored.
"""
from __future__ import annotations

import asyncio
import logging

from asgiref.sync import sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from pycrdt import get_state, get_update, merge_updates

from . import protocol as p
from .store import COMPACT_AFTER, get_store

logger = logging.getLogger("apps.collab")

MAX_MESSAGE_BYTES = 16 * 1024 * 1024
HEARTBEAT_SECONDS = 20


def group_name(document_id) -> str:
    return f"collab.{document_id}"


@sync_to_async
def _permission(user, document_id) -> str | None:
    from apps.documents.models import DocumentMaster
    from apps.documents.services import get_permission

    document = DocumentMaster.objects.filter(pk=document_id, is_deleted=False).first()
    if document is None:
        return None
    return get_permission(user, document)


class CollabConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.document_id = str(self.scope["url_route"]["kwargs"]["document_id"])
        self.group = group_name(self.document_id)
        self.joined = False
        self.awareness_clients: dict[int, int] = {}
        self.heartbeat: asyncio.Task | None = None
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=4401)
            return
        permission = await _permission(user, self.document_id)
        if permission is None:
            await self.close(code=4404)
            return
        self.can_edit = permission in {"owner", "edit"}
        self.store = get_store()
        await self.channel_layer.group_add(self.group, self.channel_name)
        self.joined = True
        await self.accept()
        await self.send_control({"t": "hello", "readonly": not self.can_edit})
        # Ask the client for anything it has that the room lacks (e.g. edits made while offline).
        state = await self._merged_state()
        await self.send(bytes_data=p.sync_message(p.SYNC_STEP1, get_state(state) if state else p.EMPTY_STATE_VECTOR))
        # Everyone already here resends their presence, so the newcomer sees their cursors at once.
        await self._broadcast(p.query_awareness_message())
        self.heartbeat = asyncio.create_task(self._heartbeat())

    async def disconnect(self, code):
        if self.heartbeat:
            self.heartbeat.cancel()
        if not self.joined:
            return
        if self.awareness_clients:
            await self._broadcast(p.awareness_message(p.awareness_removal(self.awareness_clients)))
        await self.store.release_seed(self.document_id, self.channel_name)
        await self.channel_layer.group_discard(self.group, self.channel_name)

    async def _heartbeat(self):
        try:
            while True:
                await asyncio.sleep(HEARTBEAT_SECONDS)
                await self.store.touch(self.document_id)
        except asyncio.CancelledError:
            pass
        except Exception:  # pragma: no cover - Redis hiccup; the next heartbeat retries
            logger.warning("Co-editing heartbeat failed", exc_info=True)

    # ------------------------------------------------------------ helpers
    async def _merged_state(self) -> bytes:
        updates = await self.store.load(self.document_id)
        if not updates:
            return b""
        return updates[0] if len(updates) == 1 else merge_updates(*updates)

    async def _broadcast(self, data: bytes):
        await self.channel_layer.group_send(self.group, {"type": "collab.relay", "data": data, "sender": self.channel_name})

    async def send_control(self, payload: dict):
        await self.send(bytes_data=p.control_message(payload))

    # ----------------------------------------------------- channel layer
    async def collab_relay(self, event):
        if event.get("sender") != self.channel_name:
            await self.send(bytes_data=event["data"])

    async def collab_reset(self, event):
        await self.send_control({"t": "reset", "by": event.get("by", "")})
        await self.close(code=4409)

    # ------------------------------------------------------------ receive
    async def receive(self, text_data=None, bytes_data=None):
        if not bytes_data:
            return
        if len(bytes_data) > MAX_MESSAGE_BYTES:
            await self.close(code=4413)
            return
        try:
            await self._handle(bytes_data)
        except p.ProtocolError as exc:
            logger.info("Bad co-editing message for %s: %s", self.document_id, exc)
            await self.close(code=4400)

    async def _handle(self, data: bytes):
        reader = p.Reader(data)
        kind = reader.var_uint()
        if kind == p.SYNC:
            step = reader.var_uint()
            payload = reader.var_bytes()
            if step == p.SYNC_STEP1:
                state = await self._merged_state()
                reply = get_update(state, payload) if state else p.EMPTY_UPDATE
                await self.send(bytes_data=p.sync_message(p.SYNC_STEP2, reply))
            elif step in (p.SYNC_STEP2, p.SYNC_UPDATE):
                await self._apply_update(payload)
            else:
                raise p.ProtocolError("unknown sync step")
        elif kind == p.AWARENESS:
            update = reader.var_bytes()
            try:
                for client_id, (clock, removed) in p.read_awareness_clocks(update).items():
                    if removed:
                        self.awareness_clients.pop(client_id, None)
                    else:
                        self.awareness_clients[client_id] = clock
            except (p.ProtocolError, UnicodeDecodeError) as exc:
                raise p.ProtocolError("bad awareness update") from exc
            await self._broadcast(p.awareness_message(update))
        elif kind == p.QUERY_AWARENESS:
            await self._broadcast(p.query_awareness_message())
        elif kind == p.SEED_REQUEST:
            await self._seed_request()
        # Other message types (auth, unknown) are ignored.

    async def _apply_update(self, update: bytes):
        if not self.can_edit:
            return  # viewers cannot change the document
        if update == p.EMPTY_UPDATE:
            return
        try:
            get_state(update)  # validates the update before anyone else receives it
        except Exception as exc:
            raise p.ProtocolError("invalid Yjs update") from exc
        count = await self.store.append(self.document_id, update)
        await self._broadcast(p.sync_message(p.SYNC_UPDATE, update))
        if count > COMPACT_AFTER:
            await self.store.compact(self.document_id)

    async def _seed_request(self):
        if await self.store.load(self.document_id):
            await self.send_control({"t": "ready"})
        elif not self.can_edit:
            await self.send_control({"t": "empty"})
        elif await self.store.acquire_seed(self.document_id, self.channel_name):
            await self.send_control({"t": "seed"})
        else:
            await self.send_control({"t": "wait"})


def reset_room(document_id, by: str = "") -> None:
    """Drop the shared state of a document and make everyone reload it from the database.

    Called when the saved content is replaced outside the editor (restoring a version)."""
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer

    get_store().clear_sync(str(document_id))
    layer = get_channel_layer()
    if layer is not None:
        try:
            async_to_sync(layer.group_send)(group_name(document_id), {"type": "collab.reset", "by": by})
        except Exception:  # pragma: no cover - never block the restore itself
            logger.warning("Could not notify co-editors of %s", document_id, exc_info=True)

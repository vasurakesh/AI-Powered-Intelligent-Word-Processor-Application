"""Real-time co-editing: the y-websocket protocol endpoint."""
import asyncio

import pytest
from asgiref.sync import sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from pycrdt import Doc, Text

from apps.collab import protocol as p
from apps.collab.routing import websocket_urlpatterns
from apps.collab.store import reset_store_for_tests
from apps.documents import services
from apps.documents.models import DocumentSharing

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.asyncio]

app = URLRouter(websocket_urlpatterns)


@pytest.fixture(autouse=True)
def _fresh_store():
    reset_store_for_tests()
    yield
    reset_store_for_tests()


async def connect(user, document_id):
    comm = WebsocketCommunicator(app, f"/ws/collab/{document_id}/")
    comm.scope["user"] = user
    connected, code = await comm.connect()
    return comm, connected, code


def parse(frame: bytes):
    r = p.Reader(frame)
    kind = r.var_uint()
    if kind == p.SYNC:
        return kind, r.var_uint(), r.var_bytes()
    if kind == p.CONTROL:
        import json

        return kind, json.loads(r.var_string())
    if kind == p.AWARENESS:
        return kind, r.var_bytes()
    return (kind,)


async def receive(comm, timeout=2):
    return parse(await comm.receive_from(timeout=timeout))


async def join(user, document_id):
    """Connect and consume the hello + server sync step 1."""
    comm, connected, _ = await connect(user, document_id)
    assert connected
    assert (await receive(comm))[0] == p.CONTROL
    msg = await receive(comm)
    assert msg[0] == p.SYNC and msg[1] == p.SYNC_STEP1
    return comm


def edit(doc: Doc, text: str) -> bytes:
    before = doc.get_state()
    doc.get("body", type=Text).insert(len(doc.get("body", type=Text)), text)
    return doc.get_update(before)


@pytest.fixture
def document(user):
    return services.create_document(user, "Shared", "<p>Hello</p>")


async def test_requires_login_and_permission(document, other_user):
    from django.contrib.auth.models import AnonymousUser

    comm, connected, code = await connect(AnonymousUser(), document.pk)
    assert not connected and code == 4401
    comm, connected, code = await connect(other_user, document.pk)
    assert not connected and code == 4404


async def test_first_editor_seeds_and_second_waits(document, user, other_user):
    await sync_to_async(DocumentSharing.objects.create)(document=document, shared_with=other_user, permission="edit")
    a = await join(user, document.pk)
    b = await join(other_user, document.pk)
    await a.send_to(bytes_data=p.write_var_uint(p.SEED_REQUEST))
    assert await receive(a) == (p.CONTROL, {"t": "seed"})
    await b.send_to(bytes_data=p.write_var_uint(p.SEED_REQUEST))
    assert await receive(b) == (p.CONTROL, {"t": "wait"})
    # A seeds; B receives the update live and later joiners get it through sync step 2.
    doc_a = Doc()
    update = edit(doc_a, "Hello")
    await a.send_to(bytes_data=p.sync_message(p.SYNC_UPDATE, update))
    msg = await receive(b)
    assert msg[:2] == (p.SYNC, p.SYNC_UPDATE)
    doc_b = Doc()
    doc_b.apply_update(msg[2])
    assert str(doc_b.get("body", type=Text)) == "Hello"
    await b.send_to(bytes_data=p.write_var_uint(p.SEED_REQUEST))
    assert await receive(b) == (p.CONTROL, {"t": "ready"})

    c = await join(user, document.pk)
    await c.send_to(bytes_data=p.sync_message(p.SYNC_STEP1, Doc().get_state()))
    msg = await receive(c)
    assert msg[:2] == (p.SYNC, p.SYNC_STEP2)
    doc_c = Doc()
    doc_c.apply_update(msg[2])
    assert str(doc_c.get("body", type=Text)) == "Hello"
    for comm in (a, b, c):
        await comm.disconnect()


async def test_viewer_cannot_edit_or_seed(document, user, other_user):
    await sync_to_async(DocumentSharing.objects.create)(document=document, shared_with=other_user, permission="view")
    viewer, connected, _ = await connect(other_user, document.pk)
    assert connected
    assert await receive(viewer) == (p.CONTROL, {"t": "hello", "readonly": True})
    await receive(viewer)  # sync step 1
    await viewer.send_to(bytes_data=p.write_var_uint(p.SEED_REQUEST))
    assert await receive(viewer) == (p.CONTROL, {"t": "empty"})
    await viewer.send_to(bytes_data=p.sync_message(p.SYNC_UPDATE, edit(Doc(), "spam")))
    editor = await join(user, document.pk)
    await editor.send_to(bytes_data=p.write_var_uint(p.SEED_REQUEST))
    assert await receive(editor) == (p.CONTROL, {"t": "seed"})  # the viewer's edit was not stored
    await viewer.disconnect()
    await editor.disconnect()


async def test_awareness_is_relayed_and_cleared_on_disconnect(document, user):
    a = await join(user, document.pk)
    b = await join(user, document.pk)
    # A is told to resend presence when B joins.
    assert await receive(a) == (p.QUERY_AWARENESS,)
    state = b'{"user":{"name":"alice"}}'
    update = p.write_var_uint(1) + p.write_var_uint(42) + p.write_var_uint(3) + p.write_var_bytes(state)
    await a.send_to(bytes_data=p.awareness_message(update))
    assert await receive(b) == (p.AWARENESS, update)
    await a.disconnect()
    kind, removal = await receive(b)
    assert kind == p.AWARENESS
    assert p.read_awareness_clocks(removal) == {42: (4, True)}
    await b.disconnect()


async def test_invalid_update_closes_connection(document, user):
    a = await join(user, document.pk)
    await a.send_to(bytes_data=p.sync_message(p.SYNC_UPDATE, b"\xff\xff\xff"))
    out = await a.receive_output(timeout=2)
    assert out["type"] == "websocket.close" and out["code"] == 4400


async def test_restoring_a_version_resets_the_room(document, user):
    a = await join(user, document.pk)
    await a.send_to(bytes_data=p.sync_message(p.SYNC_UPDATE, edit(Doc(), "draft")))
    await asyncio.sleep(0.1)
    from apps.collab.consumers import reset_room

    await sync_to_async(reset_room)(document.pk, by="alice")
    assert await receive(a) == (p.CONTROL, {"t": "reset", "by": "alice"})
    b = await join(user, document.pk)
    await b.send_to(bytes_data=p.write_var_uint(p.SEED_REQUEST))
    assert await receive(b) == (p.CONTROL, {"t": "seed"})
    await b.disconnect()


async def test_compaction_keeps_the_document():
    from apps.collab.store import MemoryStore

    store = MemoryStore()
    doc = Doc()
    for word in ["a", "b", "c"]:
        await store.append("x", edit(doc, word))
    await store.compact("x")
    items = await store.load("x")
    assert len(items) == 1
    fresh = Doc()
    fresh.apply_update(items[0])
    assert str(fresh.get("body", type=Text)) == "abc"

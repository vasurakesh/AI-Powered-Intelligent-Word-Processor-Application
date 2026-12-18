import io
import zipfile

import pytest

from apps.documents.models import DocumentComment

pytestmark = pytest.mark.django_db


def _create(client, html="<p>Hello world</p>"):
    r = client.post("/api/documents/", {"name": "Review me", "html": html}, format="json")
    assert r.status_code == 201, r.content
    return r.json()


def _share(client, doc_id, username, permission):
    r = client.post(f"/api/documents/{doc_id}/shares/", {"username": username, "permission": permission}, format="json")
    assert r.status_code in (200, 201), r.content


def test_thread_reply_resolve_and_list(client):
    doc = _create(client)
    url = f"/api/documents/{doc['id']}/comments/"
    r = client.post(url, {"body": "  Is this right?  ", "quote": "Hello\n  world"}, format="json")
    assert r.status_code == 201, r.content
    thread = r.json()
    assert thread["body"] == "Is this right?"
    assert thread["quote"] == "Hello world"
    assert thread["author"]["username"] == "alice"
    assert thread["can_edit"] and thread["can_delete"] and thread["can_resolve"]

    r = client.post(f"{url}{thread['id']}/replies/", {"body": "Yes"}, format="json")
    assert r.status_code == 201
    reply = r.json()
    assert reply["parent"] == thread["id"]

    r = client.patch(f"{url}{thread['id']}/", {"resolved": True}, format="json")
    assert r.status_code == 200
    assert r.json()["resolved"] is True and r.json()["resolved_by"]["username"] == "alice"

    listing = client.get(url).json()
    assert len(listing) == 1
    assert [x["body"] for x in listing[0]["replies"]] == ["Yes"]

    # A reply to a resolved thread reopens it.
    client.post(f"{url}{thread['id']}/replies/", {"body": "Actually, no"}, format="json")
    assert client.get(url).json()[0]["resolved"] is False

    # Edit marks the comment as edited.
    r = client.patch(f"{url}{reply['id']}/", {"body": "Yes, it is"}, format="json")
    assert r.status_code == 200 and r.json()["edited"] is True

    # Replies cannot be resolved on their own.
    assert client.patch(f"{url}{reply['id']}/", {"resolved": True}, format="json").status_code == 400

    # Deleting the thread removes its replies.
    assert client.delete(f"{url}{thread['id']}/").status_code == 204
    assert DocumentComment.objects.count() == 0


def test_permissions(client, other_client):
    doc = _create(client)
    url = f"/api/documents/{doc['id']}/comments/"
    # No access at all: the document does not exist for bob.
    assert other_client.get(url).status_code == 404
    assert other_client.post(url, {"body": "hi"}, format="json").status_code == 404

    _share(client, doc["id"], "bob", "view")
    owner_thread = client.post(url, {"body": "Owner note"}, format="json").json()
    # Viewers can read, comment and reply.
    r = other_client.post(url, {"body": "Viewer note", "quote": "world"}, format="json")
    assert r.status_code == 201
    viewer_thread = r.json()
    assert other_client.post(f"{url}{owner_thread['id']}/replies/", {"body": "Agreed"}, format="json").status_code == 201
    listing = other_client.get(url).json()
    assert {t["body"] for t in listing} == {"Owner note", "Viewer note"}
    mine = next(t for t in listing if t["body"] == "Owner note")
    assert mine["can_edit"] is False and mine["can_delete"] is False and mine["can_resolve"] is False

    # A viewer cannot edit, resolve or delete someone else's thread...
    assert other_client.patch(f"{url}{owner_thread['id']}/", {"body": "x"}, format="json").status_code == 403
    assert other_client.patch(f"{url}{owner_thread['id']}/", {"resolved": True}, format="json").status_code == 403
    assert other_client.delete(f"{url}{owner_thread['id']}/").status_code == 403
    # ...but can resolve their own.
    assert other_client.patch(f"{url}{viewer_thread['id']}/", {"resolved": True}, format="json").status_code == 200
    # The owner can delete anyone's comment but not edit its text.
    assert client.patch(f"{url}{viewer_thread['id']}/", {"body": "changed"}, format="json").status_code == 403
    assert client.delete(f"{url}{viewer_thread['id']}/").status_code == 204


def test_editor_can_resolve(client, other_client):
    doc = _create(client)
    url = f"/api/documents/{doc['id']}/comments/"
    _share(client, doc["id"], "bob", "edit")
    thread = client.post(url, {"body": "Fix this"}, format="json").json()
    r = other_client.patch(f"{url}{thread['id']}/", {"resolved": True}, format="json")
    assert r.status_code == 200 and r.json()["resolved_by"]["username"] == "bob"


def test_comment_validation(client):
    doc = _create(client)
    url = f"/api/documents/{doc['id']}/comments/"
    assert client.post(url, {"body": "   "}, format="json").status_code == 400
    assert client.post(url, {"body": "x" * 5001}, format="json").status_code == 400
    long_quote = client.post(url, {"body": "ok", "quote": "q" * 1500}, format="json").json()
    assert len(long_quote["quote"]) == 500
    assert client.patch(f"{url}00000000-0000-0000-0000-000000000000/", {"body": "x"}, format="json").status_code == 404


def test_anchor_survives_sanitising_and_exports_to_word(client):
    doc = _create(client)
    url = f"/api/documents/{doc['id']}/comments/"
    thread = client.post(url, {"body": "Check the greeting", "quote": "Hello"}, format="json").json()
    client.post(f"{url}{thread['id']}/replies/", {"body": "Looks fine"}, format="json")
    resolved = client.post(url, {"body": "Old note"}, format="json").json()
    client.patch(f"{url}{resolved['id']}/", {"resolved": True}, format="json")
    html = (f'<p><span data-comment-id="{thread["id"]}" class="wp-comment">Hello</span> '
            f'<span data-comment-id="{resolved["id"]}">world</span> '
            f'<span data-comment-id="not-a-uuid">!</span></p>')
    r = client.put(f"/api/documents/{doc['id']}/content/", {"html": html, "manual": True}, format="json")
    assert r.status_code == 200, r.content
    saved = client.get(f"/api/documents/{doc['id']}/").json()["html"]
    assert f'data-comment-id="{thread["id"]}"' in saved
    assert "not-a-uuid" not in saved

    r = client.get(f"/api/documents/{doc['id']}/download/?format=docx")
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        comments_xml = z.read("word/comments.xml").decode()
        body_xml = z.read("word/document.xml").decode()
    assert "Check the greeting" in comments_xml and "Looks fine" in comments_xml
    assert "Old note" not in comments_xml  # resolved threads are not exported
    assert body_xml.count("commentRangeStart") == 1


def test_comments_deleted_with_document(client):
    doc = _create(client)
    client.post(f"/api/documents/{doc['id']}/comments/", {"body": "note"}, format="json")
    client.delete(f"/api/documents/{doc['id']}/")
    client.delete(f"/api/documents/{doc['id']}/", {"permanent": 1}, QUERY_STRING="permanent=1")
    assert DocumentComment.objects.count() == 0

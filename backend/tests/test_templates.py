import base64
import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from docx import Document
from docx.shared import Inches

pytestmark = pytest.mark.django_db

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==")


def _letterhead_docx() -> bytes:
    d = Document()
    d.add_picture(io.BytesIO(PNG), width=Inches(1))
    d.add_heading("ACME Ltd", 1)
    d.add_paragraph("Subject: ")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _upload(client, name="Letterhead", **extra):
    f = SimpleUploadedFile("letterhead.docx", _letterhead_docx(),
                           content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    return client.post("/api/templates/upload/", {"file": f, "name": name, **extra}, format="multipart")


def test_upload_docx_template_and_create_document(client):
    r = _upload(client)
    assert r.status_code == 201, r.content
    t = r.json()
    assert t["name"] == "Letterhead" and t["can_edit"] and not t["shared"]
    assert "ACME Ltd" in t["html"] and "data:image/png;base64," in t["html"]  # images travel with the template
    assert [x["name"] for x in client.get("/api/templates/").json()] == ["Letterhead"]

    r = client.post(f"/api/templates/{t['id']}/use/", {"name": "Letter to bank"}, format="json")
    assert r.status_code == 201, r.content
    doc = r.json()
    assert doc["name"] == "Letter to bank" and "ACME Ltd" in doc["html"] and "data:image/png" in doc["html"]
    assert doc["permission"] == "owner"


def test_templates_are_private_unless_an_admin_shares_them(client, other_client, admin_client):
    t = _upload(client).json()
    assert other_client.get("/api/templates/").json() == []
    assert other_client.post(f"/api/templates/{t['id']}/use/").status_code == 404
    # A normal user cannot share with everyone.
    assert client.patch(f"/api/templates/{t['id']}/", {"shared": True}, format="json").status_code == 403
    assert _upload(client, shared="true").status_code == 403
    # An administrator can.
    shared = _upload(admin_client, name="Office order", shared="true").json()
    assert shared["shared"]
    names = [x["name"] for x in other_client.get("/api/templates/").json()]
    assert names == ["Office order"]
    item = other_client.get("/api/templates/").json()[0]
    assert item["can_edit"] is False
    assert other_client.delete(f"/api/templates/{shared['id']}/").status_code == 403
    assert other_client.post(f"/api/templates/{shared['id']}/use/").status_code == 201


def test_save_document_as_template_inlines_its_images(client, other_client):
    doc = client.post("/api/documents/", {"name": "Letter"}, format="json").json()
    asset = client.post(f"/api/documents/{doc['id']}/assets/", {"file": SimpleUploadedFile("a.png", PNG)}, format="multipart").json()
    html = f'<p>Hello</p><p><img src="{asset["url"]}"></p>'
    r = client.post("/api/templates/", {"name": "My letter", "html": html, "layout": {"pageSize": "A4"}}, format="json")
    assert r.status_code == 201, r.content
    assert "data:image/png;base64," in r.json()["html"] and asset["url"] not in r.json()["html"]
    # Someone without access to the document cannot pull its images into a template.
    r = other_client.post("/api/templates/", {"name": "Copy", "html": html}, format="json")
    assert asset["url"] in r.json()["html"] and "data:image" not in r.json()["html"]


def test_template_upload_rejects_non_docx(client):
    r = client.post("/api/templates/upload/", {"file": SimpleUploadedFile("x.pdf", b"%PDF")}, format="multipart")
    assert r.status_code == 400


def test_owner_can_rename_and_delete(client):
    t = _upload(client).json()
    assert client.patch(f"/api/templates/{t['id']}/", {"name": "Renamed"}, format="json").json()["name"] == "Renamed"
    assert client.delete(f"/api/templates/{t['id']}/").status_code == 204
    assert client.get("/api/templates/").json() == []

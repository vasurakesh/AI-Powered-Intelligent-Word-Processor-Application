import io

import pytest
from docx import Document

from apps.documents.models import DocumentMaster, DocumentVersion

pytestmark = pytest.mark.django_db


def _create(client, name="Report", html="<p>Hello world</p>"):
    r = client.post("/api/documents/", {"name": name, "html": html}, format="json")
    assert r.status_code == 201, r.content
    return r.json()


def test_create_and_retrieve(client):
    doc = _create(client)
    assert doc["permission"] == "owner"
    assert doc["current_version"] == 1
    r = client.get(f"/api/documents/{doc['id']}/?open=1")
    assert r.status_code == 200
    assert r.json()["html"] == "<p>Hello world</p>"
    assert r.json()["layout"]["pageSize"] == "A4"
    recent = client.get("/api/documents/?scope=recent").json()
    assert recent["results"][0]["id"] == doc["id"]


def test_html_is_sanitized(client):
    doc = _create(client, html='<p onclick="x()">Hi<script>alert(1)</script><a href="javascript:alert(1)">l</a></p>')
    html = client.get(f"/api/documents/{doc['id']}/").json()["html"]
    assert "script" not in html and "onclick" not in html and "javascript" not in html


def test_save_autosave_and_conflict(client):
    doc = _create(client)
    url = f"/api/documents/{doc['id']}/content/"
    r = client.put(url, {"html": "<p>Version two</p>", "base_revision": doc["revision"], "manual": True}, format="json")
    assert r.status_code == 200
    body = r.json()
    assert body["version_created"] == 2
    # stale revision => conflict
    r = client.put(url, {"html": "<p>Stale</p>", "base_revision": doc["revision"], "manual": False}, format="json")
    assert r.status_code == 409
    assert r.json()["code"] == "revision_conflict"
    # autosave with correct revision does not create a version (snapshot interval not reached)
    r = client.put(url, {"html": "<p>Version three</p>", "base_revision": body["revision"], "manual": False}, format="json")
    assert r.status_code == 200
    assert r.json()["version_created"] is None


def test_versions_and_restore(client):
    doc = _create(client, html="<p>First</p>")
    client.put(f"/api/documents/{doc['id']}/content/", {"html": "<p>Second</p>", "manual": True}, format="json")
    versions = client.get(f"/api/documents/{doc['id']}/versions/").json()["results"]
    assert [v["version_number"] for v in versions] == [2, 1]
    first = versions[-1]
    r = client.post(f"/api/documents/{doc['id']}/versions/{first['id']}/restore/")
    assert r.status_code == 200
    assert r.json()["html"] == "<p>First</p>"
    assert DocumentVersion.objects.filter(document_id=doc["id"], kind="restore").exists()


def test_rename_duplicate_delete_restore(client):
    doc = _create(client)
    r = client.patch(f"/api/documents/{doc['id']}/", {"name": "Renamed"}, format="json")
    assert r.json()["name"] == "Renamed"
    assert client.patch(f"/api/documents/{doc['id']}/", {"name": "bad/name"}, format="json").status_code == 400
    r = client.post(f"/api/documents/{doc['id']}/duplicate/")
    assert r.status_code == 201 and r.json()["name"] == "Copy of Renamed"
    assert client.delete(f"/api/documents/{doc['id']}/").status_code == 204
    assert client.get("/api/documents/?scope=trash").json()["count"] == 1
    assert client.post(f"/api/documents/{doc['id']}/restore/").status_code == 200
    client.delete(f"/api/documents/{doc['id']}/")
    assert client.delete(f"/api/documents/{doc['id']}/?permanent=1").status_code == 204
    assert not DocumentMaster.objects.filter(pk=doc["id"]).exists()


def test_save_as(client):
    doc = _create(client)
    r = client.post(f"/api/documents/{doc['id']}/save-as/", {"name": "Copy B", "html": "<p>Changed</p>"}, format="json")
    assert r.status_code == 201
    assert r.json()["name"] == "Copy B" and r.json()["html"] == "<p>Changed</p>"


def test_access_control(client, other_client):
    doc = _create(client)
    assert other_client.get(f"/api/documents/{doc['id']}/").status_code == 404
    assert other_client.put(f"/api/documents/{doc['id']}/content/", {"html": "x"}, format="json").status_code == 404
    assert other_client.get(f"/api/documents/{doc['id']}/download/").status_code == 404
    # share read-only
    r = client.post(f"/api/documents/{doc['id']}/shares/", {"username": "bob", "permission": "view"}, format="json")
    assert r.status_code == 201
    assert other_client.get(f"/api/documents/{doc['id']}/").json()["permission"] == "view"
    assert other_client.put(f"/api/documents/{doc['id']}/content/", {"html": "x"}, format="json").status_code == 403
    assert other_client.delete(f"/api/documents/{doc['id']}/").status_code == 403
    # upgrade to edit
    client.post(f"/api/documents/{doc['id']}/shares/", {"username": "bob", "permission": "edit"}, format="json")
    assert other_client.put(f"/api/documents/{doc['id']}/content/", {"html": "<p>bob</p>"}, format="json").status_code == 200
    assert other_client.get("/api/documents/?scope=shared").json()["count"] == 1


def _sample_docx() -> bytes:
    d = Document()
    d.add_heading("Quarterly Report", 1)
    p = d.add_paragraph("This is ")
    run = p.add_run("bold")
    run.bold = True
    p.add_run(" and ")
    r2 = p.add_run("italic")
    r2.italic = True
    d.add_paragraph("First item", style="List Bullet")
    d.add_paragraph("Second item", style="List Bullet")
    d.add_paragraph("Step one", style="List Number")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "A1"
    t.cell(1, 1).text = "B2"
    d.add_page_break()
    d.add_paragraph("After break")
    d.sections[0].header.paragraphs[0].text = "Company Confidential"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_docx_upload_and_download(client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    upload = SimpleUploadedFile("report.docx", _sample_docx(),
                                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    r = client.post("/api/documents/upload/", {"file": upload}, format="multipart")
    assert r.status_code == 201, r.content
    doc = r.json()
    html = doc["html"]
    assert "<h1>Quarterly Report</h1>" in html
    assert "<strong>bold</strong>" in html and "<em>italic</em>" in html
    assert "<ul>" in html and "<ol>" in html and "<table>" in html
    assert 'data-type="page-break"' in html
    assert "Company Confidential" in doc["layout"]["header"]
    r = client.get(f"/api/documents/{doc['id']}/download/?format=docx")
    assert r.status_code == 200
    out = Document(io.BytesIO(r.content))
    texts = [p.text for p in out.paragraphs]
    assert "Quarterly Report" in texts and "After break" in texts
    assert out.paragraphs[0].style.name == "Heading 1"
    assert len(out.tables) == 1
    assert "Company Confidential" in out.sections[0].header.paragraphs[0].text


def test_upload_validation(client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    r = client.post("/api/documents/upload/", {"file": SimpleUploadedFile("x.txt", b"hello")}, format="multipart")
    assert r.status_code == 400
    r = client.post("/api/documents/upload/", {"file": SimpleUploadedFile("x.docx", b"not a zip")}, format="multipart")
    assert r.status_code == 400
    assert "not a valid" in r.json()["detail"]


def test_pdf_and_text_export(client):
    doc = _create(client, html="<h1>Title</h1><p>Body text</p>")
    r = client.get(f"/api/documents/{doc['id']}/download/?format=pdf")
    assert r.status_code == 200
    assert r.content.startswith(b"%PDF")
    r = client.get(f"/api/documents/{doc['id']}/download/?format=txt")
    assert b"Body text" in r.content


def test_image_asset_upload(client, other_client):
    from django.core.files.uploadedfile import SimpleUploadedFile
    import base64

    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    doc = _create(client)
    r = client.post(f"/api/documents/{doc['id']}/assets/", {"file": SimpleUploadedFile("a.png", png)}, format="multipart")
    assert r.status_code == 201
    url = r.json()["url"]
    assert client.get(url).status_code == 200
    assert other_client.get(url).status_code == 404
    bad = client.post(f"/api/documents/{doc['id']}/assets/", {"file": SimpleUploadedFile("a.png", b"<svg></svg>")},
                      format="multipart")
    assert bad.status_code == 400
    # the image is embedded in exports
    html = f'<p>Logo</p><p><img src="{url}" width="20"></p>'
    client.put(f"/api/documents/{doc['id']}/content/", {"html": html, "manual": True}, format="json")
    r = client.get(f"/api/documents/{doc['id']}/download/?format=docx")
    out = Document(io.BytesIO(r.content))
    assert len(out.inline_shapes) == 1

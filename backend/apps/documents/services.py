"""Document domain services: access control, sanitising, saving and versioning."""
from __future__ import annotations

import html as html_lib
import re
from datetime import timedelta

import nh3
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import F, Max, Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from apps.common.models import ApplicationSettings

from .models import DocumentContent, DocumentMaster, DocumentSharing, DocumentVersion, default_layout

# --------------------------------------------------------------------------
# Access control
# --------------------------------------------------------------------------

def accessible_documents(user):
    """Documents the user owns or that are explicitly shared with them."""
    return DocumentMaster.objects.filter(Q(created_by=user) | Q(shares__shared_with=user)).distinct()


def get_permission(user, document: DocumentMaster) -> str | None:
    """Return 'owner', 'edit', 'view' or None."""
    if document.created_by_id == user.id:
        return "owner"
    share = DocumentSharing.objects.filter(document=document, shared_with=user).first()
    if share:
        return share.permission
    return None


def get_document_for_user(user, document_id, require: str = "view", include_deleted: bool = False) -> tuple[DocumentMaster, str]:
    try:
        document = DocumentMaster.objects.select_related("created_by", "last_modified_by").get(pk=document_id)
    except (DocumentMaster.DoesNotExist, ValueError, DjangoValidationError):
        raise NotFound("Document not found.")
    permission = get_permission(user, document)
    if permission is None:
        from apps.audit.models import AuditLog
        from apps.audit.services import log_event

        log_event(AuditLog.Action.ACCESS_DENIED, user=user, object_type="DocumentMaster", object_id=str(document_id),
                  description="Attempted access to a document without permission")
        # Do not reveal that the document exists.
        raise NotFound("Document not found.")
    if document.is_deleted and not include_deleted:
        raise NotFound("Document is in the trash.")
    order = {"view": 0, "edit": 1, "owner": 2}
    if order[permission] < order[require]:
        raise PermissionDenied("You do not have permission to perform this action on the document.")
    return document, permission


# --------------------------------------------------------------------------
# HTML sanitising
# --------------------------------------------------------------------------

ALLOWED_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "b", "em", "i", "u", "s", "strike", "del", "ins", "sub", "sup",
    "span", "mark", "a", "br", "hr", "ul", "ol", "li", "table", "thead", "tbody", "tfoot", "tr", "th", "td",
    "colgroup", "col", "img", "blockquote", "pre", "code", "div", "label", "input", "figure", "figcaption",
}
COMMON_ATTRS = {"style", "class", "data-type", "data-id", "data-author", "data-date", "data-page-break",
                "data-unsupported", "data-indent", "data-spacing-before", "data-spacing-after", "data-line-height",
                "data-text-align", "data-checked", "dir", "title"}
ALLOWED_ATTRS = {tag: set(COMMON_ATTRS) for tag in ALLOWED_TAGS}
ALLOWED_ATTRS["a"] |= {"href", "target"}
ALLOWED_ATTRS["span"] |= {"data-comment-id"}
ALLOWED_ATTRS["img"] |= {"src", "alt", "width", "height", "data-asset-id"}
ALLOWED_ATTRS["td"] |= {"colspan", "rowspan", "colwidth", "data-colwidth"}
ALLOWED_ATTRS["th"] |= {"colspan", "rowspan", "colwidth", "data-colwidth"}
ALLOWED_ATTRS["col"] |= {"span", "width"}
ALLOWED_ATTRS["ol"] |= {"start", "type"}
ALLOWED_ATTRS["input"] = {"type", "checked", "disabled"}
ALLOWED_STYLE = {
    "color", "background-color", "background", "font-family", "font-size", "font-weight", "font-style",
    "text-decoration", "text-decoration-line", "text-align", "line-height", "margin-left", "margin-right",
    "margin-top", "margin-bottom", "padding-left", "text-indent", "width", "min-width", "height", "border",
    "border-collapse", "vertical-align", "list-style-type", "float", "max-width",
}
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_JS_URL = re.compile(r"^\s*(javascript|vbscript|data):", re.IGNORECASE)
_DATA_IMAGE = re.compile(r"^data:image/(png|jpe?g|gif|webp|bmp|svg\+xml);base64,", re.IGNORECASE)


def _attribute_filter(tag: str, attr: str, value: str) -> str | None:
    if attr in {"href", "src"}:
        if tag == "img" and attr == "src" and _DATA_IMAGE.match(value):
            return value if not value.lower().startswith("data:image/svg") else None
        if _JS_URL.match(value):
            return None
    if attr == "data-comment-id":
        return value if _UUID.fullmatch(value) else None
    if attr == "class":
        # Only keep editor-defined class names.
        allowed = [c for c in value.split() if re.fullmatch(r"(wp|tableWrapper|ProseMirror)-?[\w-]*|column-resize-handle|selectedCell", c)]
        return " ".join(allowed) or None
    return value


def sanitize_html(value: str) -> str:
    if not value:
        return ""
    return nh3.clean(
        value,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRS,
        filter_style_properties=ALLOWED_STYLE,
        url_schemes={"http", "https", "mailto", "tel", "data"},
        attribute_filter=_attribute_filter,
        link_rel="noopener noreferrer",
        strip_comments=True,
    )


_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_END_RE = re.compile(r"</(p|h[1-6]|li|tr|div|blockquote|pre)>|<br\s*/?>", re.IGNORECASE)
_WORD_RE = re.compile(r"[\w’'-]+", re.UNICODE)


def html_to_text(value: str) -> str:
    text = _BLOCK_END_RE.sub("\n", value or "")
    text = _TAG_RE.sub("", text)
    text = html_lib.unescape(text)
    text = re.sub(r"[ \t ]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def text_stats(text: str) -> tuple[int, int]:
    return len(_WORD_RE.findall(text)), len(text.replace("\n", ""))


def validate_layout(layout: dict | None) -> dict:
    base = default_layout()
    if not isinstance(layout, dict):
        return base
    result = dict(base)
    if layout.get("pageSize") in {"A3", "A4", "A5", "Letter", "Legal", "Executive", "B5"}:
        result["pageSize"] = layout["pageSize"]
    if layout.get("orientation") in {"portrait", "landscape"}:
        result["orientation"] = layout["orientation"]
    margins = layout.get("margins") or {}
    if isinstance(margins, dict):
        result["margins"] = {k: float(min(max(float(margins.get(k, base["margins"][k]) or 0), 0), 100))
                             for k in ("top", "right", "bottom", "left")}
    try:
        result["columns"] = int(min(max(int(layout.get("columns", 1)), 1), 3))
    except (TypeError, ValueError):
        result["columns"] = 1
    result["header"] = sanitize_html(str(layout.get("header") or ""))[:20000]
    result["footer"] = sanitize_html(str(layout.get("footer") or ""))[:20000]
    pn = layout.get("pageNumbers") or {}
    if isinstance(pn, dict):
        result["pageNumbers"] = {
            "enabled": bool(pn.get("enabled", False)),
            "position": pn.get("position") if pn.get("position") in {"header", "footer"} else "footer",
            "alignment": pn.get("alignment") if pn.get("alignment") in {"left", "center", "right"} else "center",
            "format": str(pn.get("format") or "Page {PAGE} of {PAGES}")[:60],
        }
    result["differentFirstPage"] = bool(layout.get("differentFirstPage", False))
    return result


# --------------------------------------------------------------------------
# Create / save / version
# --------------------------------------------------------------------------

def _next_version_number(document) -> int:
    current = document.versions.aggregate(m=Max("version_number"))["m"] or 0
    return current + 1


def create_version(document: DocumentMaster, user, kind: str, label: str = "") -> DocumentVersion:
    content = document.content
    number = _next_version_number(document)
    version = DocumentVersion.objects.create(
        document=document,
        version_number=number,
        kind=kind,
        label=label[:255],
        html=content.html,
        layout=content.layout,
        word_count=content.word_count,
        size=len(content.html.encode("utf-8")),
        created_by=user,
    )
    DocumentMaster.objects.filter(pk=document.pk).update(current_version=number)
    document.current_version = number
    return version


@transaction.atomic
def create_document(user, name: str, html: str = "", layout: dict | None = None, kind: str = DocumentVersion.Kind.CREATED,
                    source_filename: str = "", source_format: str = "", import_warnings: list | None = None) -> DocumentMaster:
    clean = sanitize_html(html)
    text = html_to_text(clean)
    words, chars = text_stats(text)
    document = DocumentMaster.objects.create(
        name=(name or "Untitled document").strip()[:255],
        created_by=user,
        last_modified_by=user,
        file_size=len(clean.encode("utf-8")),
        source_filename=source_filename[:255],
        source_format=source_format,
        revision=1,
    )
    DocumentContent.objects.create(document=document, html=clean, plain_text=text, layout=validate_layout(layout),
                                   word_count=words, character_count=chars, import_warnings=import_warnings or [])
    create_version(document, user, kind, "Initial version" if kind == DocumentVersion.Kind.CREATED else "Imported from file")
    return document


class RevisionConflict(Exception):
    def __init__(self, current_revision: int, modified_by: str):
        self.current_revision = current_revision
        self.modified_by = modified_by


@transaction.atomic
def save_content(document: DocumentMaster, user, html: str, layout: dict | None, base_revision: int | None,
                 manual: bool, label: str = "", force: bool = False) -> tuple[DocumentMaster, DocumentVersion | None]:
    locked = DocumentMaster.objects.select_for_update().get(pk=document.pk)
    if base_revision is not None and not force and base_revision != locked.revision:
        who = locked.last_modified_by.username if locked.last_modified_by else "another user"
        raise RevisionConflict(locked.revision, who)
    clean = sanitize_html(html)
    text = html_to_text(clean)
    words, chars = text_stats(text)
    content = locked.content
    changed = content.html != clean or (layout is not None and validate_layout(layout) != content.layout)
    content.html = clean
    content.plain_text = text
    if layout is not None:
        content.layout = validate_layout(layout)
    content.word_count = words
    content.character_count = chars
    content.save()
    if changed:
        DocumentMaster.objects.filter(pk=locked.pk).update(revision=F("revision") + 1, last_modified_by=user,
                                                         file_size=len(clean.encode("utf-8")), modified_at=timezone.now())
    locked.refresh_from_db()

    version = None
    app_settings = ApplicationSettings.load()
    if manual:
        last = locked.versions.order_by("-version_number").first()
        if changed or last is None or last.html != clean:
            version = create_version(locked, user, DocumentVersion.Kind.MANUAL, label or "Saved")
    elif changed:
        last = locked.versions.order_by("-version_number").first()
        threshold = timezone.now() - timedelta(minutes=app_settings.version_snapshot_minutes)
        if last is None or last.created_at < threshold:
            version = create_version(locked, user, DocumentVersion.Kind.AUTOSAVE, "Automatic snapshot")
    if changed:
        transaction.on_commit(lambda: _schedule_language_model_update(locked.created_by_id))
    return locked, version


def _schedule_language_model_update(user_id: int):
    try:
        from apps.ai.tasks import update_user_language_model

        update_user_language_model.delay(user_id)
    except Exception:  # pragma: no cover - broker unavailable must not break saving
        import logging

        logging.getLogger("apps.documents").warning("Could not schedule language model update", exc_info=True)


@transaction.atomic
def restore_version(document: DocumentMaster, version: DocumentVersion, user) -> DocumentMaster:
    content = document.content
    content.html = version.html
    content.layout = version.layout
    content.plain_text = html_to_text(version.html)
    content.word_count, content.character_count = text_stats(content.plain_text)
    content.save()
    DocumentMaster.objects.filter(pk=document.pk).update(revision=F("revision") + 1, last_modified_by=user,
                                                       file_size=len(version.html.encode("utf-8")), modified_at=timezone.now())
    document.refresh_from_db()
    create_version(document, user, DocumentVersion.Kind.RESTORE, f"Restored from version {version.version_number}")
    document.refresh_from_db()
    return document


@transaction.atomic
def duplicate_document(document: DocumentMaster, user, name: str | None = None) -> DocumentMaster:
    from .models import DocumentAsset

    content = document.content
    copy = create_document(user, name or f"Copy of {document.name}", content.html, content.layout)
    # Duplicate assets so the copy is independent of the original.
    html = copy.content.html
    for asset in document.assets.all():
        new_asset = DocumentAsset(document=copy, content_type=asset.content_type, size=asset.size,
                                  original_name=asset.original_name, uploaded_by=user)
        with asset.file.open("rb") as fh:
            from django.core.files.base import ContentFile

            new_asset.file.save(asset.file.name.rsplit("/", 1)[-1], ContentFile(fh.read()), save=False)
        new_asset.save()
        html = html.replace(asset.url, new_asset.url)
    if html != copy.content.html:
        copy.content.html = html
        copy.content.save(update_fields=["html"])
        copy.versions.update(html=html)
    return copy


def prune_versions(document: DocumentMaster, keep: int | None = None) -> int:
    keep = keep or ApplicationSettings.load().max_versions_per_document
    ids = list(document.versions.order_by("-version_number").values_list("id", flat=True)[keep:])
    if not ids:
        return 0
    deleted, _ = DocumentVersion.objects.filter(id__in=ids).delete()
    return deleted


def max_upload_bytes() -> int:
    return ApplicationSettings.load().max_upload_mb * 1024 * 1024

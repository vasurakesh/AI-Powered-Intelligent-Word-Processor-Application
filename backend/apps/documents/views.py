import logging
import mimetypes
import re

from django.db.models import Count, OuterRef, Prefetch, Q, Subquery
from django.http import FileResponse, HttpResponse
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.models import UserMaster
from apps.audit.models import AuditLog
from apps.audit.services import log_event
from apps.docio.docx_export import html_to_docx
from apps.docio.docx_import import DocxImportError, docx_to_html
from apps.docio.pdf_export import html_to_pdf

from . import services
from .models import DocumentAsset, DocumentMaster, DocumentRecent, DocumentSharing, DocumentVersion
from .serializers import (ContentSaveSerializer, DocumentCreateSerializer, DocumentDetailSerializer,
                          DocumentListSerializer, DocumentRenameSerializer, SaveAsSerializer, SharingSerializer,
                          VersionDetailSerializer, VersionSerializer)

logger = logging.getLogger("apps.documents")

ALLOWED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"}
MAX_IMAGE_BYTES = 15 * 1024 * 1024


def _safe_filename(name: str, ext: str) -> str:
    base = re.sub(r"[^\w\s.-]", "_", name).strip() or "document"
    return f"{base[:120]}.{ext}"


def _content_disposition(name: str, ext: str) -> str:
    from urllib.parse import quote

    filename = _safe_filename(name, ext)
    return f"attachment; filename=\"{filename.encode('ascii', 'ignore').decode() or 'document.' + ext}\"; filename*=UTF-8''{quote(filename)}"


def _sniff_image(data: bytes) -> str | None:
    from apps.docio.pdf_export import sniff_image_type

    kind = sniff_image_type(data)
    return kind if kind in ALLOWED_IMAGE_TYPES else None


class DocumentViewSet(viewsets.ViewSet):
    """Document management API. All endpoints enforce ownership / sharing rules."""

    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_throttles(self):
        if getattr(self, "action", None) in {"upload", "upload_asset"}:
            self.throttle_scope = "upload"
            return [ScopedRateThrottle()]
        return super().get_throttles()

    # ------------------------------------------------------------ helpers
    def _base_queryset(self):
        user = self.request.user
        return (DocumentMaster.objects
                .select_related("created_by", "last_modified_by", "content")
                .prefetch_related(Prefetch("shares", queryset=DocumentSharing.objects.only("id", "document_id", "shared_with_id", "permission"))))

    def _paginate(self, qs, serializer_class):
        from apps.common.pagination import StandardPagination

        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, self.request, view=self)
        data = serializer_class(page, many=True, context={"request": self.request}).data
        return paginator.get_paginated_response(data)

    # --------------------------------------------------------------- CRUD
    def list(self, request):
        user = request.user
        scope = request.query_params.get("scope", "all")
        qs = self._base_queryset()
        recent_sq = DocumentRecent.objects.filter(user=user, document=OuterRef("pk")).values("opened_at")[:1]
        qs = qs.annotate(last_opened_at=Subquery(recent_sq))
        if scope == "mine":
            qs = qs.filter(created_by=user, is_deleted=False)
        elif scope == "shared":
            qs = qs.filter(shares__shared_with=user, is_deleted=False)
        elif scope == "recent":
            qs = qs.filter(Q(created_by=user) | Q(shares__shared_with=user), is_deleted=False,
                           last_opened_at__isnull=False).order_by("-last_opened_at")
        elif scope == "trash":
            qs = qs.filter(created_by=user, is_deleted=True).order_by("-deleted_at")
        else:
            qs = qs.filter(Q(created_by=user) | Q(shares__shared_with=user), is_deleted=False)
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(content__plain_text__icontains=q))
        ordering = request.query_params.get("ordering")
        allowed = {"name", "-name", "modified_at", "-modified_at", "created_at", "-created_at", "file_size", "-file_size"}
        if ordering in allowed:
            qs = qs.order_by(ordering)
        elif scope not in {"recent", "trash"}:
            qs = qs.order_by("-modified_at")
        return self._paginate(qs.distinct(), DocumentListSerializer)

    def create(self, request):
        serializer = DocumentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        layout = data.get("layout")
        if layout is None:
            prefs = getattr(request.user, "preferences", None)
            from .models import default_layout

            layout = default_layout()
            if prefs:
                layout["defaultFont"] = {"family": prefs.default_font_family, "size": prefs.default_font_size}
        doc = services.create_document(request.user, data.get("name") or "Untitled document", data.get("html", ""), layout)
        log_event(AuditLog.Action.DOC_CREATED, request=request, obj=doc, description=f"Created '{doc.name}'")
        return Response(DocumentDetailSerializer(self._base_queryset().get(pk=doc.pk), context={"request": request}).data,
                        status=status.HTTP_201_CREATED)

    def retrieve(self, request, pk=None):
        doc, permission = services.get_document_for_user(request.user, pk, include_deleted=True)
        if request.query_params.get("open") == "1" and not doc.is_deleted:
            DocumentRecent.objects.update_or_create(user=request.user, document=doc, defaults={"opened_at": timezone.now()})
            log_event(AuditLog.Action.DOC_OPENED, request=request, obj=doc, description=f"Opened '{doc.name}'")
        doc = self._base_queryset().get(pk=doc.pk)
        return Response(DocumentDetailSerializer(doc, context={"request": request}).data)

    def partial_update(self, request, pk=None):
        doc, _ = services.get_document_for_user(request.user, pk, require="edit")
        serializer = DocumentRenameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        old = doc.name
        doc.name = serializer.validated_data["name"]
        doc.save(update_fields=["name", "modified_at"])
        log_event(AuditLog.Action.DOC_RENAMED, request=request, obj=doc, description=f"Renamed '{old}' to '{doc.name}'")
        return Response(DocumentListSerializer(self._base_queryset().get(pk=doc.pk), context={"request": request}).data)

    def destroy(self, request, pk=None):
        doc, _ = services.get_document_for_user(request.user, pk, require="owner", include_deleted=True)
        if request.query_params.get("permanent") == "1":
            if not doc.is_deleted:
                raise ValidationError({"detail": "Move the document to the trash before deleting it permanently."})
            name = doc.name
            for asset in doc.assets.all():
                asset.file.delete(save=False)
            doc_id = str(doc.pk)
            doc.delete()
            log_event(AuditLog.Action.DOC_DELETED, request=request, object_type="DocumentMaster", object_id=doc_id,
                      description=f"Permanently deleted '{name}'")
        else:
            doc.is_deleted = True
            doc.deleted_at = timezone.now()
            doc.save(update_fields=["is_deleted", "deleted_at"])
            log_event(AuditLog.Action.DOC_DELETED, request=request, obj=doc, description=f"Moved '{doc.name}' to trash")
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        doc, _ = services.get_document_for_user(request.user, pk, require="owner", include_deleted=True)
        doc.is_deleted = False
        doc.deleted_at = None
        doc.save(update_fields=["is_deleted", "deleted_at"])
        log_event(AuditLog.Action.DOC_RESTORED, request=request, obj=doc, description=f"Restored '{doc.name}' from trash")
        return Response(DocumentListSerializer(self._base_queryset().get(pk=doc.pk), context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def duplicate(self, request, pk=None):
        doc, _ = services.get_document_for_user(request.user, pk, require="view")
        copy = services.duplicate_document(doc, request.user, (request.data.get("name") or "").strip()[:255] or None)
        log_event(AuditLog.Action.DOC_DUPLICATED, request=request, obj=copy, description=f"Duplicated '{doc.name}'",
                  source=str(doc.pk))
        return Response(DocumentListSerializer(self._base_queryset().get(pk=copy.pk), context={"request": request}).data,
                        status=status.HTTP_201_CREATED)

    # ------------------------------------------------------------ content
    @action(detail=True, methods=["put"], url_path="content")
    def save_content(self, request, pk=None):
        doc, _ = services.get_document_for_user(request.user, pk, require="edit")
        serializer = ContentSaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            doc, version = services.save_content(doc, request.user, data["html"], data.get("layout"),
                                                 data.get("base_revision"), data["manual"], data.get("label", ""),
                                                 data["force"])
        except services.RevisionConflict as conflict:
            return Response({"detail": f"The document was changed by {conflict.modified_by} since you opened it.",
                             "code": "revision_conflict", "current_revision": conflict.current_revision},
                            status=status.HTTP_409_CONFLICT)
        if data["manual"]:
            log_event(AuditLog.Action.DOC_SAVED, request=request, obj=doc, description=f"Saved '{doc.name}'",
                      version=version.version_number if version else doc.current_version)
        return Response({"revision": doc.revision, "current_version": doc.current_version, "modified_at": doc.modified_at,
                         "file_size": doc.file_size, "version_created": version.version_number if version else None})

    @action(detail=True, methods=["post"], url_path="save-as")
    def save_as(self, request, pk=None):
        doc, _ = services.get_document_for_user(request.user, pk, require="view")
        serializer = SaveAsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        layout = data.get("layout") or doc.content.layout
        copy = services.create_document(request.user, data["name"], data["html"], layout, kind=DocumentVersion.Kind.SAVE_AS)
        # Copy referenced assets.
        html = copy.content.html
        from django.core.files.base import ContentFile

        for asset in doc.assets.all():
            if asset.url in html:
                new_asset = DocumentAsset(document=copy, content_type=asset.content_type, size=asset.size,
                                          original_name=asset.original_name, uploaded_by=request.user)
                with asset.file.open("rb") as fh:
                    new_asset.file.save(asset.file.name.rsplit("/", 1)[-1], ContentFile(fh.read()), save=False)
                new_asset.save()
                html = html.replace(asset.url, new_asset.url)
        if html != copy.content.html:
            copy.content.html = html
            copy.content.save(update_fields=["html"])
            copy.versions.update(html=html)
        log_event(AuditLog.Action.DOC_CREATED, request=request, obj=copy, description=f"Saved '{doc.name}' as '{copy.name}'")
        return Response(DocumentDetailSerializer(self._base_queryset().get(pk=copy.pk), context={"request": request}).data,
                        status=status.HTTP_201_CREATED)

    # ----------------------------------------------------------- versions
    @action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        doc, _ = services.get_document_for_user(request.user, pk)
        qs = doc.versions.select_related("created_by").defer("html")
        return self._paginate(qs, VersionSerializer)

    @action(detail=True, methods=["get"], url_path=r"versions/(?P<version_id>[0-9a-f-]+)")
    def version_detail(self, request, pk=None, version_id=None):
        doc, _ = services.get_document_for_user(request.user, pk)
        version = doc.versions.filter(pk=version_id).first()
        if version is None:
            return Response({"detail": "Version not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(VersionDetailSerializer(version).data)

    @action(detail=True, methods=["post"], url_path=r"versions/(?P<version_id>[0-9a-f-]+)/restore")
    def restore_version(self, request, pk=None, version_id=None):
        doc, _ = services.get_document_for_user(request.user, pk, require="edit")
        version = doc.versions.filter(pk=version_id).first()
        if version is None:
            return Response({"detail": "Version not found."}, status=status.HTTP_404_NOT_FOUND)
        doc = services.restore_version(doc, version, request.user)
        # Anyone co-editing reloads the restored content instead of overwriting it with theirs.
        from apps.collab.consumers import reset_room

        reset_room(doc.pk, by=request.user.username)
        log_event(AuditLog.Action.VERSION_RESTORED, request=request, obj=doc,
                  description=f"Restored version {version.version_number} of '{doc.name}'")
        return Response(DocumentDetailSerializer(self._base_queryset().get(pk=doc.pk), context={"request": request}).data)

    # ------------------------------------------------------------ sharing
    @action(detail=True, methods=["get", "post"])
    def shares(self, request, pk=None):
        if request.method == "GET":
            doc, _ = services.get_document_for_user(request.user, pk)
            return Response(SharingSerializer(doc.shares.select_related("shared_with", "shared_by"), many=True).data)
        doc, _ = services.get_document_for_user(request.user, pk, require="owner")
        serializer = SharingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = UserMaster.objects.filter(username__iexact=serializer.validated_data["username"], is_active=True).first()
        if target is None:
            raise ValidationError({"username": "No active user with that username."})
        if target.pk == request.user.pk:
            raise ValidationError({"username": "You already own this document."})
        share, created = DocumentSharing.objects.update_or_create(
            document=doc, shared_with=target,
            defaults={"permission": serializer.validated_data.get("permission", "view"), "shared_by": request.user})
        log_event(AuditLog.Action.DOC_SHARED, request=request, obj=doc,
                  description=f"Shared '{doc.name}' with {target.username} ({share.permission})")
        return Response(SharingSerializer(share).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @action(detail=True, methods=["delete"], url_path=r"shares/(?P<share_id>\d+)")
    def unshare(self, request, pk=None, share_id=None):
        doc, permission = services.get_document_for_user(request.user, pk)
        share = doc.shares.filter(pk=share_id).select_related("shared_with").first()
        if share is None:
            return Response({"detail": "Share not found."}, status=status.HTTP_404_NOT_FOUND)
        # Owners can remove anyone; recipients can remove themselves.
        if permission != "owner" and share.shared_with_id != request.user.id:
            return Response({"detail": "Only the owner can change sharing."}, status=status.HTTP_403_FORBIDDEN)
        share.delete()
        log_event(AuditLog.Action.DOC_UNSHARED, request=request, obj=doc,
                  description=f"Removed {share.shared_with.username} from '{doc.name}'")
        return Response(status=status.HTTP_204_NO_CONTENT)

    # ------------------------------------------------------ import/export
    @action(detail=False, methods=["post"])
    def upload(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": "Choose a .docx file to upload."})
        limit = services.max_upload_bytes()
        if upload.size > limit:
            raise ValidationError({"file": f"The file exceeds the maximum upload size of {limit // (1024 * 1024)} MB."})
        name = upload.name or "document.docx"
        if not name.lower().endswith(".docx"):
            raise ValidationError({"file": "Only Microsoft Word .docx files can be uploaded."})
        data = upload.read()
        try:
            result = docx_to_html(data)
        except DocxImportError as exc:
            raise ValidationError({"file": str(exc)})
        except Exception:
            logger.exception("DOCX import failed for %s", name)
            raise ValidationError({"file": "The document could not be read. It may be damaged."})
        doc_name = (request.data.get("name") or "").strip() or name[:-5] or "Imported document"
        doc = services.create_document(request.user, doc_name, "<p></p>", result.layout, kind=DocumentVersion.Kind.IMPORT,
                                       source_filename=name, source_format="docx", import_warnings=result.warnings)
        html = result.html
        from django.core.files.base import ContentFile

        for image in result.images:
            asset = DocumentAsset(document=doc, content_type=image.content_type, size=len(image.data),
                                  original_name=image.filename, uploaded_by=request.user)
            asset.file.save(image.filename, ContentFile(image.data), save=False)
            asset.save()
            html = html.replace(image.key, asset.url)
        clean = services.sanitize_html(html)
        content = doc.content
        content.html = clean
        content.plain_text = services.html_to_text(clean)
        content.word_count, content.character_count = services.text_stats(content.plain_text)
        content.save()
        doc.versions.update(html=clean, word_count=content.word_count, size=len(clean.encode()))
        DocumentMaster.objects.filter(pk=doc.pk).update(file_size=len(clean.encode()))
        DocumentRecent.objects.update_or_create(user=request.user, document=doc, defaults={"opened_at": timezone.now()})
        log_event(AuditLog.Action.DOC_UPLOADED, request=request, obj=doc, description=f"Uploaded '{name}'",
                  size=upload.size, warnings=len(result.warnings))
        payload = DocumentDetailSerializer(self._base_queryset().get(pk=doc.pk), context={"request": request}).data
        return Response(payload, status=status.HTTP_201_CREATED)

    def _resolver(self, doc):
        assets = {asset.url.rstrip("/"): asset for asset in doc.assets.all()}

        def resolve(src: str):
            asset = assets.get(src.split("?")[0].rstrip("/"))
            if asset is None:
                return None
            try:
                with asset.file.open("rb") as fh:
                    return fh.read()
            except FileNotFoundError:
                return None
        return resolve

    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        doc, _ = services.get_document_for_user(request.user, pk)
        fmt = request.query_params.get("format", "docx").lower()
        content = doc.content
        author = doc.created_by.full_display_name
        if fmt == "docx":
            data = html_to_docx(content.html, content.layout, title=doc.name, author=author, resolve_image=self._resolver(doc))
            response = HttpResponse(data, content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            action_type = AuditLog.Action.DOC_DOWNLOADED
        elif fmt == "pdf":
            try:
                data = html_to_pdf(content.html, content.layout, title=doc.name, resolve_image=self._resolver(doc))
            except Exception:
                logger.exception("PDF export failed for %s", doc.pk)
                return Response({"detail": "PDF export failed."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
            response = HttpResponse(data, content_type="application/pdf")
            action_type = AuditLog.Action.DOC_EXPORTED_PDF
        elif fmt == "html":
            from apps.docio.pdf_export import build_print_html

            data = build_print_html(content.html, content.layout, doc.name).encode("utf-8")
            response = HttpResponse(data, content_type="text/html; charset=utf-8")
            action_type = AuditLog.Action.DOC_DOWNLOADED
        elif fmt == "txt":
            data = content.plain_text.encode("utf-8")
            response = HttpResponse(data, content_type="text/plain; charset=utf-8")
            action_type = AuditLog.Action.DOC_DOWNLOADED
        else:
            raise ValidationError({"format": "Supported formats: docx, pdf, html, txt."})
        disposition = _content_disposition(doc.name, fmt)
        if request.query_params.get("inline") == "1" and fmt in {"pdf", "html"}:
            disposition = disposition.replace("attachment", "inline", 1)
        response["Content-Disposition"] = disposition
        response["Content-Length"] = str(len(data))
        log_event(action_type, request=request, obj=doc, description=f"Downloaded '{doc.name}' as {fmt.upper()}", format=fmt)
        return response

    # ------------------------------------------------------------- assets
    @action(detail=True, methods=["post"], url_path="assets")
    def upload_asset(self, request, pk=None):
        doc, _ = services.get_document_for_user(request.user, pk, require="edit")
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": "No image provided."})
        if upload.size > MAX_IMAGE_BYTES:
            raise ValidationError({"file": "Images must be smaller than 15 MB."})
        data = upload.read()
        content_type = _sniff_image(data)
        if content_type is None:
            raise ValidationError({"file": "Only PNG, JPEG, GIF, WebP and BMP images are supported."})
        ext = mimetypes.guess_extension(content_type) or ".img"
        from django.core.files.base import ContentFile

        asset = DocumentAsset(document=doc, content_type=content_type, size=len(data),
                              original_name=(upload.name or "image")[:255], uploaded_by=request.user)
        asset.file.save(f"upload{ext}", ContentFile(data), save=False)
        asset.save()
        return Response({"id": str(asset.id), "url": asset.url, "content_type": content_type, "size": asset.size},
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"], url_path=r"assets/(?P<asset_id>[0-9a-f-]+)")
    def asset(self, request, pk=None, asset_id=None):
        doc, _ = services.get_document_for_user(request.user, pk, include_deleted=True)
        asset = doc.assets.filter(pk=asset_id).first()
        if asset is None:
            return Response({"detail": "Asset not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            response = FileResponse(asset.file.open("rb"), content_type=asset.content_type)
        except FileNotFoundError:
            return Response({"detail": "Asset file missing."}, status=status.HTTP_404_NOT_FOUND)
        response["Cache-Control"] = "private, max-age=86400"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'"
        return response

    @action(detail=False, methods=["get"])
    def stats(self, request):
        user = request.user
        mine = DocumentMaster.objects.filter(created_by=user)
        return Response({
            "documents": mine.filter(is_deleted=False).count(),
            "trash": mine.filter(is_deleted=True).count(),
            "shared_with_me": DocumentSharing.objects.filter(shared_with=user, document__is_deleted=False).count(),
            "versions": DocumentVersion.objects.filter(document__created_by=user).count(),
        })

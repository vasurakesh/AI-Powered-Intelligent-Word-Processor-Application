import base64
import logging
import re

from django.db.models import Q
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.audit.models import AuditLog
from apps.audit.services import log_event
from apps.docio.docx_import import DocxImportError, docx_to_html
from apps.documents import services as doc_services
from apps.documents.models import DocumentAsset
from apps.documents.serializers import DocumentDetailSerializer
from apps.documents.models import DocumentMaster

from .models import DocumentTemplate
from .serializers import TemplateDetailSerializer, TemplateListSerializer, TemplateUpdateSerializer, TemplateWriteSerializer

logger = logging.getLogger("apps.doctemplates")

_ASSET_URL = re.compile(r"/api/documents/([0-9a-f-]{36})/assets/([0-9a-f-]{36})/?")


def _data_uri(content_type: str, data: bytes) -> str:
    return f"data:{content_type};base64,{base64.b64encode(data).decode()}"


def inline_document_assets(html: str, user) -> str:
    """Replace document asset URLs the user can read with data: URIs, so the template stands alone."""
    readable = doc_services.accessible_documents(user)

    def repl(match: re.Match) -> str:
        doc_id, asset_id = match.groups()
        asset = DocumentAsset.objects.filter(pk=asset_id, document_id=doc_id, document__in=readable).first()
        if not asset:
            return match.group(0)
        try:
            with asset.file.open("rb") as fh:
                return _data_uri(asset.content_type, fh.read())
        except OSError:
            return match.group(0)

    return _ASSET_URL.sub(repl, html or "")


class TemplateViewSet(viewsets.ViewSet):
    """Custom document templates: personal, or shared with everyone by an administrator."""

    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_throttles(self):
        if getattr(self, "action", None) == "upload":
            self.throttle_scope = "upload"
            return [ScopedRateThrottle()]
        return super().get_throttles()

    def _visible(self):
        user = self.request.user
        return DocumentTemplate.objects.select_related("created_by").filter(Q(created_by=user) | Q(shared=True))

    def _get(self, pk, edit=False) -> DocumentTemplate:
        template = self._visible().filter(pk=pk).first()
        if template is None:
            from django.http import Http404

            raise Http404
        user = self.request.user
        if edit and template.created_by_id != user.id and not user.is_administrator:
            raise PermissionDenied("Only the owner or an administrator can change this template.")
        return template

    def _check_share(self, shared: bool | None):
        if shared and not self.request.user.is_administrator:
            raise PermissionDenied("Only administrators can share templates with everyone.")

    def list(self, request):
        data = TemplateListSerializer(self._visible(), many=True, context={"request": request}).data
        return Response(data)

    def retrieve(self, request, pk=None):
        return Response(TemplateDetailSerializer(self._get(pk), context={"request": request}).data)

    def create(self, request):
        """Save HTML (e.g. the open document) as a template."""
        s = TemplateWriteSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        self._check_share(d.get("shared"))
        html = doc_services.sanitize_html(inline_document_assets(d.get("html", ""), request.user))
        template = DocumentTemplate.objects.create(
            name=d["name"].strip(), description=d.get("description", "").strip(), html=html,
            layout=doc_services.validate_layout(d.get("layout")), shared=bool(d.get("shared")), created_by=request.user)
        return Response(TemplateDetailSerializer(template, context={"request": request}).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"])
    def upload(self, request):
        """Create a template from a Word .docx file."""
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": "Choose a .docx file to upload."})
        limit = doc_services.max_upload_bytes()
        if upload.size > limit:
            raise ValidationError({"file": f"The file exceeds the maximum upload size of {limit // (1024 * 1024)} MB."})
        filename = upload.name or "template.docx"
        if not filename.lower().endswith(".docx"):
            raise ValidationError({"file": "Templates must be Microsoft Word .docx files."})
        shared = str(request.data.get("shared", "")).lower() in {"1", "true", "yes", "on"}
        self._check_share(shared)
        try:
            result = docx_to_html(upload.read())
        except DocxImportError as exc:
            raise ValidationError({"file": str(exc)})
        except Exception:
            logger.exception("Template import failed for %s", filename)
            raise ValidationError({"file": "The file could not be read. It may be damaged."})
        html = result.html
        for image in result.images:
            html = html.replace(image.key, _data_uri(image.content_type, image.data))
        name = (request.data.get("name") or "").strip() or filename[:-5] or "Template"
        template = DocumentTemplate.objects.create(
            name=name[:120], description=(request.data.get("description") or "").strip()[:255],
            html=doc_services.sanitize_html(html), layout=doc_services.validate_layout(result.layout),
            shared=shared, source_filename=filename[:255], created_by=request.user)
        return Response(TemplateDetailSerializer(template, context={"request": request}).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        template = self._get(pk, edit=True)
        s = TemplateUpdateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if "shared" in d:
            if d["shared"] != template.shared and not request.user.is_administrator:
                raise PermissionDenied("Only administrators can share templates with everyone.")
            template.shared = d["shared"]
        if "name" in d:
            template.name = d["name"].strip()
        if "description" in d:
            template.description = d["description"].strip()
        template.save()
        return Response(TemplateListSerializer(template, context={"request": request}).data)

    def destroy(self, request, pk=None):
        self._get(pk, edit=True).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def use(self, request, pk=None):
        """Create a new document from the template."""
        template = self._get(pk)
        name = (request.data.get("name") or "").strip() or template.name
        doc = doc_services.create_document(request.user, name, template.html, template.layout or None)
        log_event(AuditLog.Action.DOC_CREATED, request=request, obj=doc, description=f"Created '{doc.name}' from template '{template.name}'")
        doc = DocumentMaster.objects.select_related("created_by", "last_modified_by", "content").get(pk=doc.pk)
        return Response(DocumentDetailSerializer(doc, context={"request": request}).data, status=status.HTTP_201_CREATED)

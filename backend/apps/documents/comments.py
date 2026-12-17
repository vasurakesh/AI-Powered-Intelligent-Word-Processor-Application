"""Review comments: threads anchored to document text, with replies and resolve.

Rules
-----
* Anyone who can open a document (view, edit or owner) can read comments,
  start a thread and reply.
* Only the author can change the text of a comment.
* A comment can be deleted by its author or by the document owner. Deleting a
  thread deletes its replies.
* A thread can be resolved or reopened by its author or by anyone who can edit
  the document.
"""
from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from . import services
from .models import DocumentComment

MAX_BODY = 5000
MAX_QUOTE = 500
MAX_THREADS_PER_DOCUMENT = 2000
MAX_REPLIES_PER_THREAD = 500


class _UserRef(serializers.Field):
    def to_representation(self, user):
        if user is None:
            return None
        return {"id": user.id, "username": user.username, "name": user.full_display_name}


class CommentSerializer(serializers.ModelSerializer):
    author = _UserRef(read_only=True)
    resolved_by = _UserRef(read_only=True)
    can_edit = serializers.SerializerMethodField()
    can_delete = serializers.SerializerMethodField()

    class Meta:
        model = DocumentComment
        fields = ["id", "parent", "author", "author_name", "body", "quote", "edited", "resolved", "resolved_by",
                  "resolved_at", "created_at", "updated_at", "can_edit", "can_delete"]

    def _user(self):
        return self.context["request"].user

    def get_can_edit(self, obj):
        return obj.author_id == self._user().id

    def get_can_delete(self, obj):
        return obj.author_id == self._user().id or self.context.get("permission") == "owner"


class ThreadSerializer(CommentSerializer):
    replies = serializers.SerializerMethodField()
    can_resolve = serializers.SerializerMethodField()

    class Meta(CommentSerializer.Meta):
        fields = CommentSerializer.Meta.fields + ["replies", "can_resolve"]

    def get_replies(self, obj):
        return CommentSerializer(obj.replies.all(), many=True, context=self.context).data

    def get_can_resolve(self, obj):
        return obj.author_id == self._user().id or self.context.get("permission") in {"edit", "owner"}


class CommentCreateSerializer(serializers.Serializer):
    body = serializers.CharField(max_length=MAX_BODY, trim_whitespace=True)
    quote = serializers.CharField(max_length=2000, required=False, allow_blank=True, trim_whitespace=False)


class CommentUpdateSerializer(serializers.Serializer):
    body = serializers.CharField(max_length=MAX_BODY, required=False, trim_whitespace=True)
    resolved = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if "body" not in attrs and "resolved" not in attrs:
            raise serializers.ValidationError("Nothing to update.")
        return attrs


def _clean_quote(value: str) -> str:
    value = " ".join((value or "").split())
    return value if len(value) <= MAX_QUOTE else value[: MAX_QUOTE - 1] + "…"


class CommentActionsMixin:
    """Comment endpoints for DocumentViewSet, under /api/documents/<id>/comments/."""

    def _comment_context(self, permission):
        return {"request": self.request, "permission": permission}

    def _get_comment(self, doc, comment_id) -> DocumentComment:
        try:
            return DocumentComment.objects.select_related("author", "resolved_by").get(pk=comment_id, document=doc)
        except (DocumentComment.DoesNotExist, ValueError, DjangoValidationError):
            raise NotFound("Comment not found.")

    @action(detail=True, methods=["get", "post"])
    def comments(self, request, pk=None):
        doc, permission = services.get_document_for_user(request.user, pk)
        context = self._comment_context(permission)
        if request.method == "GET":
            threads = (DocumentComment.objects.filter(document=doc, parent__isnull=True)
                       .select_related("author", "resolved_by")
                       .prefetch_related(Prefetch("replies", queryset=DocumentComment.objects
                                                  .select_related("author", "resolved_by").order_by("created_at"))))
            return Response(ThreadSerializer(threads, many=True, context=context).data)
        serializer = CommentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if DocumentComment.objects.filter(document=doc, parent__isnull=True).count() >= MAX_THREADS_PER_DOCUMENT:
            raise serializers.ValidationError({"detail": "This document has too many comments."})
        thread = DocumentComment.objects.create(
            document=doc, author=request.user, author_name=request.user.full_display_name,
            body=serializer.validated_data["body"], quote=_clean_quote(serializer.validated_data.get("quote", "")),
        )
        return Response(ThreadSerializer(thread, context=context).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path=r"comments/(?P<comment_id>[0-9a-f-]+)/replies")
    def comment_reply(self, request, pk=None, comment_id=None):
        doc, permission = services.get_document_for_user(request.user, pk)
        thread = self._get_comment(doc, comment_id)
        if thread.parent_id is not None:
            thread = thread.parent
        serializer = CommentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if thread.replies.count() >= MAX_REPLIES_PER_THREAD:
            raise serializers.ValidationError({"detail": "This comment has too many replies."})
        reply = DocumentComment.objects.create(
            document=doc, parent=thread, author=request.user, author_name=request.user.full_display_name,
            body=serializer.validated_data["body"],
        )
        if thread.resolved:
            # Replying to a resolved thread reopens it, as in Word.
            thread.resolved, thread.resolved_by, thread.resolved_at = False, None, None
            thread.save(update_fields=["resolved", "resolved_by", "resolved_at", "updated_at"])
        return Response(CommentSerializer(reply, context=self._comment_context(permission)).data,
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["patch", "delete"], url_path=r"comments/(?P<comment_id>[0-9a-f-]+)")
    def comment_detail(self, request, pk=None, comment_id=None):
        doc, permission = services.get_document_for_user(request.user, pk)
        comment = self._get_comment(doc, comment_id)
        context = self._comment_context(permission)
        is_author = comment.author_id == request.user.id
        if request.method == "DELETE":
            if not (is_author or permission == "owner"):
                raise PermissionDenied("Only the author or the document owner can delete this comment.")
            comment.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)

        serializer = CommentUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        fields = ["updated_at"]
        if "body" in data and data["body"] != comment.body:
            if not is_author:
                raise PermissionDenied("Only the author can edit this comment.")
            comment.body = data["body"]
            comment.edited = True
            fields += ["body", "edited"]
        if "resolved" in data and data["resolved"] != comment.resolved:
            if comment.parent_id is not None:
                raise serializers.ValidationError({"detail": "Only a whole comment thread can be resolved."})
            if not (is_author or permission in {"edit", "owner"}):
                raise PermissionDenied("Only the author or an editor can resolve this comment.")
            comment.resolved = data["resolved"]
            comment.resolved_by = request.user if comment.resolved else None
            comment.resolved_at = timezone.now() if comment.resolved else None
            fields += ["resolved", "resolved_by", "resolved_at"]
        if len(fields) > 1:
            comment.save(update_fields=fields)
        if comment.parent_id is None:
            comment = (DocumentComment.objects.select_related("author", "resolved_by")
                       .prefetch_related("replies__author").get(pk=comment.pk))
            return Response(ThreadSerializer(comment, context=context).data)
        return Response(CommentSerializer(comment, context=context).data)


def open_comment_threads(document) -> dict[str, dict]:
    """Unresolved threads keyed by id, in the shape the DOCX exporter expects."""
    threads = (DocumentComment.objects.filter(document=document, parent__isnull=True, resolved=False)
               .prefetch_related(Prefetch("replies", queryset=DocumentComment.objects.order_by("created_at"))))
    return {
        str(t.id): {
            "author": t.author_name, "body": t.body, "created_at": t.created_at,
            "replies": [{"author": r.author_name, "body": r.body, "created_at": r.created_at} for r in t.replies.all()],
        }
        for t in threads
    }

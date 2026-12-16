from django.contrib import admin

from .models import DocumentAsset, DocumentContent, DocumentMaster, DocumentSharing, DocumentVersion


@admin.register(DocumentMaster)
class DocumentMasterAdmin(admin.ModelAdmin):
    list_display = ("name", "created_by", "modified_at", "current_version", "file_size", "is_deleted")
    list_filter = ("is_deleted",)
    search_fields = ("name", "created_by__username")


admin.site.register(DocumentVersion)
admin.site.register(DocumentSharing)
admin.site.register(DocumentAsset)
admin.site.register(DocumentContent)

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import UserMaster, UserSession, UserSettings


@admin.register(UserMaster)
class UserMasterAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Application", {"fields": ("role", "display_name", "job_title", "department",
                                                                    "must_change_password")}),)
    list_display = ("username", "email", "role", "is_active", "last_login")
    list_filter = ("role", "is_active")


admin.site.register(UserSettings)
admin.site.register(UserSession)

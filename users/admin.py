from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from users.models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Phân quyền ứng dụng", {"fields": ("role",)}),
        ("Firebase", {"fields": ("firebase_uid",)}),
    )
    readonly_fields = ("firebase_uid", "role")
    list_display = (
        "username",
        "email",
        "first_name",
        "last_name",
        "role",
        "firebase_uid",
        "is_staff",
    )
    list_filter = ("role", "is_staff", "is_active")

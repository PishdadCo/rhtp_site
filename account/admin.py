
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):

    ordering = ("-date_joined",)

    list_display = (
        "email",
        "first_name",
        "last_name",
        "mobile_number",
        "is_staff",
        "is_active",
    )

    list_filter = (
        "is_staff",
        "is_superuser",
        "is_active",
    )

    search_fields = (
        "email",
        "first_name",
        "last_name",
        "mobile_number",
    )

    fieldsets = (
        (None, {
            "fields": ("email", "password")
        }),
        ("اطلاعات شخصی", {
            "fields": (
                "first_name",
                "last_name",
                "mobile_number",
            )
        }),
        ("دسترسی‌ها", {
            "fields": (
                "is_active",
                "is_staff",
                "is_superuser",
                "groups",
                "user_permissions",
            )
        }),
        ("تاریخ‌ها", {
            "fields": ("last_login", "date_joined")
        }),
    )

    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": (
                "email",
                "first_name",
                "last_name",
                "mobile_number",
                "password1",
                "password2",
                "is_staff",
                "is_active",
            ),
        }),
    )

    filter_horizontal = ("groups", "user_permissions")
    readonly_fields = ("date_joined", "last_login")

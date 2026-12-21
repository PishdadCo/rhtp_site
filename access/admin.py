from django.contrib import admin

# Register your models here.


from .models import AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "action", "app_label", "model_name", "object_id")
    list_filter = ("action", "app_label", "model_name")
    search_fields = ("object_id", "object_repr", "actor__email", "request_path")
    readonly_fields = tuple(field.name for field in AuditEvent._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

from django.contrib import admin
from .models import TaxProfile, TaxProductCode, TaxInvoice, TaxSubmissionLog


@admin.register(TaxProfile)
class TaxProfileAdmin(admin.ModelAdmin):
    list_display = ("title", "organization", "brand", "economic_code", "fiscal_id", "is_active")
    list_filter = ("organization", "environment", "is_active")
    search_fields = ("title", "economic_code", "fiscal_id")
    fields = ("organization", "brand", "title", "seller_type", "seller_name", "brand_name", "national_id", "economic_code", "postal_code", "email", "fiscal_id", "branch_code", "environment", "private_key_file", "public_key_file", "legacy_data", "is_active")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TaxProductCode)
class TaxProductCodeAdmin(admin.ModelAdmin):
    list_display = ("product_code", "title", "vat_rate", "is_active")
    search_fields = ("product_code", "title")
    list_filter = ("is_active",)
    fields = ("product_code", "title", "vat_rate", "is_active")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TaxInvoice)
class TaxInvoiceAdmin(admin.ModelAdmin):
    list_display = ("invoice", "tax_profile", "status", "reference_number", "sent_at")
    list_filter = ("status", "tax_profile__organization")
    search_fields = ("invoice__invoice_number", "tax_id", "uid", "reference_number")
    readonly_fields = ("tax_id", "uid", "reference_number", "header_data", "protocol_version", "legacy_source_id", "legacy_status_raw", "legacy_header_raw", "legacy_buyer_raw", "last_response", "errors", "warnings", "sent_at", "checked_at")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TaxSubmissionLog)
class TaxSubmissionLogAdmin(admin.ModelAdmin):
    list_display = ("tax_invoice", "action", "succeeded", "performed_by", "created_at")
    readonly_fields = ("tax_invoice", "action", "request_data", "response_data", "succeeded", "error_message", "performed_by", "created_at")

    def has_delete_permission(self, request, obj=None):
        return False


from .models import TaxMeasurementUnit, TaxInvoiceItem, TaxInvoicePayment

@admin.register(TaxMeasurementUnit)
class TaxMeasurementUnitAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "is_active", "source")
    search_fields = ("code", "title")
    list_filter = ("is_active",)

@admin.register(TaxInvoiceItem)
class TaxInvoiceItemAdmin(admin.ModelAdmin):
    list_display = ("tax_invoice", "row_number", "product_identifier", "description", "quantity", "total_amount")
    search_fields = ("product_identifier", "description")
    readonly_fields = ("payload",)

@admin.register(TaxInvoicePayment)
class TaxInvoicePaymentAdmin(admin.ModelAdmin):
    list_display = ("tax_invoice", "row_number", "amount", "paid_at")
    readonly_fields = ("payload",)

from .models import TaxLegacyRecord

@admin.register(TaxLegacyRecord)
class TaxLegacyRecordAdmin(admin.ModelAdmin):
    list_display = ("source_table", "source_id", "tax_invoice", "imported_at")
    list_filter = ("source_table",)
    search_fields = ("source_table", "source_id")
    readonly_fields = ("source_table", "source_id", "payload", "tax_invoice", "imported_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

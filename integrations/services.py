
import json
import secrets

from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    Integration,
    IntegrationCredential,
    WebhookEvent,
    SyncLog,
)


_SENSITIVE_PAYLOAD_KEYS = {
    "apikey", "accesstoken", "refreshtoken", "secret", "secretkey",
    "password", "clientsecret", "privatekey", "authorization",
    "bearertoken", "credential", "credentials", "token",
}


def redact_sensitive_payload(value):
    """Return a JSON-safe copy with common credential fields redacted."""
    if isinstance(value, dict):
        cleaned = {}
        for key, child in value.items():
            normalized = "".join(ch for ch in str(key).lower() if ch.isalnum())
            sensitive = (
                normalized in _SENSITIVE_PAYLOAD_KEYS
                or any(marker in normalized for marker in ("secret", "password", "apikey", "privatekey", "credential"))
                or normalized.endswith("token")
                or normalized == "authheader"
            )
            cleaned[key] = "[REDACTED]" if sensitive else redact_sensitive_payload(child)
        return cleaned
    if isinstance(value, list):
        return [redact_sensitive_payload(item) for item in value]
    return value


@transaction.atomic
def generate_integration_credential(
    integration,
    name,
    created_by=None,
    expires_at=None,
):
    """
    ساخت کلید دسترسی جدید.
    مقدار خام فقط در خروجی همین تابع برگردانده می‌شود.
    """

    integration = Integration.objects.select_for_update().get(pk=integration.pk)
    if (
        integration.status != Integration.Status.ACTIVE
        or not integration.organization.is_active
        or (integration.brand_id and not integration.brand.is_active)
        or integration.auth_type not in [Integration.AuthType.API_KEY, Integration.AuthType.BEARER]
    ):
        raise ValidationError("برای این اتصال، اعتبارنامه ورودی قابل صدور نیست؛ اتصال باید فعال و روش احراز هویت آن API Key یا Bearer باشد.")

    if expires_at is not None and expires_at <= timezone.now():
        raise ValidationError("تاریخ انقضای اعتبارنامه باید در آینده باشد.")

    raw_key = secrets.token_urlsafe(36)
    key_prefix = raw_key[:12]

    credential = IntegrationCredential.objects.create(
        integration=integration,
        name=name,
        key_prefix=key_prefix,
        secret_hash=make_password(raw_key),
        created_by=created_by,
        expires_at=expires_at,
    )

    return credential, raw_key


@transaction.atomic
def verify_integration_credential(raw_key, integration=None):
    if not raw_key or integration is None:
        return None

    # Lock order is Integration -> IntegrationCredential, matching deactivation.
    integration = Integration.objects.select_for_update().get(pk=integration.pk)
    if (
        integration.status != Integration.Status.ACTIVE
        or not integration.organization.is_active
        or (integration.brand_id and not integration.brand.is_active)
    ):
        return None

    key_prefix = raw_key[:12]
    credentials = IntegrationCredential.objects.select_for_update().filter(
        integration_id=integration.pk,
        key_prefix=key_prefix,
        revoked_at__isnull=True,
    ).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
    )

    for credential in credentials:
        if check_password(raw_key, credential.secret_hash):
            IntegrationCredential.objects.filter(pk=credential.pk).update(
                last_used_at=timezone.now(),
            )
            return credential

    return None


@transaction.atomic
def revoke_integration_credential(credential):
    credential = IntegrationCredential.objects.select_for_update().get(
        pk=credential.pk
    )

    if credential.revoked_at is None:
        credential.revoked_at = timezone.now()
        credential.save(update_fields=["revoked_at", "updated_at"])

    return credential


@transaction.atomic
def receive_webhook_event(
    integration,
    external_event_id,
    event_type,
    payload,
):
    """
    ثبت رویداد دریافتی.
    شناسه خارجی در هر اتصال باید یکتا باشد.
    """

    integration = Integration.objects.select_for_update().get(pk=integration.pk)
    if (
        integration.status != Integration.Status.ACTIVE
        or not integration.organization.is_active
        or (integration.brand_id and not integration.brand.is_active)
    ):
        raise ValidationError("این اتصال فعال نیست یا سازمان/برند آن غیرفعال است.")

    if not external_event_id or not str(external_event_id).strip():
        raise ValidationError("شناسه رویداد خارجی الزامی است.")
    if len(str(external_event_id)) > 200:
        raise ValidationError("شناسه رویداد خارجی بیش از حد مجاز است.")
    if not event_type or not str(event_type).strip():
        raise ValidationError("نوع رویداد الزامی است.")
    if len(str(event_type)) > 150:
        raise ValidationError("نوع رویداد بیش از حد مجاز است.")

    if not isinstance(payload, dict):
        raise ValidationError("ساختار اطلاعات وب‌هوک باید JSON Object باشد.")
    try:
        payload_size = len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError):
        raise ValidationError("محتوای وب‌هوک JSON معتبر نیست.")
    if payload_size > 1024 * 1024:
        raise ValidationError("حجم اطلاعات وب‌هوک نباید بیشتر از یک مگابایت باشد.")

    external_event_id = str(external_event_id).strip()
    event_type = str(event_type).strip()
    if len(external_event_id) > 200 or len(event_type) > 150:
        raise ValidationError("شناسه یا نوع رویداد از طول مجاز بیشتر است.")

    payload = redact_sensitive_payload(payload)

    event, created = WebhookEvent.objects.get_or_create(
        integration=integration,
        external_event_id=external_event_id,
        defaults={
            "event_type": event_type,
            "payload": payload,
            "status": WebhookEvent.Status.RECEIVED,
        },
    )

    return event, created


@transaction.atomic
def start_sync_log(
    integration,
    direction,
    entity_type,
    external_id="",
    request_data=None,
):
    if (
        integration.status != Integration.Status.ACTIVE
        or not integration.organization.is_active
        or (integration.brand_id and not integration.brand.is_active)
    ):
        raise ValidationError("اتصال انتخاب‌شده فعال نیست.")
    if direction not in dict(SyncLog.Direction.choices):
        raise ValidationError("جهت همگام‌سازی معتبر نیست.")
    if not entity_type or not str(entity_type).strip() or len(str(entity_type)) > 100:
        raise ValidationError("نوع موجودیت همگام‌سازی معتبر نیست.")
    if not isinstance(request_data or {}, dict):
        raise ValidationError("اطلاعات درخواست همگام‌سازی باید JSON Object باشد.")
    try:
        request_size = len(json.dumps(request_data or {}, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError):
        raise ValidationError("اطلاعات درخواست همگام‌سازی JSON معتبر نیست.")
    if request_size > 1024 * 1024:
        raise ValidationError("حجم اطلاعات درخواست همگام‌سازی نباید بیشتر از یک مگابایت باشد.")

    return SyncLog.objects.create(
        integration=integration,
        direction=direction,
        entity_type=entity_type,
        external_id=external_id,
        status=SyncLog.Status.STARTED,
        request_data=redact_sensitive_payload(request_data or {}),
    )


@transaction.atomic
def finish_sync_log(
    sync_log,
    status,
    records_processed=0,
    records_failed=0,
    response_data=None,
    error_message="",
):
    sync_log = SyncLog.objects.select_for_update().select_related("integration").get(pk=sync_log.pk)
    if sync_log.status != SyncLog.Status.STARTED:
        raise ValidationError("این گزارش همگام‌سازی قبلاً نهایی شده است.")
    if status not in [SyncLog.Status.SUCCESS, SyncLog.Status.PARTIAL, SyncLog.Status.FAILED]:
        raise ValidationError("وضعیت نهایی گزارش همگام‌سازی معتبر نیست.")
    if not isinstance(records_processed, int) or records_processed < 0:
        raise ValidationError("تعداد رکوردهای پردازش‌شده معتبر نیست.")
    if not isinstance(records_failed, int) or records_failed < 0:
        raise ValidationError("تعداد رکوردهای ناموفق معتبر نیست.")
    if not isinstance(response_data or {}, dict):
        raise ValidationError("اطلاعات پاسخ همگام‌سازی باید JSON Object باشد.")
    try:
        response_size = len(json.dumps(response_data or {}, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError):
        raise ValidationError("اطلاعات پاسخ همگام‌سازی JSON معتبر نیست.")
    if response_size > 1024 * 1024:
        raise ValidationError("حجم اطلاعات پاسخ همگام‌سازی نباید بیشتر از یک مگابایت باشد.")

    sync_log.status = status
    sync_log.records_processed = records_processed
    sync_log.records_failed = records_failed
    sync_log.response_data = redact_sensitive_payload(response_data or {})
    sync_log.error_message = error_message
    sync_log.finished_at = timezone.now()
    sync_log.save(update_fields=[
        "status", "records_processed", "records_failed",
        "response_data", "error_message", "finished_at",
    ])

    if status in [SyncLog.Status.SUCCESS, SyncLog.Status.PARTIAL]:
        integration = sync_log.integration
        integration.last_connected_at = timezone.now()
        integration.save(update_fields=["last_connected_at", "updated_at"])

    return sync_log


@transaction.atomic
def update_webhook_event_status(
    event,
    status,
    error_message="",
):
    allowed_statuses = {
        WebhookEvent.Status.PROCESSING,
        WebhookEvent.Status.PROCESSED,
        WebhookEvent.Status.FAILED,
        WebhookEvent.Status.IGNORED,
        WebhookEvent.Status.RECEIVED,
    }

    if status not in allowed_statuses:
        raise ValidationError("وضعیت رویداد معتبر نیست.")

    event = WebhookEvent.objects.select_for_update().get(pk=event.pk)

    if status == WebhookEvent.Status.PROCESSING:
        if event.status not in (
            WebhookEvent.Status.RECEIVED,
            WebhookEvent.Status.FAILED,
        ):
            raise ValidationError(
                "این رویداد در وضعیت قابل شروع مجدد نیست."
            )

        event.attempts += 1
        event.processed_at = None

    elif status == WebhookEvent.Status.PROCESSED:
        if event.status != WebhookEvent.Status.PROCESSING:
            raise ValidationError(
                "فقط رویداد در حال پردازش قابل نهایی‌سازی است."
            )

        event.processed_at = timezone.now()

    elif status == WebhookEvent.Status.FAILED:
        if event.status != WebhookEvent.Status.PROCESSING:
            raise ValidationError(
                "فقط رویداد در حال پردازش قابل ثبت به‌عنوان ناموفق است."
            )

        event.processed_at = timezone.now()

    elif status == WebhookEvent.Status.IGNORED:
        if event.status not in (
            WebhookEvent.Status.RECEIVED,
            WebhookEvent.Status.FAILED,
        ):
            raise ValidationError(
                "این رویداد در وضعیت فعلی قابل نادیده‌گرفتن نیست."
            )

        event.processed_at = timezone.now()

    elif status == WebhookEvent.Status.RECEIVED:
        if event.status != WebhookEvent.Status.FAILED:
            raise ValidationError(
                "فقط رویداد ناموفق را می‌توان مجدداً در صف دریافت قرار داد."
            )

        event.processed_at = None

    event.status = status
    event.error_message = error_message

    event.save(update_fields=[
        "status",
        "attempts",
        "processed_at",
        "error_message",
        "updated_at",
    ])

    return event

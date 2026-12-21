from contextvars import ContextVar

from django.db.models.signals import pre_save, post_save, post_delete, m2m_changed
from django.dispatch import receiver

_current_actor = ContextVar("rhtp_audit_actor", default=None)
_current_path = ContextVar("rhtp_audit_path", default="")
_current_ip = ContextVar("rhtp_audit_ip", default=None)


def set_audit_context(actor=None, path="", ip=None):
    return (
        _current_actor.set(actor),
        _current_path.set(path or ""),
        _current_ip.set(ip),
    )


def reset_audit_context(tokens):
    _current_actor.reset(tokens[0])
    _current_path.reset(tokens[1])
    _current_ip.reset(tokens[2])


class AuditContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        actor = request.user if getattr(request, "user", None) and request.user.is_authenticated else None
        tokens = set_audit_context(actor, request.path, request.META.get("REMOTE_ADDR"))
        try:
            return self.get_response(request)
        finally:
            reset_audit_context(tokens)


TRACKED_MODELS = {
    ("access", "userrole"), ("access", "role"), ("account", "user"),
    ("parties", "party"), ("parties", "personprofile"), ("parties", "partyrole"),
    ("parties", "contactpoint"), ("parties", "address"), ("parties", "partyrelationship"),
    ("hr", "employee"), ("hr", "employment"), ("hr", "workshift"),
    ("hr", "shiftassignment"), ("hr", "attendancerecord"),
    ("hr", "leaverequest"), ("hr", "missionrequest"),
    ("crm", "lead"), ("crm", "opportunity"),
    ("contracts", "contract"), ("contracts", "contractparty"), ("contracts", "contractamendment"),
    ("documents", "document"), ("documents", "documentversion"),
    ("finance", "invoice"), ("finance", "invoiceline"), ("finance", "payment"), ("finance", "paymentallocation"),
    ("projects", "project"), ("projects", "task"), ("projects", "projectmilestone"), ("projects", "projectinvoicelink"),
    ("tax", "taxprofile"), ("tax", "taxinvoice"), ("tax", "taxsubmissionlog"),
    ("integrations", "integration"), ("integrations", "integrationcredential"), ("integrations", "webhookevent"),
}


SENSITIVE_FIELDS = {"password", "last_login", "secret", "token", "api_key", "private_key", "credential", "file"}


def _audit_fields(instance):
    values = {}
    for field in instance._meta.concrete_fields:
        name = field.name
        if name in {"id", "created_at", "updated_at"} or any(word in name.lower() for word in SENSITIVE_FIELDS):
            continue
        try:
            values[name] = getattr(instance, field.attname)
        except Exception:
            continue
    return values


def _write_event(instance, action, changed_fields):
    from .models import AuditEvent
    actor = _current_actor.get()
    if actor is not None and not getattr(actor, "is_authenticated", False):
        actor = None
    AuditEvent.objects.create(
        actor=actor,
        action=action,
        app_label=instance._meta.app_label,
        model_name=instance._meta.model_name,
        object_id=str(instance.pk),
        object_repr=str(instance)[:255],
        changed_fields=sorted(set(changed_fields)),
        request_path=_current_path.get()[:500],
        ip_address=_current_ip.get(),
    )


@receiver(pre_save, dispatch_uid="rhtp_audit_pre_save")
def capture_before_state(sender, instance, raw=False, **kwargs):
    if raw or (sender._meta.app_label, sender._meta.model_name) not in TRACKED_MODELS or not instance.pk:
        instance._audit_before_state = None
        return
    try:
        old = sender.objects.get(pk=instance.pk)
        instance._audit_before_state = _audit_fields(old)
    except sender.DoesNotExist:
        instance._audit_before_state = None


@receiver(post_save, dispatch_uid="rhtp_audit_post_save")
def record_saved_state(sender, instance, created, raw=False, **kwargs):
    if raw or (sender._meta.app_label, sender._meta.model_name) not in TRACKED_MODELS:
        return
    before = getattr(instance, "_audit_before_state", None)
    after = _audit_fields(instance)
    changed = list(after) if created or before is None else [key for key in after if before.get(key) != after.get(key)]
    if created or changed:
        _write_event(instance, "created" if created else "updated", changed)


@receiver(post_delete, dispatch_uid="rhtp_audit_post_delete")
def record_deleted_state(sender, instance, **kwargs):
    if (sender._meta.app_label, sender._meta.model_name) in TRACKED_MODELS:
        _write_event(instance, "deleted", [])


@receiver(m2m_changed, dispatch_uid="rhtp_audit_role_permissions")
def record_role_permission_changes(sender, instance, action, **kwargs):
    if sender._meta.app_label == "access" and sender._meta.model_name == "role_permissions" and action in {"post_add", "post_remove", "post_clear"}:
        _write_event(instance, "updated", ["permissions"])


from django.urls import path

from . import views

app_name = "integrations"

urlpatterns = [
    # Public authenticated webhook receiver (API key in HTTP header)
    path("api/webhooks/<int:integration_pk>/", views.inbound_webhook, name="inbound_webhook"),

    # Dashboard
    path("", views.dashboard, name="dashboard"),

    # Integrations
    path("connections/", views.integration_list, name="integration_list"),
    path("connections/create/", views.integration_create, name="integration_create"),
    path(
        "connections/<int:pk>/",
        views.integration_detail,
        name="integration_detail",
    ),
    path(
        "connections/<int:pk>/edit/",
        views.integration_update,
        name="integration_update",
    ),
    path(
        "connections/<int:pk>/delete/",
        views.integration_delete,
        name="integration_delete",
    ),

    # Credentials
    path(
        "connections/<int:integration_pk>/credentials/",
        views.credential_list,
        name="credential_list",
    ),
    path(
        "connections/<int:integration_pk>/credentials/create/",
        views.credential_create,
        name="credential_create",
    ),
    path(
        "credentials/<int:pk>/revoke/",
        views.credential_revoke,
        name="credential_revoke",
    ),

    # Webhook events
    path(
        "webhooks/",
        views.webhook_event_list,
        name="webhook_event_list",
    ),
    path(
        "webhooks/<int:pk>/",
        views.webhook_event_detail,
        name="webhook_event_detail",
    ),
    path(
        "webhooks/<int:pk>/retry/",
        views.webhook_event_retry,
        name="webhook_event_retry",
    ),
    path(
        "webhooks/<int:pk>/ignore/",
        views.webhook_event_ignore,
        name="webhook_event_ignore",
    ),

    # External references
    path(
        "references/",
        views.external_reference_list,
        name="external_reference_list",
    ),
    path(
        "references/create/",
        views.external_reference_create,
        name="external_reference_create",
    ),
    path(
        "references/<int:pk>/edit/",
        views.external_reference_update,
        name="external_reference_update",
    ),
    path(
        "references/<int:pk>/delete/",
        views.external_reference_delete,
        name="external_reference_delete",
    ),
    path(
        "references/<int:pk>/restore/",
        views.external_reference_restore,
        name="external_reference_restore",
    ),

    # Sync logs
    path(
        "logs/",
        views.sync_log_list,
        name="sync_log_list",
    ),
    path(
        "logs/<int:pk>/",
        views.sync_log_detail,
        name="sync_log_detail",
    ),
]

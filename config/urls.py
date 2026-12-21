from django.contrib import admin
from django.urls import include, path

from .views import dashboard


urlpatterns = [
    path("admin/", admin.site.urls),

    path("account/", include("account.urls")),
    path("organization/", include("organization.urls")),
    path("access/", include("access.urls")),
    path("hr/", include("hr.urls")),
    path("parties/", include("parties.urls")),
    path("crm/", include("crm.urls")),
    path("contracts/", include("contracts.urls")),
    path("documents/", include("documents.urls")),
    path("finance/", include("finance.urls")),
    path("tax/", include("tax.urls")),
    path("integrations/", include("integrations.urls")),
    path("projects/", include("projects.urls")),
    path("", dashboard, name="dashboard"),
]
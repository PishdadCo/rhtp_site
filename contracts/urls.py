from django.urls import path

from . import views

app_name = "contracts"

urlpatterns = [
    path("", views.ContractListView.as_view(), name="contract_list"),
    path("create/", views.ContractCreateView.as_view(), name="contract_create"),
    path("<int:pk>/", views.ContractDetailView.as_view(), name="contract_detail"),
    path("<int:pk>/status/", views.contract_change_status, name="contract_change_status"),
    path("<int:pk>/edit/", views.ContractUpdateView.as_view(), name="contract_update"),
    path("<int:pk>/delete/", views.ContractDeleteView.as_view(), name="contract_delete"),

    path(
        "<int:contract_pk>/parties/create/",
        views.ContractPartyCreateView.as_view(),
        name="party_create",
    ),
    path(
        "<int:contract_pk>/parties/<int:party_pk>/edit/",
        views.ContractPartyUpdateView.as_view(),
        name="party_update",
    ),
    path(
        "<int:contract_pk>/parties/<int:party_pk>/delete/",
        views.ContractPartyDeleteView.as_view(),
        name="party_delete",
    ),

    path(
        "<int:contract_pk>/amendments/create/",
        views.ContractAmendmentCreateView.as_view(),
        name="amendment_create",
    ),
    path(
        "<int:contract_pk>/amendments/<int:amendment_pk>/edit/",
        views.ContractAmendmentUpdateView.as_view(),
        name="amendment_update",
    ),
    path(
        "<int:contract_pk>/amendments/<int:amendment_pk>/delete/",
        views.ContractAmendmentDeleteView.as_view(),
        name="amendment_delete",
    ),
]

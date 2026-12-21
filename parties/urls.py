from django.urls import path

from . import views


app_name = "parties"


urlpatterns = [

    # Party
    path(
        "",
        views.PartyListView.as_view(),
        name="party_list",
    ),
    path(
        "create/",
        views.PartyCreateView.as_view(),
        name="party_create",
    ),
    path(
        "<int:pk>/",
        views.PartyDetailView.as_view(),
        name="party_detail",
    ),
    path(
        "<int:pk>/edit/",
        views.PartyUpdateView.as_view(),
        name="party_update",
    ),
    path(
        "<int:pk>/delete/",
        views.PartyDeleteView.as_view(),
        name="party_delete",
    ),
    path(
        "<int:party_pk>/person/create-account/",
        views.PersonAccountCreateView.as_view(),
        name="person_account_create",
    ),

    # Person Profile
    path(
        "<int:party_pk>/person/create/",
        views.PersonProfileCreateView.as_view(),
        name="person_profile_create",
    ),
    path(
        "<int:party_pk>/person/edit/",
        views.PersonProfileUpdateView.as_view(),
        name="person_profile_update",
    ),

    # Company Profile
    path(
        "<int:party_pk>/company/create/",
        views.CompanyProfileCreateView.as_view(),
        name="company_profile_create",
    ),
    path(
        "<int:party_pk>/company/edit/",
        views.CompanyProfileUpdateView.as_view(),
        name="company_profile_update",
    ),

    # Party Roles
    path(
        "<int:party_pk>/roles/create/",
        views.PartyRoleCreateView.as_view(),
        name="role_create",
    ),
    path(
        "<int:party_pk>/roles/<int:pk>/edit/",
        views.PartyRoleUpdateView.as_view(),
        name="role_update",
    ),
    path(
        "<int:party_pk>/roles/<int:pk>/delete/",
        views.PartyRoleDeleteView.as_view(),
        name="role_delete",
    ),

    # Contact Points
    path(
        "<int:party_pk>/contacts/create/",
        views.ContactPointCreateView.as_view(),
        name="contact_create",
    ),
    path(
        "<int:party_pk>/contacts/<int:pk>/edit/",
        views.ContactPointUpdateView.as_view(),
        name="contact_update",
    ),
    path(
        "<int:party_pk>/contacts/<int:pk>/delete/",
        views.ContactPointDeleteView.as_view(),
        name="contact_delete",
    ),

    # Addresses
    path(
        "<int:party_pk>/addresses/create/",
        views.AddressCreateView.as_view(),
        name="address_create",
    ),
    path(
        "<int:party_pk>/addresses/<int:pk>/edit/",
        views.AddressUpdateView.as_view(),
        name="address_update",
    ),
    path(
        "<int:party_pk>/addresses/<int:pk>/delete/",
        views.AddressDeleteView.as_view(),
        name="address_delete",
    ),

    # Relationships
    path(
        "<int:party_pk>/relationships/create/",
        views.PartyRelationshipCreateView.as_view(),
        name="relationship_create",
    ),
    path(
        "<int:party_pk>/relationships/<int:pk>/edit/",
        views.PartyRelationshipUpdateView.as_view(),
        name="relationship_update",
    ),
    path(
        "<int:party_pk>/relationships/<int:pk>/delete/",
        views.PartyRelationshipDeleteView.as_view(),
        name="relationship_delete",
    ),
]
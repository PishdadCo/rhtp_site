
from django.urls import path

from .views import (
    OrganizationListView,
    OrganizationCreateView,
    OrganizationUpdateView,
    OrganizationDeleteView,
    BrandListView,
    BrandCreateView,
    BrandUpdateView,
    BrandDeleteView,
    DepartmentListView,
    DepartmentCreateView,
    DepartmentUpdateView,
    DepartmentDeleteView,
    PositionListView,
    PositionCreateView,
    PositionUpdateView,
    PositionDeleteView,
)

app_name = "organization"

urlpatterns = [
    # Organizations
    path("", OrganizationListView.as_view(), name="list"),
    path("create/", OrganizationCreateView.as_view(), name="create"),
    path("<int:pk>/edit/", OrganizationUpdateView.as_view(), name="edit"),
    path("<int:pk>/delete/", OrganizationDeleteView.as_view(), name="delete"),

    # Brands
    path(
        "<int:organization_pk>/brands/",
        BrandListView.as_view(),
        name="brand-list",
    ),
    path(
        "<int:organization_pk>/brands/create/",
        BrandCreateView.as_view(),
        name="brand-create",
    ),
    path(
        "<int:organization_pk>/brands/<int:pk>/edit/",
        BrandUpdateView.as_view(),
        name="brand-edit",
    ),
    path(
        "<int:organization_pk>/brands/<int:pk>/delete/",
        BrandDeleteView.as_view(),
        name="brand-delete",
    ),

    # Departments
    path(
        "<int:organization_pk>/departments/",
        DepartmentListView.as_view(),
        name="department-list",
    ),
    path(
        "<int:organization_pk>/departments/create/",
        DepartmentCreateView.as_view(),
        name="department-create",
    ),
    path(
        "<int:organization_pk>/departments/<int:pk>/edit/",
        DepartmentUpdateView.as_view(),
        name="department-edit",
    ),
    path(
        "<int:organization_pk>/departments/<int:pk>/delete/",
        DepartmentDeleteView.as_view(),
        name="department-delete",
    ),

    # Positions
    path(
        "<int:organization_pk>/positions/",
        PositionListView.as_view(),
        name="position-list",
    ),
    path(
        "<int:organization_pk>/positions/create/",
        PositionCreateView.as_view(),
        name="position-create",
    ),
    path(
        "<int:organization_pk>/positions/<int:pk>/edit/",
        PositionUpdateView.as_view(),
        name="position-edit",
    ),
    path(
        "<int:organization_pk>/positions/<int:pk>/delete/",
        PositionDeleteView.as_view(),
        name="position-delete",
    ),
]

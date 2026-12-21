from django.urls import path

from .views import (
    RoleListView,
    RoleCreateView,
    RoleUpdateView,
    RoleDeleteView,
    UserRoleListView,
    UserRoleCreateView,
    UserRoleUpdateView,
    UserRoleDeleteView,
    AuditEventListView,
)


app_name = "access"

urlpatterns = [
    # Roles
    path("roles/", RoleListView.as_view(), name="role_list"),
    path("roles/create/", RoleCreateView.as_view(), name="role_create"),
    path("roles/<int:pk>/edit/", RoleUpdateView.as_view(), name="role_update"),
    path("roles/<int:pk>/delete/", RoleDeleteView.as_view(), name="role_delete"),

    path("audit/", AuditEventListView.as_view(), name="audit_list"),

    # User role assignments
    path("assignments/", UserRoleListView.as_view(), name="userrole_list"),
    path(
        "assignments/create/",
        UserRoleCreateView.as_view(),
        name="userrole_create",
    ),
    path(
        "assignments/<int:pk>/edit/",
        UserRoleUpdateView.as_view(),
        name="userrole_update",
    ),
    path(
        "assignments/<int:pk>/delete/",
        UserRoleDeleteView.as_view(),
        name="userrole_delete",
    ),
]
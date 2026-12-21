from django.contrib.auth.backends import ModelBackend
from django.db.models import Q
from django.utils import timezone

from .models import UserRole


class AccessRoleBackend(ModelBackend):
    """Django permission backend with global and organization-scoped roles."""

    supports_object_permissions = True
    supports_anonymous_user = False

    SCOPE_MODELS = {
        "organization": ("organization", "organization"),
        "brand": ("organization", "brand"),
        "department": ("organization", "department"),
    }
    MAX_RELATION_DEPTH = 6

    @staticmethod
    def _is_active_user(user):
        return bool(
            user
            and getattr(user, "is_authenticated", False)
            and getattr(user, "is_active", False)
        )

    def _active_assignments(self, user):
        if not self._is_active_user(user):
            return UserRole.objects.none()

        now = timezone.now()
        return (
            UserRole.objects.filter(
                user=user,
                is_active=True,
                role__is_active=True,
            )
            .filter(
                Q(valid_from__isnull=True) | Q(valid_from__lte=now),
                Q(valid_until__isnull=True) | Q(valid_until__gt=now),
            )
            .select_related(
                "role", "organization", "brand", "department",
                "brand__organization", "department__organization",
                "department__brand",
            )
            .prefetch_related("role__permissions__content_type")
        )

    def _is_scope_model(self, obj, scope):
        if obj is None:
            return False
        expected_app, expected_model = self.SCOPE_MODELS.get(scope, (None, None))
        return (
            obj._meta.app_label == expected_app
            and obj._meta.model_name.lower() == expected_model
        )

    def _related_context_objects(self, obj, depth=0, visited=None):
        if obj is None or depth > self.MAX_RELATION_DEPTH:
            return []
        if visited is None:
            visited = set()

        object_key = (obj.__class__, obj.pk)
        if object_key in visited:
            return []
        visited.add(object_key)

        result = [obj]
        for field in obj._meta.get_fields():
            if not getattr(field, "concrete", False):
                continue
            if not getattr(field, "is_relation", False):
                continue
            if not (
                getattr(field, "many_to_one", False)
                or getattr(field, "one_to_one", False)
            ):
                continue
            if not getattr(field, "attname", None):
                continue
            try:
                related_obj = getattr(obj, field.name, None)
            except Exception:
                related_obj = None
            if related_obj is not None:
                result.extend(
                    self._related_context_objects(
                        related_obj, depth=depth + 1, visited=visited
                    )
                )
        return result

    @staticmethod
    def _assignment_scope_is_active(assignment, scope):
        if scope == "global":
            return True
        if scope == "organization":
            return bool(
                assignment.organization_id
                and assignment.organization.is_active
            )
        if scope == "brand":
            return bool(
                assignment.brand_id
                and assignment.brand.is_active
                and assignment.brand.organization.is_active
                and assignment.organization_id == assignment.brand.organization_id
            )
        if scope == "department":
            department = assignment.department
            if not department or not department.is_active:
                return False
            if not department.organization.is_active:
                return False
            if department.brand_id and (
                not department.brand.is_active
                or department.brand.organization_id != department.organization_id
            ):
                return False
            return bool(
                assignment.organization_id == department.organization_id
                and assignment.brand_id == department.brand_id
            )
        return False

    def _assignment_matches_object(self, assignment, obj):
        scope = assignment.role.scope
        if scope == "global":
            return True
        if obj is None or not self._assignment_scope_is_active(assignment, scope):
            return False

        context_objects = self._related_context_objects(obj)
        if scope == "organization":
            target_id = assignment.organization_id
        elif scope == "brand":
            target_id = assignment.brand_id
        elif scope == "department":
            target_id = assignment.department_id
        else:
            return False

        return any(
            self._is_scope_model(item, scope) and item.pk == target_id
            for item in context_objects
        )

    def _get_role_permissions(self, user_obj, obj=None):
        if not self._is_active_user(user_obj):
            return set()

        permissions = set()
        for assignment in self._active_assignments(user_obj):
            if not self._assignment_matches_object(assignment, obj):
                continue
            permissions.update(
                f"{permission.content_type.app_label}.{permission.codename}"
                for permission in assignment.role.permissions.all()
            )
        return permissions

    def get_user_permissions(self, user_obj, obj=None):
        if not self._is_active_user(user_obj):
            return set()
        direct_permissions = super().get_user_permissions(user_obj, obj=None)
        return set(direct_permissions) | self._get_role_permissions(user_obj, obj=obj)

    def get_group_permissions(self, user_obj, obj=None):
        if not self._is_active_user(user_obj):
            return set()
        return set(super().get_group_permissions(user_obj, obj=None))

    def get_all_permissions(self, user_obj, obj=None):
        if not self._is_active_user(user_obj):
            return set()
        if getattr(user_obj, "is_superuser", False):
            return set(super().get_all_permissions(user_obj, obj=None))
        return (
            self.get_user_permissions(user_obj, obj=obj)
            | self.get_group_permissions(user_obj, obj=obj)
        )

    def has_perm(self, user_obj, perm, obj=None):
        if not self._is_active_user(user_obj):
            return False
        if getattr(user_obj, "is_superuser", False):
            return True
        return perm in self.get_all_permissions(user_obj, obj=obj)

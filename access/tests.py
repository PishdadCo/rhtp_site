from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from organization.models import Organization, Brand, Department
from .backends import AccessRoleBackend
from .forms import UserRoleForm
from .models import Role, UserRole


User = get_user_model()


class AccessModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            email="access-user@example.com",
            password="StrongPassword123!",
        )
        cls.organization = Organization.objects.create(name="پیشداد")
        cls.other_organization = Organization.objects.create(name="سازمان دوم")
        cls.brand = Brand.objects.create(
            organization=cls.organization,
            name="سدرو",
            code="cedro-test",
        )
        cls.department = Department.objects.create(
            organization=cls.organization,
            brand=cls.brand,
            name="آموزش",
            code="training-test",
        )
        cls.role = Role.objects.create(
            name="مدیر سازمان",
            code="organization-manager-test",
            scope=Role.Scope.ORGANIZATION,
        )
        content_type = ContentType.objects.get_for_model(Organization)
        cls.permission = Permission.objects.get(
            content_type=content_type,
            codename="view_organization",
        )
        cls.role.permissions.add(cls.permission)

    def test_organization_role_requires_organization(self):
        assignment = UserRole(user=self.user, role=self.role)
        with self.assertRaises(ValidationError):
            assignment.full_clean()

    def test_organization_role_rejects_brand(self):
        assignment = UserRole(
            user=self.user,
            role=self.role,
            organization=self.organization,
            brand=self.brand,
        )
        with self.assertRaises(ValidationError):
            assignment.full_clean()

    def test_valid_organization_assignment(self):
        assignment = UserRole.objects.create(
            user=self.user,
            role=self.role,
            organization=self.organization,
        )
        self.assertEqual(assignment.organization_id, self.organization.pk)

    def test_invalid_date_range_is_rejected(self):
        now = timezone.now()
        assignment = UserRole(
            user=self.user,
            role=self.role,
            organization=self.organization,
            valid_from=now,
            valid_until=now - timedelta(minutes=1),
        )
        with self.assertRaises(ValidationError):
            assignment.full_clean()

    def test_department_scope_requires_matching_organization_and_brand(self):
        role = Role.objects.create(
            name="مدیر واحد",
            code="department-manager-test",
            scope=Role.Scope.DEPARTMENT,
        )
        assignment = UserRole(
            user=self.user,
            role=role,
            organization=self.other_organization,
            brand=self.brand,
            department=self.department,
        )
        with self.assertRaises(ValidationError):
            assignment.full_clean()


class AccessBackendTests(AccessModelTests):
    def test_organization_role_grants_permission_only_inside_organization(self):
        UserRole.objects.create(
            user=self.user,
            role=self.role,
            organization=self.organization,
        )
        backend = AccessRoleBackend()
        self.assertTrue(
            backend.has_perm(
                self.user,
                "organization.view_organization",
                self.organization,
            )
        )
        self.assertFalse(
            backend.has_perm(
                self.user,
                "organization.view_organization",
                self.other_organization,
            )
        )
        self.assertFalse(
            backend.has_perm(self.user, "organization.view_organization")
        )

    def test_expired_assignment_does_not_grant_permission(self):
        UserRole.objects.create(
            user=self.user,
            role=self.role,
            organization=self.organization,
            valid_until=timezone.now() - timedelta(seconds=1),
        )
        backend = AccessRoleBackend()
        self.assertFalse(
            backend.has_perm(
                self.user,
                "organization.view_organization",
                self.organization,
            )
        )

    def test_inactive_user_has_no_role_permissions(self):
        UserRole.objects.create(
            user=self.user,
            role=self.role,
            organization=self.organization,
        )
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        self.assertFalse(
            AccessRoleBackend().has_perm(
                self.user,
                "organization.view_organization",
                self.organization,
            )
        )


class UserRoleFormTests(AccessModelTests):
    def test_global_role_clears_scope_fields(self):
        global_role = Role.objects.create(
            name="مدیر کل",
            code="global-manager-test",
            scope=Role.Scope.GLOBAL,
        )
        form = UserRoleForm(data={
            "user": self.user.pk,
            "role": global_role.pk,
            "organization": self.organization.pk,
            "brand": self.brand.pk,
            "department": self.department.pk,
            "is_active": "on",
            "valid_from": "",
            "valid_until": "",
        })
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data["organization"])
        self.assertIsNone(form.cleaned_data["brand"])
        self.assertIsNone(form.cleaned_data["department"])

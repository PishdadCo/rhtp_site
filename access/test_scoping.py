from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase

from organization.models import Organization, Brand, Department
from .models import Role, UserRole
from .scoping import scope_queryset


class ScopedQuerysetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(
            email="scope-test@example.com", password="StrongPassword123!"
        )
        cls.org_one = Organization.objects.create(name="سازمان یک")
        cls.org_two = Organization.objects.create(name="سازمان دو")
        cls.brand_one = Brand.objects.create(
            organization=cls.org_one, name="برند یک", code="scope-brand-one"
        )
        cls.brand_two = Brand.objects.create(
            organization=cls.org_one, name="برند دو", code="scope-brand-two"
        )
        cls.brand_other = Brand.objects.create(
            organization=cls.org_two, name="برند دیگر", code="scope-brand-other"
        )
        cls.department = Department.objects.create(
            organization=cls.org_one,
            brand=cls.brand_one,
            name="واحد یک",
            code="scope-department-one",
        )
        cls.permission = Permission.objects.get(
            content_type=ContentType.objects.get_for_model(Brand),
            codename="view_brand",
        )

    def _role_with_permission(self, scope, code):
        role = Role.objects.create(name=code, code=code, scope=scope)
        role.permissions.add(self.permission)
        return role

    def test_brand_role_sees_only_its_brand(self):
        role = self._role_with_permission(Role.Scope.BRAND, "scope-brand-role")
        UserRole.objects.create(
            user=self.user,
            role=role,
            organization=self.org_one,
            brand=self.brand_one,
        )
        visible = scope_queryset(Brand.objects.all(), self.user, "organization.view_brand")
        self.assertEqual(list(visible.values_list("pk", flat=True)), [self.brand_one.pk])

    def test_organization_role_sees_only_its_organization_brands(self):
        role = self._role_with_permission(Role.Scope.ORGANIZATION, "scope-org-role")
        UserRole.objects.create(user=self.user, role=role, organization=self.org_one)
        visible = scope_queryset(Brand.objects.all(), self.user, "organization.view_brand")
        self.assertSetEqual(
            set(visible.values_list("pk", flat=True)),
            {self.brand_one.pk, self.brand_two.pk},
        )

    def test_department_role_does_not_expand_to_other_brands(self):
        role = self._role_with_permission(Role.Scope.DEPARTMENT, "scope-dept-role")
        UserRole.objects.create(
            user=self.user,
            role=role,
            organization=self.org_one,
            brand=self.brand_one,
            department=self.department,
        )
        visible = scope_queryset(Brand.objects.all(), self.user, "organization.view_brand")
        self.assertEqual(list(visible.values_list("pk", flat=True)), [self.brand_one.pk])

    def test_user_without_assignment_sees_nothing(self):
        visible = scope_queryset(Brand.objects.all(), self.user, "organization.view_brand")
        self.assertFalse(visible.exists())

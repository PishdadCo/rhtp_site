
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


User = get_user_model()


class AccountTests(TestCase):

    def setUp(self):
        self.password = "StrongTestPassword123!"

        self.user = User.objects.create_user(
            email="test@example.com",
            password=self.password,
            first_name="Test",
            last_name="User",
            mobile_number="09120000000",
        )

    def test_login_page_status(self):
        response = self.client.get(
            reverse("account:login")
        )
        self.assertEqual(response.status_code, 200)

    def test_login_with_email(self):
        response = self.client.post(
            reverse("account:login"),
            {
                "username": "test@example.com",
                "password": self.password,
            },
        )

        self.assertRedirects(
            response,
            reverse("dashboard"),
        )

    def test_profile_requires_login(self):
        response = self.client.get(
            reverse("account:profile")
        )

        self.assertEqual(response.status_code, 302)

    def test_profile_update(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("account:profile"),
            {
                "first_name": "Ali",
                "last_name": "Ahmadi",
                "email": "ali@example.com",
                "mobile_number": "09121111111",
            },
        )

        self.assertRedirects(
            response,
            reverse("account:profile"),
        )

        self.user.refresh_from_db()

        self.assertEqual(self.user.first_name, "Ali")
        self.assertEqual(self.user.email, "ali@example.com")

    def test_password_change(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("account:password_change"),
            {
                "old_password": self.password,
                "new_password1": "NewStrongPassword456!",
                "new_password2": "NewStrongPassword456!",
            },
        )

        self.assertRedirects(
            response,
            reverse("account:profile"),
        )

        self.user.refresh_from_db()

        self.assertTrue(
            self.user.check_password("NewStrongPassword456!")
        )

        self.assertTrue(
            self.client.session.get("_auth_user_id")
        )

    def test_password_change_requires_login(self):
        response = self.client.get(
            reverse("account:password_change")
        )

        self.assertEqual(response.status_code, 302)

    def test_logout(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("account:logout")
        )

        self.assertRedirects(
            response,
            reverse("account:login"),
        )

        self.assertNotIn(
            "_auth_user_id",
            self.client.session,
        )

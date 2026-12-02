from decimal import Decimal
from unittest.mock import patch
from uuid import UUID

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from accounts.models import Account


class SignupTests(APITestCase):
    password = "Valid-Example-Password-9482"

    def test_signup_hashes_password_and_can_log_in(self):
        response = self.client.post(
            "/api/auth/signup/",
            {
                "username": "new-user",
                "password": self.password,
                "is_staff": True,
                "is_superuser": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["username"], "new-user")
        self.assertNotIn("password", response.data)
        self.assertEqual(response.data["account"]["balance"], "0.00")
        self.assertEqual(response.data["account"]["currency"], "USD")
        UUID(response.data["account"]["id"])
        user = get_user_model().objects.get(username="new-user")
        account = Account.objects.get(owner=user)
        self.assertEqual(account.balance, Decimal("0.00"))
        self.assertEqual(response.data["account"]["id"], str(account.ref_id))
        self.assertTrue(user.check_password(self.password))
        self.assertNotEqual(user.password, self.password)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        access = response.data["access"]
        refresh = response.data["refresh"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        balance = self.client.get(f"/api/accounts/{account.ref_id}/balance/")
        self.assertEqual(balance.status_code, 200)
        self.assertEqual(balance.data["balance"], "0.00")
        refreshed = self.client.post(
            "/api/auth/token/refresh/", {"refresh": refresh}, format="json"
        )
        self.assertEqual(refreshed.status_code, 200)
        self.assertIn("access", refreshed.data)
        self.client.credentials()
        response = self.client.post(
            "/api/auth/token/",
            {
                "username": "new-user",
                "password": self.password,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)

    def test_duplicate_username_is_rejected(self):
        get_user_model().objects.create_user(username="existing-user")
        response = self.client.post(
            "/api/auth/signup/",
            {
                "username": "existing-user",
                "password": self.password,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            get_user_model().objects.filter(username="existing-user").count(), 1
        )

    def test_weak_password_is_rejected(self):
        response = self.client.post(
            "/api/auth/signup/",
            {
                "username": "weak-password-user",
                "password": "123",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)
        self.assertFalse(
            get_user_model().objects.filter(username="weak-password-user").exists()
        )

    def test_password_is_required(self):
        response = self.client.post(
            "/api/auth/signup/", {"username": "missing-password"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)

    def test_wallet_failure_rolls_back_user_creation(self):
        with patch(
            "accounts.services.accounts.create_account",
            side_effect=RuntimeError("wallet failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    "/api/auth/signup/",
                    {
                        "username": "rolled-back-user",
                        "password": self.password,
                    },
                    format="json",
                )
        self.assertFalse(
            get_user_model().objects.filter(username="rolled-back-user").exists()
        )
        self.assertFalse(Account.objects.exists())

from decimal import Decimal
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.test import APITestCase, APIClient
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import AccessToken

from accounts import services
from accounts.models import Account
from accounts.services import balance_updates


class WalletAuthorizationTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(
            username="alice", password="test-password-only"
        )
        cls.other = get_user_model().objects.create_user(username="bob")

    def setUp(self):
        self.account = Account.objects.create(owner=self.owner, balance=Decimal(10))
        self.other_account = Account.objects.create(
            owner=self.other, balance=Decimal(20)
        )
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.owner)}"
        )

    def test_login_and_refresh_tokens(self):
        client = APIClient()
        response = client.post(
            "/api/auth/token/",
            {"username": "alice", "password": "test-password-only"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        refreshed = client.post(
            "/api/auth/token/refresh/",
            {"refresh": response.data["refresh"]},
            format="json",
        )
        self.assertEqual(refreshed.status_code, 200)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {refreshed.data['access']}")
        self.assertEqual(
            client.get(f"/api/accounts/{self.account.ref_id}/balance/").status_code, 200
        )

    def test_wrong_password_is_rejected(self):
        response = APIClient().post(
            "/api/auth/token/",
            {"username": "alice", "password": "wrong"},
            format="json",
        )
        self.assertEqual(response.status_code, 401)

    @patch.object(APIView, "authentication_classes", [])
    @patch.object(APIView, "permission_classes", [AllowAny])
    def test_every_wallet_endpoint_requires_authentication(self):
        client = APIClient()
        self.assertEqual(client.get("/api/accounts/").status_code, 401)
        self.assertEqual(client.get("/api/accounts/directory/").status_code, 401)
        self.assertEqual(
            client.post("/api/accounts/", {}, format="json").status_code, 401
        )
        self.assertEqual(
            client.get(f"/api/accounts/{self.account.ref_id}/balance/").status_code, 401
        )
        self.assertEqual(
            client.post(
                f"/api/accounts/{self.account.ref_id}/deposits/",
                {"amount": "1.00"},
                format="json",
            ).status_code,
            401,
        )
        self.assertEqual(
            client.post(
                "/api/transfers/",
                {
                    "to_account_id": str(self.other_account.ref_id),
                    "amount": "1.00",
                },
                format="json",
            ).status_code,
            401,
        )

    def test_invalid_and_expired_tokens_are_rejected(self):
        expired = AccessToken.for_user(self.owner)
        expired.set_exp(lifetime=timedelta(seconds=-1))
        for token in ("invalid", str(expired)):
            self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
            self.assertEqual(
                self.client.get(
                    f"/api/accounts/{self.account.ref_id}/balance/"
                ).status_code,
                401,
            )

    def test_cannot_read_another_users_balance(self):
        response = self.client.get(
            f"/api/accounts/{self.other_account.ref_id}/balance/"
        )
        self.assertEqual(response.status_code, 404)

    def test_cannot_deposit_to_another_users_account(self):
        response = self.client.post(
            f"/api/accounts/{self.other_account.ref_id}/deposits/",
            {"amount": "1.00"},
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        self.other_account.refresh_from_db()
        self.assertEqual(
            (self.other_account.balance, self.other_account.version),
            (Decimal(20), 0),
        )

    def test_cannot_override_jwt_source_account(self):
        response = self.client.post(
            "/api/transfers/",
            {
                "from_account_id": str(self.other_account.ref_id),
                "to_account_id": str(self.other_account.ref_id),
                "amount": "1.00",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["from_account"]["id"], str(self.account.ref_id))
        self.account.refresh_from_db()
        self.other_account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal(9))
        self.assertEqual(self.other_account.balance, Decimal(21))

    def test_transfer_to_another_user_does_not_expose_their_balance(self):
        response = self.client.post(
            "/api/transfers/",
            {
                "to_account_id": str(self.other_account.ref_id),
                "amount": "1.00",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.data), {"from_account", "to_account_id", "amount"}
        )
        self.assertEqual(response.data["to_account_id"], str(self.other_account.ref_id))
        self.other_account.refresh_from_db()
        self.assertEqual(self.other_account.balance, Decimal(21))

    def test_account_owner_is_the_authenticated_user(self):
        new_user = get_user_model().objects.create_user(username="new-jwt-owner")
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(new_user)}"
        )
        response = self.client.post("/api/accounts/", {}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            Account.objects.get(ref_id=response.data["id"]).owner_id, new_user.pk
        )
        response = self.client.post(
            "/api/accounts/", {"owner_id": self.other.pk}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_service_lookup_enforces_ownership(self):
        with self.assertRaises(NotFound):
            services.get_account(self.other_account.ref_id, self.owner.pk)

    def test_directory_lists_all_accounts_without_private_fields(self):
        response = self.client.get("/api/accounts/directory/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data,
            [
                {
                    "ref_id": str(self.account.ref_id),
                    "username": self.owner.username,
                },
                {
                    "ref_id": str(self.other_account.ref_id),
                    "username": self.other.username,
                },
            ],
        )

    def test_directory_is_empty_when_no_accounts_exist(self):
        Account.objects.all().delete()
        response = self.client.get("/api/accounts/directory/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, [])

    def test_old_account_list_endpoint_is_removed(self):
        response = self.client.get("/api/accounts/")
        self.assertEqual(response.status_code, 405)


class RetryJitterTests(SimpleTestCase):
    def test_retry_delay_is_short_and_random(self):
        with patch("accounts.services.balance_updates.time.sleep") as sleep:
            for _ in range(5):
                balance_updates.wait_before_retry()
        delays = [call.args[0] for call in sleep.call_args_list]
        self.assertTrue(all(0.005 <= delay <= 0.025 for delay in delays))

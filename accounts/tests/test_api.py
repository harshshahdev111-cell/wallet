from uuid import uuid4
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase

from accounts import services
from accounts.constant import MAX_AMOUNT
from accounts.models import Account
from accounts.services import balance_updates
from accounts.services.exceptions import VersionConflict


class WalletAPITests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="wallet-owner")
        self.client.force_authenticate(self.user)
        self.source = Account.objects.create(owner=self.user, balance=Decimal("10.00"))
        self.recipient = get_user_model().objects.create_user(username="recipient")
        self.destination = Account.objects.create(
            owner=self.recipient, balance=Decimal("2.00")
        )

    def send(self, amount="3.00", **overrides):
        data = {
            "to_account_id": str(self.destination.ref_id),
            "amount": amount,
        }
        return self.client.post("/api/transfers/", data | overrides, format="json")

    def assert_balances(self, source, destination, version=0):
        self.source.refresh_from_db()
        self.destination.refresh_from_db()
        self.assertEqual(self.source.balance, Decimal(source))
        self.assertEqual(self.destination.balance, Decimal(destination))
        self.assertEqual(self.source.version, version)
        self.assertEqual(self.destination.version, version)

    def test_create_deposit_and_read_balance(self):
        new_user = get_user_model().objects.create_user(username="new-owner")
        self.client.force_authenticate(new_user)
        response = self.client.post("/api/accounts/", {}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["balance"], "0.00")
        account_id = response.data["id"]
        response = self.client.post(
            f"/api/accounts/{account_id}/deposits/", {"amount": "12.34"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/api/accounts/{account_id}/balance/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data,
            {
                "id": account_id,
                "balance": "12.34",
                "currency": "USD",
                "version": 1,
            },
        )

    def test_transfer_succeeds(self):
        response = self.send()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["amount"], "3.00")
        self.assert_balances("7.00", "5.00", version=1)

    def test_transfer_refused_without_changing_either_account(self):
        response = self.send("10.01")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(str(response.data["detail"]), "Insufficient funds.")
        self.assert_balances("10.00", "2.00")

    def test_transfer_can_empty_account(self):
        self.assertEqual(self.send("10.00").status_code, 200)
        self.assert_balances("0.00", "12.00", version=1)

    def test_invalid_amounts(self):
        for amount in (
            0,
            -1,
            "0.001",
            "0.99",
            True,
            "not-money",
            None,
            "NaN",
            "Infinity",
            str(MAX_AMOUNT + 1),
        ):
            with self.subTest(amount=amount):
                self.assertEqual(self.send(amount).status_code, 400)
                response = self.client.post(
                    f"/api/accounts/{self.source.ref_id}/deposits/",
                    {"amount": amount},
                    format="json",
                )
                self.assertEqual(response.status_code, 400)
        self.assert_balances("10.00", "2.00")

    def test_self_transfer_is_rejected(self):
        self.assertEqual(
            self.send(to_account_id=str(self.source.ref_id)).status_code, 400
        )
        self.assert_balances("10.00", "2.00")

    def test_missing_account_does_not_debit_source(self):
        self.assertEqual(self.send(to_account_id=str(uuid4())).status_code, 404)
        self.assert_balances("10.00", "2.00")

    def test_missing_account_read_and_deposit(self):
        self.assertEqual(
            self.client.get(f"/api/accounts/{uuid4()}/balance/").status_code, 404
        )
        self.assertEqual(
            self.client.post(
                f"/api/accounts/{uuid4()}/deposits/", {"amount": 10}, format="json"
            ).status_code,
            404,
        )

    def test_account_cannot_be_created_with_free_money(self):
        response = self.client.post("/api/accounts/", {"balance": 1000}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Account.objects.count(), 2)

    def test_overflow_rolls_back_transfer_and_deposit(self):
        Account.objects.filter(pk=self.destination.pk).update(balance=MAX_AMOUNT)
        self.assertEqual(self.send().status_code, 400)
        self.assert_balances("10.00", MAX_AMOUNT)
        self.client.force_authenticate(self.recipient)
        response = self.client.post(
            f"/api/accounts/{self.destination.ref_id}/deposits/",
            {"amount": 1},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assert_balances("10.00", MAX_AMOUNT)

    def test_stale_version_cannot_overwrite_new_balance(self):
        stale = Account.objects.get(pk=self.source.pk)
        services.deposit(self.source.ref_id, Decimal("1.50"), owner_id=self.user.pk)
        with self.assertRaises(VersionConflict):
            balance_updates.compare_and_swap(stale, Decimal("5.00"))
        self.source.refresh_from_db()
        self.assertEqual(
            (self.source.balance, self.source.version), (Decimal("11.50"), 1)
        )

    def test_conflict_on_second_write_rolls_back_first_write(self):
        original = balance_updates.compare_and_swap

        def conflict_on_destination(account, balance):
            if account.pk == self.destination.pk:
                raise VersionConflict
            return original(account, balance)

        with patch(
            "accounts.services.balance_updates.compare_and_swap",
            side_effect=conflict_on_destination,
        ):
            response = self.send()
        self.assertEqual(response.status_code, 409)
        self.assert_balances("10.00", "2.00")

    def test_transient_version_conflict_retries_successfully(self):
        original = balance_updates.compare_and_swap
        calls = 0

        def conflict_once(account, balance):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise VersionConflict
            return original(account, balance)

        with patch(
            "accounts.services.balance_updates.compare_and_swap",
            side_effect=conflict_once,
        ):
            self.assertEqual(self.send().status_code, 200)
        self.assert_balances("7.00", "5.00", version=1)

    def test_database_rejects_negative_balance(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Account.objects.filter(pk=self.source.pk).update(balance=Decimal("-0.01"))

    def test_decimal_deposits_are_exact(self):
        new_user = get_user_model().objects.create_user(username="decimal-owner")
        self.client.force_authenticate(new_user)
        account = services.create_account(new_user.pk)
        for amount in ("1.10", "1.20", "1.01"):
            response = self.client.post(
                f"/api/accounts/{account.ref_id}/deposits/",
                {"amount": amount},
                format="json",
            )
            self.assertEqual(response.status_code, 200)
        account.refresh_from_db()
        self.assertEqual(account.balance, Decimal("3.31"))
        self.assertEqual(response.data["balance"], "3.31")

    def test_extra_payload_fields_cannot_override_currency(self):
        response = self.send(currency="EUR")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["from_account"]["currency"], "USD")
        self.assert_balances("7.00", "5.00", version=1)

    def test_amount_is_required_in_payload(self):
        response = self.client.post(
            f"/api/accounts/{self.source.ref_id}/deposits/", {}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("amount", response.data)
        self.assert_balances("10.00", "2.00")

    def test_maximum_balance_is_stored_exactly(self):
        new_user = get_user_model().objects.create_user(username="maximum-owner")
        account = services.create_account(new_user.pk)
        services.deposit(account.ref_id, MAX_AMOUNT, owner_id=new_user.pk)
        account.refresh_from_db()
        self.assertEqual(account.balance, MAX_AMOUNT)

    def test_currency_must_match_account(self):
        another = get_user_model().objects.create_user(username="legacy-owner")
        recipient = Account.objects.create(owner=another, currency="INR")
        self.assertEqual(
            self.send(to_account_id=str(recipient.ref_id)).status_code, 400
        )
        self.source.refresh_from_db()
        recipient.refresh_from_db()
        self.assertEqual(self.source.balance, Decimal("10.00"))
        self.assertEqual(recipient.balance, Decimal("0.00"))

    def test_currency_cannot_be_set_in_payload(self):
        response = self.client.post(
            "/api/accounts/", {"currency": "INR"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.source.refresh_from_db()
        self.assertEqual(self.source.currency, "USD")

    def test_user_cannot_create_a_second_account(self):
        response = self.client.post("/api/accounts/", {}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Account.objects.filter(owner=self.user).count(), 1)

    def test_database_enforces_one_account_per_user(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Account.objects.create(owner=self.user)

    def test_transfer_requires_the_jwt_user_to_have_an_account(self):
        user = get_user_model().objects.create_user(username="no-wallet")
        self.client.force_authenticate(user)
        self.assertEqual(self.send().status_code, 404)
        self.assert_balances("10.00", "2.00")

    def test_account_api_exposes_uuid_references(self):
        response = self.client.get(f"/api/accounts/{self.source.ref_id}/balance/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], str(self.source.ref_id))
        self.assertEqual(
            self.client.get(f"/api/accounts/{self.source.pk}/balance/").status_code, 404
        )

    def test_transfer_recipient_must_be_a_uuid(self):
        for account_id in ("not-a-uuid", "", None):
            with self.subTest(account_id=account_id):
                self.assertEqual(self.send(to_account_id=account_id).status_code, 400)
        self.assertEqual(self.send(to_account_id=self.destination.pk).status_code, 404)
        self.assert_balances("10.00", "2.00")

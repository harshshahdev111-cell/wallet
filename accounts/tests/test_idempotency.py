from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TransactionTestCase
from rest_framework.test import APIClient, APITestCase

from accounts.models import Account, PaymentOperation
from accounts.services.idempotency import generate_request_hash


class IdempotencyTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="idempotency-owner")
        self.client.force_authenticate(self.user)
        self.source = Account.objects.create(owner=self.user, balance=Decimal(10))
        recipient = get_user_model().objects.create_user(
            username="idempotency-recipient"
        )
        self.destination = Account.objects.create(owner=recipient)
        self.transfer_data = {
            "to_account_id": str(self.destination.ref_id),
            "amount": "3.00",
        }

    def deposit(self, amount="1.00", key="deposit-1"):
        return self.client.post(
            f"/api/accounts/{self.source.ref_id}/deposits/",
            {"amount": amount},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_hash_normalizes_money(self):
        first = generate_request_hash("transfer", 1, Decimal("3"), 2)
        second = generate_request_hash("transfer", 1, Decimal("3.00"), 2)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)
        self.assertNotEqual(first, generate_request_hash("transfer", 1, Decimal(3), 3))

    def test_deposit_replays_original_response_after_balance_changes(self):
        first = self.deposit()
        self.assertEqual(first.status_code, 200)
        self.deposit(key="another-deposit")
        replay = self.deposit(amount="1")
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data, first.data)
        self.assertEqual(replay["Idempotency-Replayed"], "true")
        self.source.refresh_from_db()
        self.assertEqual((self.source.balance, self.source.version), (Decimal(12), 2))

    def test_duplicate_transfer_moves_money_once(self):
        responses = [
            self.client.post(
                "/api/transfers/",
                self.transfer_data,
                format="json",
                HTTP_IDEMPOTENCY_KEY="transfer-1",
            )
            for _ in range(2)
        ]
        self.assertEqual([response.status_code for response in responses], [200, 200])
        self.assertEqual(responses[0].data, responses[1].data)
        self.source.refresh_from_db()
        self.destination.refresh_from_db()
        self.assertEqual(
            (self.source.balance, self.destination.balance),
            (Decimal(7), Decimal(3)),
        )
        self.assertEqual((self.source.version, self.destination.version), (1, 1))
        self.assertEqual(PaymentOperation.objects.count(), 1)
        self.assertEqual(
            PaymentOperation.objects.get().status, PaymentOperation.Status.SUCCEEDED
        )

    def test_same_key_with_different_payload_is_conflict(self):
        self.assertEqual(self.deposit().status_code, 200)
        self.assertEqual(self.deposit("2.00").status_code, 409)
        self.assertEqual(
            self.client.post(
                "/api/transfers/",
                self.transfer_data,
                format="json",
                HTTP_IDEMPOTENCY_KEY="deposit-1",
            ).status_code,
            409,
        )
        self.source.refresh_from_db()
        self.assertEqual(self.source.balance, Decimal(11))

    def test_failed_request_does_not_reserve_key(self):
        first = self.client.post(
            "/api/transfers/",
            self.transfer_data | {"amount": "11.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="retry-after-failure",
        )
        self.assertEqual(first.status_code, 409)
        self.assertFalse(PaymentOperation.objects.exists())
        self.assertEqual(self.deposit(key="retry-after-failure").status_code, 200)

    def test_keys_are_scoped_to_user(self):
        self.deposit(key="shared-key")
        other = get_user_model().objects.create_user(username="another-owner")
        account = Account.objects.create(owner=other)
        self.client.force_authenticate(other)
        response = self.client.post(
            f"/api/accounts/{account.ref_id}/deposits/",
            {"amount": "2.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="shared-key",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["balance"], "2.00")
        self.assertEqual(PaymentOperation.objects.count(), 2)

    def test_invalid_keys_are_rejected(self):
        for key in ("", " ", "has space", "line\nbreak", "é", "x" * 256):
            with self.subTest(key=key):
                self.assertEqual(self.deposit(key=key).status_code, 400)
        self.assertFalse(PaymentOperation.objects.exists())

    def test_only_succeeded_operations_can_be_replayed(self):
        for status in (
            PaymentOperation.Status.PENDING,
            PaymentOperation.Status.PROCESSING,
            PaymentOperation.Status.FAILED,
            PaymentOperation.Status.UNKNOWN,
        ):
            with self.subTest(status=status):
                PaymentOperation.objects.create(
                    owner=self.user,
                    idempotency_key=status,
                    request_hash=generate_request_hash(
                        "deposit", self.source.pk, Decimal(1)
                    ),
                    status=status,
                )
                self.assertEqual(self.deposit(key=status).status_code, 409)
        self.source.refresh_from_db()
        self.assertEqual((self.source.balance, self.source.version), (Decimal(10), 0))

    def test_saving_response_failure_rolls_back_balance(self):
        save = PaymentOperation.save

        def fail_response_save(record, *args, **kwargs):
            if "response_data" in kwargs.get("update_fields", []):
                raise RuntimeError("simulated persistence failure")
            return save(record, *args, **kwargs)

        with patch.object(PaymentOperation, "save", fail_response_save):
            with self.assertRaises(RuntimeError):
                self.deposit()
        self.source.refresh_from_db()
        self.assertEqual((self.source.balance, self.source.version), (Decimal(10), 0))
        self.assertFalse(PaymentOperation.objects.exists())


class ConcurrentIdempotencyTests(TransactionTestCase):
    def test_simultaneous_duplicate_requests_only_deposit_once(self):
        user = get_user_model().objects.create_user(username="concurrent-idempotency")
        account = Account.objects.create(owner=user)
        barrier = Barrier(2)

        def request():
            try:
                client = APIClient()
                client.force_authenticate(user)
                barrier.wait(timeout=10)
                response = client.post(
                    f"/api/accounts/{account.ref_id}/deposits/",
                    {"amount": "1.00"},
                    format="json",
                    HTTP_IDEMPOTENCY_KEY="concurrent-key",
                )
                return (
                    response.status_code,
                    response.data,
                    response["Idempotency-Replayed"],
                )
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: request(), range(2)))
        self.assertEqual([response[0] for response in responses], [200, 200])
        self.assertEqual(responses[0][1], responses[1][1])
        self.assertEqual({response[2] for response in responses}, {"false", "true"})
        account.refresh_from_db()
        self.assertEqual((account.balance, account.version), (Decimal(1), 1))
        self.assertEqual(PaymentOperation.objects.count(), 1)

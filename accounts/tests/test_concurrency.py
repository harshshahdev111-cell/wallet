from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TransactionTestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import Account


class ConcurrentTransferTests(TransactionTestCase):
    """Real PostgreSQL connections and commits, not TestCase's outer transaction."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(username="concurrent-owner")
        self.access_token = str(AccessToken.for_user(self.user))
        self.other = get_user_model().objects.create_user(
            username="other-concurrent-owner"
        )
        self.other_token = str(AccessToken.for_user(self.other))

    def run_simultaneously(self, payloads):
        barrier = Barrier(len(payloads))

        def worker(request_data):
            try:
                token, payload = request_data
                client = APIClient()
                client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
                barrier.wait(timeout=10)
                return client.post(
                    "/api/transfers/", payload, format="json"
                ).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
            return list(pool.map(worker, payloads))

    def test_concurrent_spending_cannot_overdraw_or_create_money(self):
        source = Account.objects.create(owner=self.user, balance=Decimal("1.00"))
        destinations = [
            Account.objects.create(
                owner=get_user_model().objects.create_user(
                    username=f"recipient-{index}"
                )
            )
            for index in range(4)
        ]
        statuses = self.run_simultaneously(
            [
                (
                    self.access_token,
                    {
                        "to_account_id": str(target.ref_id),
                        "amount": "1.00",
                    },
                )
                for target in destinations
            ]
        )
        self.assertEqual(statuses.count(200), 1)
        self.assertEqual(statuses.count(409), 3)
        balances = [account.balance for account in Account.objects.all()]
        self.assertEqual(sum(balances, Decimal(0)), Decimal("1.00"))
        self.assertTrue(all(balance >= Decimal(0) for balance in balances))
        source.refresh_from_db()
        self.assertEqual((source.balance, source.version), (Decimal(0), 1))

    def test_opposite_transfers_preserve_total_and_versions(self):
        first = Account.objects.create(owner=self.user, balance=Decimal("10.00"))
        second = Account.objects.create(owner=self.other, balance=Decimal("10.00"))
        statuses = self.run_simultaneously(
            [
                (
                    self.access_token,
                    {
                        "to_account_id": str(second.ref_id),
                        "amount": "1.00",
                    },
                ),
                (
                    self.other_token,
                    {
                        "to_account_id": str(first.ref_id),
                        "amount": "1.00",
                    },
                ),
            ]
        )
        self.assertEqual(statuses, [200, 200])
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(
            (first.balance, second.balance),
            (Decimal("10.00"), Decimal("10.00")),
        )
        self.assertEqual((first.version, second.version), (2, 2))

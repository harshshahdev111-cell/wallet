from decimal import Decimal
from uuid import UUID

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class BalanceMigrationTests(TransactionTestCase):
    def restore_latest_schema(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_existing_balances_and_versions_survive_conversion(self):
        old_target = [("accounts", "0001_initial")]
        new_target = [("accounts", "0002_account_money_balance")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        try:
            OldAccount = executor.loader.project_state(old_target).apps.get_model(
                "accounts", "Account"
            )
            values = [0, 1, 1234, 999999998000]
            ids = [
                OldAccount.objects.create(balance_paise=value, version=7).pk
                for value in values
            ]
            executor = MigrationExecutor(connection)
            executor.migrate(new_target)
            NewAccount = executor.loader.project_state(new_target).apps.get_model(
                "accounts", "Account"
            )
            for account_id, value in zip(ids, values):
                account = NewAccount.objects.get(pk=account_id)
                self.assertEqual(account.balance, Decimal(value) / 100)
                self.assertEqual(account.balance_currency, "INR")
                self.assertEqual(account.version, 7)
        finally:
            self.restore_latest_schema()

    def test_existing_accounts_get_an_inactive_owner(self):
        old_target = [("accounts", "0002_account_money_balance")]
        new_target = [("accounts", "0003_account_owner")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        try:
            OldAccount = executor.loader.project_state(old_target).apps.get_model(
                "accounts", "Account"
            )
            account_id = OldAccount.objects.create(
                balance=Decimal("7.00"), version=3
            ).pk
            executor = MigrationExecutor(connection)
            executor.migrate(new_target)
            NewAccount = executor.loader.project_state(new_target).apps.get_model(
                "accounts", "Account"
            )
            account = NewAccount.objects.select_related("owner").get(pk=account_id)
            self.assertFalse(account.owner.is_active)
            self.assertEqual(account.owner.password, "!")
            self.assertEqual(account.balance, Decimal("7.00"))
            self.assertEqual(account.version, 3)
        finally:
            self.restore_latest_schema()

    def test_payment_operation_migration_preserves_saved_requests(self):
        old_target = [("accounts", "0004_idempotency_record")]
        new_target = [("accounts", "0005_payment_operation")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        try:
            apps = executor.loader.project_state(old_target).apps
            User = apps.get_model("auth", "User")
            Record = apps.get_model("accounts", "IdempotencyRecord")
            user = User.objects.create(username="migration-owner", password="!")
            response = {
                "id": 10,
                "balance": "5.00",
                "balance_currency": "INR",
                "version": 1,
            }
            record = Record.objects.create(
                owner_id=user.pk,
                idempotency_key="saved-key",
                request_hash="a" * 64,
                response_data=response,
            )
            executor = MigrationExecutor(connection)
            executor.migrate(new_target)
            Operation = executor.loader.project_state(new_target).apps.get_model(
                "accounts", "PaymentOperation"
            )
            payment = Operation.objects.get(
                owner_id=user.pk, idempotency_key="saved-key"
            )
            self.assertIsInstance(payment.pk, UUID)
            self.assertEqual(payment.request_hash, record.request_hash)
            self.assertEqual(payment.response_data, response)
            self.assertEqual(payment.status, "succeeded")
            self.assertEqual(payment.created_at, record.created_at)
            tables = connection.introspection.table_names()
            self.assertNotIn("accounts_idempotencyrecord", tables)
            self.assertIn("accounts_paymentoperation", tables)
        finally:
            self.restore_latest_schema()

    def test_decimal_migration_preserves_balance_and_currency(self):
        old_target = [("accounts", "0005_payment_operation")]
        new_target = [("accounts", "0006_decimal_balance_currency")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        try:
            apps = executor.loader.project_state(old_target).apps
            user = apps.get_model("auth", "User").objects.create(
                username="decimal-owner", password="!"
            )
            account = apps.get_model("accounts", "Account").objects.create(
                owner_id=user.pk,
                balance=Decimal("123.45"),
                balance_currency="INR",
                version=8,
            )
            payment = apps.get_model("accounts", "PaymentOperation").objects.create(
                owner_id=user.pk,
                idempotency_key="legacy-decimal",
                request_hash="b" * 64,
                status="succeeded",
                response_data={
                    "id": account.pk,
                    "balance": "123.45",
                    "balance_currency": "INR",
                    "version": 8,
                },
            )
            executor = MigrationExecutor(connection)
            executor.migrate(new_target)
            apps = executor.loader.project_state(new_target).apps
            Account = apps.get_model("accounts", "Account")
            migrated = Account.objects.get(pk=account.pk)
            self.assertEqual(
                (migrated.balance, migrated.currency, migrated.version),
                (Decimal("123.45"), "INR", 8),
            )
            self.assertEqual(Account.objects.create(owner_id=user.pk).currency, "USD")
            field = Account._meta.get_field("balance")
            self.assertEqual((field.max_digits, field.decimal_places), (12, 2))
            migrated_payment = apps.get_model(
                "accounts", "PaymentOperation"
            ).objects.get(pk=payment.pk)
            self.assertEqual(migrated_payment.response_data["currency"], "INR")
            self.assertNotIn("balance_currency", migrated_payment.response_data)
            self.assertEqual(migrated_payment.request_hash, payment.request_hash)
        finally:
            self.restore_latest_schema()

    def test_decimal_migration_refuses_balances_that_would_overflow(self):
        old_target = [("accounts", "0005_payment_operation")]
        new_target = [("accounts", "0006_decimal_balance_currency")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        apps = executor.loader.project_state(old_target).apps
        user = apps.get_model("auth", "User").objects.create(
            username="large-balance", password="!"
        )
        Account = apps.get_model("accounts", "Account")
        account = Account.objects.create(
            owner_id=user.pk, balance=Decimal("10000000000.00")
        )
        try:
            with self.assertRaisesRegex(RuntimeError, "exceeds DecimalField"):
                MigrationExecutor(connection).migrate(new_target)
            account.refresh_from_db()
            self.assertEqual(account.balance, Decimal("10000000000.00"))
            self.assertEqual(account.balance_currency, "INR")
        finally:
            Account.objects.filter(pk=account.pk).delete()
            self.restore_latest_schema()

    def test_single_account_migration_preserves_total_without_currency_conversion(self):
        old_target = [("accounts", "0006_decimal_balance_currency")]
        new_target = [("accounts", "0007_single_account_per_user")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        try:
            apps = executor.loader.project_state(old_target).apps
            user = apps.get_model("auth", "User").objects.create(
                username="duplicate-owner", password="!"
            )
            Account = apps.get_model("accounts", "Account")
            first = Account.objects.create(
                owner_id=user.pk, balance=Decimal("3.25"), currency="INR", version=4
            )
            Account.objects.create(
                owner_id=user.pk, balance=Decimal("2.75"), currency="INR", version=2
            )
            Account.objects.create(owner_id=user.pk, balance=0, currency="USD")
            executor = MigrationExecutor(connection)
            executor.migrate(new_target)
            Account = executor.loader.project_state(new_target).apps.get_model(
                "accounts", "Account"
            )
            account = Account.objects.get(owner_id=user.pk)
            self.assertEqual(account.pk, first.pk)
            self.assertEqual(
                (account.balance, account.currency, account.version),
                (Decimal("6.00"), "INR", 5),
            )
        finally:
            self.restore_latest_schema()

    def test_single_account_migration_refuses_to_combine_funded_currencies(self):
        old_target = [("accounts", "0006_decimal_balance_currency")]
        new_target = [("accounts", "0007_single_account_per_user")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        apps = executor.loader.project_state(old_target).apps
        user = apps.get_model("auth", "User").objects.create(
            username="mixed-owner", password="!"
        )
        Account = apps.get_model("accounts", "Account")
        usd = Account.objects.create(
            owner_id=user.pk, balance=Decimal("2.00"), currency="USD"
        )
        inr = Account.objects.create(
            owner_id=user.pk, balance=Decimal("3.00"), currency="INR"
        )
        try:
            with self.assertRaisesRegex(RuntimeError, "different currencies"):
                MigrationExecutor(connection).migrate(new_target)
            self.assertEqual(Account.objects.filter(owner_id=user.pk).count(), 2)
            usd.refresh_from_db()
            inr.refresh_from_db()
            self.assertEqual(
                (usd.balance, inr.balance), (Decimal("2.00"), Decimal("3.00"))
            )
        finally:
            Account.objects.filter(pk=inr.pk).delete()
            self.restore_latest_schema()

    def test_uuid_migration_preserves_balances_and_idempotency_hashes(self):
        old_target = [("accounts", "0008_remove_currency_choices")]
        new_target = [("accounts", "0009_account_ref_id")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        try:
            apps = executor.loader.project_state(old_target).apps
            User = apps.get_model("auth", "User")
            Account = apps.get_model("accounts", "Account")
            PaymentOperation = apps.get_model("accounts", "PaymentOperation")
            owner = User.objects.create(username="uuid-owner", password="!")
            recipient = User.objects.create(username="uuid-recipient", password="!")
            source = Account.objects.create(
                owner_id=owner.pk, balance=Decimal("12.34"), version=3
            )
            target = Account.objects.create(owner_id=recipient.pk)
            payment = PaymentOperation.objects.create(
                owner_id=owner.pk,
                idempotency_key="uuid-migration",
                request_hash="c" * 64,
                status="succeeded",
                response_data={
                    "from_account": {
                        "id": source.pk,
                        "balance": "12.34",
                        "currency": "USD",
                        "version": 3,
                    },
                    "to_account_id": target.pk,
                    "amount": "1.00",
                },
            )
            executor = MigrationExecutor(connection)
            executor.migrate(new_target)
            apps = executor.loader.project_state(new_target).apps
            Account = apps.get_model("accounts", "Account")
            migrated = Account.objects.get(pk=source.pk)
            migrated_target = Account.objects.get(pk=target.pk)
            self.assertIsInstance(migrated.ref_id, UUID)
            self.assertNotEqual(migrated.ref_id, migrated_target.ref_id)
            self.assertEqual(
                (migrated.balance, migrated.version), (Decimal("12.34"), 3)
            )
            payment = apps.get_model("accounts", "PaymentOperation").objects.get(
                pk=payment.pk
            )
            self.assertEqual(payment.request_hash, "c" * 64)
            self.assertEqual(
                payment.response_data["from_account"]["id"], str(migrated.ref_id)
            )
            self.assertEqual(
                payment.response_data["to_account_id"], str(migrated_target.ref_id)
            )
        finally:
            self.restore_latest_schema()

"""Move money between two distinct accounts."""

from decimal import Decimal
from uuid import UUID

from django.db import transaction
from rest_framework.exceptions import ValidationError

from accounts.constant import MAX_ATTEMPTS, MAX_AMOUNT
from accounts.models import Account

from . import balance_updates
from .accounts import get_current_account, get_transfer_recipient
from .exceptions import VersionConflict, WalletConflict


def transfer(
    to_account_id: UUID,
    amount: Decimal,
    *,
    owner_id: int,
) -> tuple[Account, Account]:
    for attempt in range(MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                source = get_current_account(owner_id)
                if source.ref_id == to_account_id:
                    raise ValidationError("Source and destination must differ.")
                destination = get_transfer_recipient(to_account_id)
                if source.currency != destination.currency:
                    raise ValidationError("Both accounts must use the same currency.")
                if source.balance < amount:
                    raise WalletConflict("Insufficient funds.")
                if destination.balance + amount > MAX_AMOUNT:
                    raise ValidationError("Balance exceeds the supported limit.")

                source.balance -= amount
                destination.balance += amount
                # Always write the lower ID first to avoid opposite-transfer deadlocks.
                for account in sorted(
                    (source, destination), key=lambda account: account.pk
                ):
                    balance_updates.compare_and_swap(account, account.balance)
            return source, destination
        except VersionConflict:
            # Both writes roll back; fetch fresh accounts on the next attempt.
            if attempt + 1 < MAX_ATTEMPTS:
                balance_updates.wait_before_retry()
            continue
    raise WalletConflict()

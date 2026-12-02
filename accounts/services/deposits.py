"""Credit externally supplied funds to one account."""

from decimal import Decimal
from uuid import UUID

from django.db import transaction
from rest_framework.exceptions import ValidationError

from accounts.constant import MAX_ATTEMPTS, MAX_AMOUNT
from accounts.models import Account

from . import balance_updates
from .accounts import get_account
from .exceptions import VersionConflict, WalletConflict


def deposit(account_id: UUID, amount: Decimal, *, owner_id: int) -> Account:
    for attempt in range(MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                account = get_account(account_id, owner_id)
                balance = account.balance + amount
                if balance > MAX_AMOUNT:
                    raise ValidationError("Balance exceeds the supported limit.")
                balance_updates.compare_and_swap(account, balance)
            return account
        except VersionConflict:
            if attempt + 1 < MAX_ATTEMPTS:
                balance_updates.wait_before_retry()
            continue
    raise WalletConflict()

"""Shared optimistic version check for a single account update."""

import random
import time
from decimal import Decimal

from accounts.models import Account
from accounts.constant import MIN_RETRY_DELAY_SECONDS, MAX_RETRY_DELAY_SECONDS

from .exceptions import VersionConflict


def compare_and_swap(account: Account, balance: Decimal) -> None:
    changed = Account.objects.filter(
        pk=account.pk,
        owner_id=account.owner_id,
        currency=account.currency,
        version=account.version,
    ).update(balance=balance, version=account.version + 1)
    if changed != 1:
        raise VersionConflict
    account.balance = balance
    account.version += 1


def wait_before_retry() -> None:
    """Back off briefly after rollback so competing requests spread out."""
    time.sleep(random.uniform(MIN_RETRY_DELAY_SECONDS, MAX_RETRY_DELAY_SECONDS))

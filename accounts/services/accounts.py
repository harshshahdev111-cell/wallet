"""Account creation and balance lookup."""

from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.db import transaction
from rest_framework.exceptions import NotFound

from accounts.models import Account
from .exceptions import WalletConflict


def create_user_with_account(username: str, password: str) -> User:
    with transaction.atomic():
        user = get_user_model().objects.create_user(
            username=username, password=password
        )
        create_account(user.pk)
        return user


def create_account(owner_id: int) -> Account:
    account, created = Account.objects.get_or_create(owner_id=owner_id)
    if not created:
        raise WalletConflict("You already have an account.")
    return account


def get_current_account(owner_id: int) -> Account:
    try:
        return Account.objects.get(owner_id=owner_id)
    except Account.DoesNotExist:
        raise NotFound("Create an account before making a transfer.") from None


def list_account_directory() -> list[Account]:
    return list(
        Account.objects.select_related("owner").order_by("owner__username", "ref_id")
    )


def get_account(account_id: UUID, owner_id: int) -> Account:
    try:
        return Account.objects.get(ref_id=account_id, owner_id=owner_id)
    except Account.DoesNotExist:
        raise NotFound("Account not found.") from None


def get_transfer_recipient(account_id: UUID) -> Account:
    """Recipients can receive funds; this lookup does not grant read access."""
    try:
        return Account.objects.get(ref_id=account_id, owner__is_active=True)
    except Account.DoesNotExist:
        raise NotFound("Account not found.") from None

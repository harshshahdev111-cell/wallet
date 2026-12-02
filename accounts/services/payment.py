"""Execute wallet payment operations and replay completed responses."""

from collections.abc import Callable
from typing import Any

from django.db import transaction

from accounts.models import PaymentOperation

from .exceptions import WalletConflict
from .idempotency import validate_idempotency_key


def process_payment(
    owner_id: int,
    key: str | None,
    request_hash: str,
    operation: Callable[[], dict[str, Any]],
) -> tuple[dict[str, Any], bool]:
    """Commit the money movement and its saved response together, or replay it."""
    if key is None:
        return operation(), False
    validate_idempotency_key(key)

    with transaction.atomic():
        # The unique constraint makes concurrent requests for the same key wait
        # for the first transaction to commit or roll back before proceeding.
        payment, created = PaymentOperation.objects.get_or_create(
            owner_id=owner_id,
            idempotency_key=key,
            defaults={
                "request_hash": request_hash,
                "status": PaymentOperation.Status.PROCESSING,
            },
        )
        if not created:
            if payment.request_hash != request_hash:
                raise WalletConflict(
                    "Idempotency key was already used for a different request."
                )
            if payment.status != PaymentOperation.Status.SUCCEEDED:
                raise WalletConflict("Payment operation is not complete. Please retry.")
            return payment.response_data, True

        response_data = operation()
        payment.response_data = response_data
        payment.status = PaymentOperation.Status.SUCCEEDED
        payment.save(update_fields=["response_data", "status", "updated_at"])
        return response_data, False

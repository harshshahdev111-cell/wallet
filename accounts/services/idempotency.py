"""Canonical request hashing and idempotency key validation."""

import hashlib
import json
from decimal import Decimal
from rest_framework.exceptions import ValidationError
from accounts.constant import (
    DEFAULT_CURRENCY,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    MONEY_DECIMAL_PLACES,
)


def generate_request_hash(
    operation: str,
    account_id: int,
    amount: Decimal,
    to_account_id: int | None = None,
    currency: str = DEFAULT_CURRENCY,
) -> str:
    """Hash validated wallet fields using canonical JSON."""
    amount_text = str(round(amount, MONEY_DECIMAL_PLACES))
    payload = {
        "operation": operation,
        "account_id": str(account_id),
        "amount": amount_text,
        "currency": currency.lower(),
    }
    if to_account_id is not None:
        payload["to_account_id"] = str(to_account_id)
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def validate_idempotency_key(key: str) -> None:
    if not key or len(key) > MAX_IDEMPOTENCY_KEY_LENGTH:
        raise ValidationError(
            f"Idempotency-Key must be 1–{MAX_IDEMPOTENCY_KEY_LENGTH} characters long."
        )
    if not key.isascii() or not key.isprintable() or " " in key:
        raise ValidationError(
            "Idempotency-Key must use visible ASCII characters without spaces."
        )

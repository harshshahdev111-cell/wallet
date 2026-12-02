import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from .constant import (
    CURRENCY_MAX_LENGTH,
    DEFAULT_CURRENCY,
    MAX_AMOUNT,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    MONEY_DECIMAL_PLACES,
    MONEY_MAX_DIGITS,
    PAYMENT_STATUS_MAX_LENGTH,
    REQUEST_HASH_LENGTH,
)


class Account(models.Model):
    ref_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="wallet_account",
    )
    balance = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(MAX_AMOUNT)],
        editable=False,
    )
    currency = models.CharField(
        max_length=CURRENCY_MAX_LENGTH,
        default=DEFAULT_CURRENCY,
        editable=False,
    )
    version = models.PositiveBigIntegerField(default=0, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(balance__gte=0),
                name="account_balance_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(balance__lte=MAX_AMOUNT),
                name="account_balance_within_limit",
            ),
        ]


class PaymentOperation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        UNKNOWN = "unknown", "Unknown"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payment_operations",
    )
    idempotency_key = models.CharField(max_length=MAX_IDEMPOTENCY_KEY_LENGTH)
    request_hash = models.CharField(max_length=REQUEST_HASH_LENGTH)
    status = models.CharField(
        max_length=PAYMENT_STATUS_MAX_LENGTH,
        choices=Status.choices,
        default=Status.PENDING,
    )
    response_data = models.JSONField(default=dict)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "idempotency_key"],
                name="unique_payment_operation_key",
            )
        ]

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from .constant import (
    MAX_AMOUNT,
    MIN_AMOUNT,
    MONEY_DECIMAL_PLACES,
    MONEY_MAX_DIGITS,
)
from .models import Account
from .services.accounts import create_user_with_account


class AccountSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="ref_id", read_only=True)

    class Meta:
        model = Account
        fields = ["id", "balance", "currency", "version"]
        read_only_fields = fields


class SignupSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    account = AccountSerializer(source="wallet_account", read_only=True)

    class Meta:
        model = get_user_model()
        fields = ["username", "password", "account"]

    def validate_password(self, value):
        user = self.Meta.model(username=self.initial_data.get("username", ""))
        validate_password(value, user=user)
        return value

    def create(self, validated_data):
        return create_user_with_account(**validated_data)


class AccountDirectorySerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="owner.username", read_only=True)

    class Meta:
        model = Account
        fields = ["ref_id", "username"]
        read_only_fields = fields


class DepositSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        min_value=MIN_AMOUNT,
        max_value=MAX_AMOUNT,
    )


class TransferSerializer(serializers.Serializer):
    to_account_id = serializers.UUIDField()
    amount = serializers.DecimalField(
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        min_value=MIN_AMOUNT,
        max_value=MAX_AMOUNT,
    )

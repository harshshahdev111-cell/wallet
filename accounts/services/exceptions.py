"""API conflicts and the internal optimistic-lock retry signal."""

from rest_framework.exceptions import APIException


class WalletConflict(APIException):
    status_code = 409
    default_detail = "Account changed concurrently. Please retry."
    default_code = "wallet_conflict"


class VersionConflict(Exception):
    """Internal signal: roll back this attempt before retrying."""

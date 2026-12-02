from django.urls import path

from .views import (
    AccountCreateView,
    AccountDirectoryView,
    BalanceView,
    DepositView,
    SignupView,
    TransferView,
)

urlpatterns = [
    path("auth/signup/", SignupView.as_view(), name="signup"),
    path("accounts/", AccountCreateView.as_view(), name="account-create"),
    path(
        "accounts/directory/", AccountDirectoryView.as_view(), name="account-directory"
    ),
    path("accounts/<uuid:account_id>/balance/", BalanceView.as_view(), name="balance"),
    path("accounts/<uuid:account_id>/deposits/", DepositView.as_view(), name="deposit"),
    path("transfers/", TransferView.as_view(), name="transfer"),
]

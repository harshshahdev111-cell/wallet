from rest_framework import status
from rest_framework.generics import CreateAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken

from . import services
from .serializers import (
    AccountDirectorySerializer,
    AccountSerializer,
    DepositSerializer,
    TransferSerializer,
    SignupSerializer,
)
from .services.idempotency import generate_request_hash
from .services.payment import process_payment


class SignupView(CreateAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    serializer_class = SignupSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        refresh = RefreshToken.for_user(user)
        response_data = serializer.data
        response_data["access"] = str(refresh.access_token)
        response_data["refresh"] = str(refresh)
        return Response(response_data, status=status.HTTP_201_CREATED)


class AccountDirectoryView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        accounts = services.list_account_directory()
        return Response(AccountDirectorySerializer(accounts, many=True).data)


class AccountCreateView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if request.data != {}:
            return Response(
                {"detail": "Send an empty JSON object to create an account."},
                status=400,
            )
        account = services.create_account(request.user.pk)
        return Response(AccountSerializer(account).data, status=status.HTTP_201_CREATED)


class BalanceView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, account_id):
        return Response(
            AccountSerializer(services.get_account(account_id, request.user.pk)).data
        )


class DepositView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, account_id):
        serializer = DepositSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        amount = serializer.validated_data["amount"]
        account = services.get_account(account_id, request.user.pk)

        def perform_deposit():
            account = services.deposit(account_id, amount, owner_id=request.user.pk)
            return AccountSerializer(account).data

        response_data, replayed = process_payment(
            owner_id=request.user.pk,
            key=request.headers.get("Idempotency-Key"),
            request_hash=generate_request_hash(
                "deposit", account.pk, amount, currency=account.currency
            ),
            operation=perform_deposit,
        )
        return Response(
            response_data, headers={"Idempotency-Replayed": str(replayed).lower()}
        )


class TransferView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = TransferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        account = services.get_current_account(request.user.pk)
        recipient = services.get_transfer_recipient(data["to_account_id"])

        def perform_transfer():
            source, destination = services.transfer(owner_id=request.user.pk, **data)
            return {
                "from_account": AccountSerializer(source).data,
                "to_account_id": str(destination.ref_id),
                "amount": serializer.data["amount"],
            }

        response_data, replayed = process_payment(
            owner_id=request.user.pk,
            key=request.headers.get("Idempotency-Key"),
            request_hash=generate_request_hash(
                "transfer",
                account.pk,
                data["amount"],
                recipient.pk,
                currency=account.currency,
            ),
            operation=perform_transfer,
        )
        return Response(
            response_data, headers={"Idempotency-Replayed": str(replayed).lower()}
        )

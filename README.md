<div align="center">

# Wallet API

**A small wallet service focused on correctness.**

Django REST Framework &bull; PostgreSQL &bull; JWT authentication

![Django REST Framework](https://img.shields.io/badge/API-Django_REST_Framework-092E20?style=flat-square)
![PostgreSQL](https://img.shields.io/badge/Database-PostgreSQL-4169E1?style=flat-square)
![Simple JWT](https://img.shields.io/badge/Auth-Simple_JWT-6B46C1?style=flat-square)
![Docker Compose](https://img.shields.io/badge/Run-Docker_Compose-2496ED?style=flat-square)

[Quick start](#quick-start) &bull; [API](#api) &bull; [Correctness](#correctness) &bull; [Verification](#verification) &bull; [Project layout](#project-layout)

</div>

---

Create accounts, deposit funds, transfer money and read balances. Includes
idempotency keys, concurrent-transfer tests and persistent storage.

## Quick start

**Prerequisite:** Docker Desktop, or Docker Engine with Docker Compose, installed and running.

### Start the application

From the repository root:

```sh
docker compose up --build
```

PostgreSQL starts, migrations are applied and the API becomes available at
**[localhost:8000/api/](http://localhost:8000/api/)**. Use the endpoints below;
there is no index page. No local Python installation or manual database setup is required.

### Run the tests

In a second terminal:

```sh
docker compose exec web python manage.py test
```

Tests use a separate PostgreSQL database. To focus on the optional stretches:

```sh
docker compose exec web python manage.py test accounts.tests.test_idempotency accounts.tests.test_concurrency
```

## API

### Test with Postman

Import [the Postman collection](postman/Wallet.postman_collection.json) and run its
21 numbered requests in order. It creates test users, captures tokens and UUIDs,
and checks the complete wallet flow automatically. See the
[Postman instructions](postman/README.md) for setup and expected results.

**Flow:** Sign up (wallet + tokens) -> discover a recipient -> deposit or transfer.

### Signup: create your wallet and receive tokens

**`POST /api/auth/signup/`**

```json
{
  "username": "your-username",
  "password": "your-strong-password"
}
```

Signup validates the password and creates the user and zero-balance USD wallet
in one transaction. A successful `201` response includes the wallet and JWT tokens:

```json
{
  "username": "your-username",
  "account": {
    "id": "<account_uuid>",
    "balance": "0.00",
    "currency": "USD",
    "version": 0
  },
  "access": "<access-token>",
  "refresh": "<refresh-token>"
}
```

Use the access token immediately. No separate login or wallet-creation request is
required after signup. Duplicate usernames and invalid passwords return `400`.

### Login: returning users

**`POST /api/auth/token/`**

```json
{
  "username": "your-username",
  "password": "your-strong-password"
}
```

A successful `200` response returns:

```json
{
  "access": "<access-token>",
  "refresh": "<refresh-token>"
}
```

Include the access token on protected wallet requests:

```http
Authorization: Bearer <access-token>
Content-Type: application/json
```

Get a new access token with **`POST /api/auth/token/refresh/`**:

```json
{"refresh":"<refresh-token>"}
```

### Endpoints

| Action | Method | Endpoint | JSON body |
| --- | --- | --- | --- |
| Discover recipient accounts | `GET` | `/api/accounts/directory/` | None |
| Deposit funds | `POST` | `/api/accounts/<account_uuid>/deposits/` | `{"amount":"10.00"}` |
| Read a balance | `GET` | `/api/accounts/<account_uuid>/balance/` | None |
| Transfer funds | `POST` | `/api/transfers/` | See below |

```json
{
  "to_account_id": "<recipient_uuid>",
  "amount": "3.00"
}
```

Signup returns the wallet UUID in `account.id`. Use it in URLs and transfer payloads.
Keep the trailing slashes. For a manual transfer, sign up a second user; their wallet
is created automatically.

For an existing user created outside signup who has no wallet,
`POST /api/accounts/` with `{}` remains available as an authenticated fallback.

`GET /api/accounts/directory/` lists all accounts for authenticated users. Each
entry contains only `ref_id` and `username`:

```json
[
  {
    "ref_id": "617cc97d-6f76-49f7-a874-0159cb20b550",
    "username": "recipient"
  }
]
```

Use a recipient's `ref_id` as `to_account_id` when transferring. Balances,
versions and internal database IDs are not included in the directory.

### Account rules

- **One account per user.** Transfer sources are derived from the authenticated JWT user.
- **USD by default.** Currency is set by the model and cannot be changed through the API.
- **Exact decimal amounts.** Two decimal places, a minimum payment of `1.00` and a maximum balance of `9999999999.99`.
- **Private balances.** Users can only read and deposit into their own account. Transfer responses include the sender's balance and recipient UUID.

| Response | Meaning |
| --- | --- |
| `201` | Account created with a zero balance |
| `200` | Deposit, transfer or balance read succeeded |
| `400` | Invalid amount or self-transfer |
| `401` | Missing or invalid authentication |
| `404` | Account missing or not owned by the caller |
| `409` | Insufficient funds, duplicate account, idempotency conflict or exhausted version retries |

## Correctness

| Feature | Implementation |
| --- | --- |
| Atomic transfers | Both balance updates commit together or roll back together |
| Overdraft protection | Available-funds checks and a database constraint prevent negative balances |
| Optimistic locking | Conditional version updates prevent lost updates, with bounded retries and random jitter |
| Idempotent payments | User-scoped keys and saved responses prevent duplicate money movement |
| Concurrent transfers | Tests use independent PostgreSQL connections and verify total funds are conserved |
| Restart persistence | Accounts and payment operations live in a named PostgreSQL volume |

Send an **`Idempotency-Key`** header with a deposit or transfer. Reuse the same key
when retrying the same payment; use a fresh key for a separate payment.

The same key and payload replay the original response. A changed payload returns
`409`. The key record and balance changes commit in the same transaction.
`Idempotency-Replayed: true` identifies a saved response.

## Verification

> **64 tests passed against PostgreSQL.** Black and migration checks also passed.

| Live API check | Verified result |
| --- | --- |
| Signup and login | Zero-balance wallet created; access and refresh tokens verified |
| Create two accounts and deposit `10.00` | Accounts created and deposit applied |
| Transfer `3.00` | Sender `7.00`, recipient `3.00` |
| Attempt an `8.00` overdraft | Refused with `409`; balances unchanged |
| Restart PostgreSQL and Django | Balances remain `7.00` and `3.00` |
| Replay payment keys after restart | Saved responses returned; no additional money moved |

The suite also covers atomic user-and-wallet signup, password hashing, login,
directory response privacy, ownership,
invalid inputs, stale versions,
transaction rollback, simultaneous spending and opposite-direction transfers.

## Project layout

```text
wallet/
|-- accounts/
|   |-- models.py          # Accounts and payment operations
|   |-- serializers.py     # Signup, deposit and transfer validation
|   |-- views.py           # HTTP endpoints and authentication
|   |-- services/          # Wallet operations and payment replay
|   |-- tests/             # API, authorization, concurrency and migration tests
|   `-- constant.py        # Shared limits and retry settings
|-- wallet/                # Django configuration and root URLs
|-- compose.yaml           # Application and PostgreSQL services
`-- requirements.txt
```

## Configuration

Set `DJANGO_SECRET_KEY` in an untracked `.env` file to keep JWT signatures stable
across web-service restarts. Without it, sign in again after a restart. Database
contents persist either way.

Compose's database credentials are local development defaults. Stopping the
services with `docker compose down` retains the named database volume.

## Next improvement

Add an immutable double-entry transaction ledger so every movement has an
auditable history and stored balances can be independently reconciled.

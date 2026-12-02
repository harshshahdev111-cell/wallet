# Wallet API - Postman collection

1. Start the API from the repository root:

   ```sh
   docker compose up --build
   ```

2. In Postman, select **Import** and choose `Wallet.postman_collection.json`.
3. Select **No environment**. The collection's `base_url` defaults to `http://127.0.0.1:8000/api`.
4. Open **Wallet API - Complete Flow**, choose **Run collection**, select all 21 requests in their numbered order, and run **one iteration**.

The first request generates fresh usernames, strong passwords and idempotency keys.
Signup captures each user's wallet UUID and JWT tokens automatically. No existing
user credentials or manual token copying are required.

The run covers signup, login, refresh, account discovery, deposits, transfers,
duplicate payment replay, overdraft refusal, ownership checks and invalid inputs.
Expected final balances are **sender 7.00** and **recipient 3.00**, totaling **10.00**.

Some requests deliberately expect `400`, `401`, `404` or `409`. Those are successful
test cases when their assertions pass. The run creates two test users and wallets
and leaves them in your local database.

For manual testing, send requests from the top in order. Sending the first signup
again starts a fresh run and resets the collection's captured variables.

Passwords and tokens are generated only at runtime. Clear those collection
variables before sharing an export after running it. The supplied JSON contains
no saved credentials.

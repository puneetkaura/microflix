# /// script
# requires-python = ">=3.10"
# dependencies = ["stripe==17.1.0", "python-dotenv==1.2.4"]
# ///
"""Verify the Stripe sandbox credential with a read-only account lookup."""

import os
import sys
from pathlib import Path

import stripe
from dotenv import load_dotenv


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent / ".env", interpolate=False)
    key = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if not key:
        print("Set STRIPE_SECRET_KEY in the local .env file.", file=sys.stderr)
        return 2
    if not key.startswith(("rk_test_", "sk_test_")):
        print("Use a Stripe sandbox secret key for this check.", file=sys.stderr)
        return 2

    client = stripe.StripeClient(key, max_network_retries=1)
    try:
        account = client.v1.accounts.retrieve_current()
    except stripe.AuthenticationError:
        print("Stripe rejected the credential. Check the sandbox key.", file=sys.stderr)
        return 1
    except stripe.PermissionError:
        print("The key lacks permission to retrieve the account.", file=sys.stderr)
        return 1
    except stripe.StripeError as error:
        print(f"Account lookup failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    print(f"Connected to Stripe sandbox account {account.id}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

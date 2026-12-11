# Microflix video and billing schema

Proposed PostgreSQL design for Django. One account can watch, upload, and eventually earn money. Launch with one admin-uploaded Mux asset, USD prepaid balances, a $10 or $15 sandbox top-up, and a price of $0.01 per watched second. No subscription is necessary.

## Accounts, videos and prices

| Table | Main fields and constraints |
| --- | --- |
| Existing `users.User` | Keep the Django primary key, display name, and verified email identity through allauth. For email-only login, resolve duplicate emails before enforcing case-insensitive uniqueness. A viewer can edit their name and optional avatar. |
| `video` | UUID primary key, `owner_id → User` (who owns the content), `uploaded_by_id → User` (who submitted it), title, description, publication status, created/published timestamps. An admin can upload on behalf of another owner. Archive titles with watch history. |
| `video_asset` | UUID, `video_id`, unique Mux upload ID and asset ID when present, unique signed playback ID, processing status, duration in milliseconds, active flag. One active asset per video. Link the existing ready asset by Mux asset ID, even when its upload ID is unavailable. |
| `video_rate` | UUID, `video_id`, `effective_from`, integer USD cents per second greater than zero, immutable Metronome pricing key. Unique on video and effective time. The latest effective version applies to a new session. The first rate is **1**. |

Django staff permissions control upload and publish at launch. Grant an uploader permission later, with an ownership check on edits. Independently track Mux processing and editorial publication. Publish only with a ready asset, signed playback ID, and configured rate. Protect historical references when archiving or replacing a video. Trending can initially sort published titles by their trailing seven days of accepted watch seconds, with publication time as a tie-breaker.

## Prepayment and viewing

| Table | Main fields and constraints |
| --- | --- |
| `billing_account` | UUID, `user_id`, environment, currency, unique Stripe customer ID, unique Metronome customer and contract IDs within that environment. Unique on user and environment. Provision when a viewer starts billing. |
| `top_up` | UUID, `account_id`, USD amount in integer cents, state, unique Stripe Checkout Session ID, PaymentIntent ID, Metronome prepaid commit ID and timestamps. Store a $10 top-up as **1000** cents and a $15 top-up as **1500** cents. Use the top-up UUID as the external idempotency reference. |
| `playback_session` | UUID, `account_id`, `asset_id`, `rate_id`, started/ended times, lease expiry, reserved cents. Require asset and rate to belong to the same video. Pin both when playback starts. |
| `watch_interval` | UUID, `session_id`, sequence number, covered playback interval, accepted whole seconds, charge in cents, accepted timestamp. Unique on session and sequence. Store the accepted amount so the bill can be reproduced. |
| `wallet_entry` | UUID, `account_id`, signed integer cents, kind, event time and source reference. A confirmed top-up has one positive entry and an accepted paid interval has one negative entry. Use unique source FKs for each kind. A reversal references the original and a unique provider adjustment ID. Entries are append-only. |
| `webhook_receipt` and `billing_outbox` | Deduplicate incoming events by provider, environment and external event ID. Persist outgoing credit or usage operations in the same transaction as their source row. Track stable event ID, attempts, last error and acknowledgement. A PostgreSQL-backed job can retry deliveries without Redis. |

**Authority.** Stripe confirms payment. Metronome holds the prepaid contract, rates usage, and reports the billing balance. The local ledger enforces an immediate playback limit and provides an audit trail while external events settle. Publish a rate version only after its Metronome pricing key has the same unit price. Include that version on each usage event so a later price change preserves a session already in progress.

**Top-up.** Verify the Stripe webhook signature, test/live environment, customer, USD amount and paid status. Record one purchase per Checkout Session even when distinct webhook events report it. Configure one path for provisioning the Metronome prepaid commit. Release the local credit once its provisioning is acknowledged. A browser redirect alone cannot fund the account. Record refunds and chargebacks as adjustments and suspend further spending if necessary. [Stripe fulfillment](https://docs.stripe.com/checkout/fulfillment) · [Metronome prepaid purchases](https://docs.metronome.com/guides/pricing-packaging/apply-credits-and-commits/manual-payment-gated-commits)

**Playback.** Lock the viewer’s billing account before reserving a short affordable interval or posting a debit. Spendable credit is the sum of wallet entries less unexpired reservations. Reservations prevent concurrent tabs from spending the same last cent. Issue short-lived signed Mux playback access. Accept elapsed playing time bounded by the server lease and elapsed wall time, exclude pauses, buffering and seek jumps, and carry fractional seconds between heartbeats. Convert reservations to debits atomically, release unused reservations on end or expiry, and stop renewing access at zero. Signed playback and player telemetry can bound exposure, but cannot prove human attention or revoke media that is already buffered. [Mux signed playback](https://www.mux.com/docs/guides/secure-video-playback)

**Future metering.** Submit each accepted interval to Metronome with its UUID as the stable transaction ID, its quantity in seconds, customer identity, video ID and rate key. Reuse the ID on retries. Check rated usage and balance against the local ledger after processing. One 30-second interval costs 30 cents, leaving **$9.70** from a $10 top-up. Redelivery of either the payment or usage event must leave the same balance. [Metronome usage events](https://docs.metronome.com/guides/events/send-usage-events.md)

## Future creator earnings

Add these when payouts launch. Viewer funds and creator earnings have different owners and settlement rules.

| Table | Purpose |
| --- | --- |
| `creator_account` | One per creator and environment. Holds a unique Stripe Connect account ID and onboarding/payout status. A viewer’s Stripe customer ID serves payment collection. |
| `revenue_share` | Versioned terms for a video, with a beneficiary, start time and share in basis points (0–10,000). Pin terms when the session starts. Leave historical admin-only views ineligible unless a retroactive policy is explicitly adopted. |
| `creator_earning` | One accrual per accepted paid interval and beneficiary, linked to its share version. Store gross charge, exact creator share, and settlement status. Carry fractional cents until settlement. Record reversals as linked adjustments. |
| `creator_settlement` and `settlement_item` | Batch eligible earnings by creator, currency and environment. Each earning can be assigned once. Persist the Stripe transfer ID and idempotency key, and distinguish a transfer to a connected account from that account’s bank payout. |

Creator share, fee treatment, settlement delay, minimum payout, and treatment of refunded views are business decisions. Uploading a video alone creates no viewer debit or creator earning.

## One account page for viewers

* **View usage and credits** opens an authenticated Microflix page. Django resolves the signed-in user’s Metronome customer and obtains short-lived dashboard URLs for the `usage` and `commits_and_credits` views. Embed them as mobile-friendly tabs. Keep these bearer URLs out of logs and shared caches. For a title-by-title watch history, show the viewer’s own accepted intervals grouped by video. [Metronome customer dashboards](https://docs.metronome.com/api-reference/customers/get-an-embeddable-customer-dashboard.md)
* **Manage billing** creates a short-lived Stripe Customer Portal session for the signed-in user’s Stripe customer. Use it for payment methods and available Stripe invoices. A one-time Checkout payment produces an invoice only if invoice creation is configured. [Stripe Customer Portal](https://docs.stripe.com/customer-management/integrate-customer-portal) · [Checkout invoices](https://docs.stripe.com/payments/checkout/receipts)
* **Add $10** or **Add $15** starts a one-time Stripe Checkout Session. Scope both provider customer IDs server-side to the current account and environment. Never accept a customer ID supplied by the browser as authorization.

## Verification before launch

Exercise duplicate Stripe webhooks, duplicate and reordered watch reports, two tabs competing for a final cent, interrupted playback, a price change mid-session, and a delayed Metronome acknowledgement. Confirm that one viewer cannot open another viewer’s usage or billing portal. Check an actual sandbox top-up, 30 seconds of rated usage and the resulting $9.70 balance in both systems before enabling paid playback.

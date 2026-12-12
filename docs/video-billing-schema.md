# Microflix video and billing schema

Proposed PostgreSQL design for Django. One account can watch, upload, and eventually earn money. Each film has a per-second USD rate. A rate of zero means the film is free. No subscription is necessary.

## Accounts, videos and prices

| Table | Main fields and constraints |
| --- | --- |
| Existing `users.User` | Keep the Django primary key, display name, and verified email identity through allauth. For email-only login, resolve duplicate emails before enforcing case-insensitive uniqueness. A viewer can edit their name and optional avatar. |
| `video` | UUID primary key, `owner_id → User` (who owns the content), `uploaded_by_id → User` (who submitted it), title, description, publication status, created/published timestamps. An admin can upload on behalf of another owner. Archive titles with watch history. |
| `video_asset` | UUID, `video_id`, unique Mux upload ID and asset ID when present, unique signed playback ID, processing status, duration in milliseconds, active flag. One active asset per video. Link the existing ready asset by Mux asset ID, even when its upload ID is unavailable. |
| `video_rate` | UUID, `video_id`, `effective_from`, nonnegative integer USD cents per second, immutable Metronome pricing key. Unique on video and effective time. The latest effective version applies to a new session. The first rate is **1**. |

Django staff permissions control upload and publish at launch. Grant an uploader permission later, with an ownership check on edits. Independently track Mux processing and editorial publication. Publish only with a ready asset, signed playback ID, and configured rate. Protect historical references when archiving or replacing a video. Trending can initially sort published titles by their trailing seven days of accepted watch seconds, with publication time as a tie-breaker.

## Viewing usage

Django owns each viewing session through a direct foreign key to the signed-in viewer. The session records the film, its rate at playback start, accepted milliseconds, billable milliseconds and the accrued cost in cents. Duplicate cumulative reports do not increase usage. Free films record watched time at zero cost. Closing the player shows the session receipt.

## Proposed postpaid collection

Send accepted usage to Metronome with stable transaction IDs. Link each billing customer to a Stripe sandbox customer with a saved payment method. Collect accrued usage at the configured threshold and mark a payment as paid only after provider confirmation.

## Future creator earnings

Add these when payouts launch. Viewer funds and creator earnings have different owners and settlement rules.

| Table | Purpose |
| --- | --- |
| `creator_account` | One per creator and environment. Holds a unique Stripe Connect account ID and onboarding/payout status. A viewer’s Stripe customer ID serves payment collection. |
| `revenue_share` | Versioned terms for a video, with a beneficiary, start time and share in basis points (0–10,000). Pin terms when the session starts. Leave historical admin-only views ineligible unless a retroactive policy is explicitly adopted. |
| `creator_earning` | One accrual per accepted paid interval and beneficiary, linked to its share version. Store gross charge, exact creator share, and settlement status. Carry fractional cents until settlement. Record reversals as linked adjustments. |
| `creator_settlement` and `settlement_item` | Batch eligible earnings by creator, currency and environment. Each earning can be assigned once. Persist the Stripe transfer ID and idempotency key, and distinguish a transfer to a connected account from that account’s bank payout. |

Creator share, fee treatment, settlement delay, minimum payout, and treatment of refunded views are business decisions. Uploading a video alone creates no viewer debit or creator earning.

## Planned customer billing access

Use a customer-scoped Metronome usage dashboard for viewing details and a Stripe customer portal session for managing payment methods. Preserve provider event IDs so retries cannot duplicate a charge or email.

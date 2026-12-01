# EDUstacked report-card credits and billing

Module 10 adds one-time report-card credit purchases. It does not add subscriptions.

## Credit policy

- One credit is consumed on the first successful finalization for a unique school, student, session, and term.
- Drafts, review, approval, preview, download, and reprint are free. Correction revisions stay within the existing billable period and consume no additional credit. A new term/session is a new period.
- Finalization, the unique billable-period record, cached balance update, and immutable ledger debit run in one database transaction. PostgreSQL row locks on the school serialize balance changes; database uniqueness constraints guard duplicate billing periods and ledger references.
- Failed finalization writes no debit. Insufficient credits leaves an approved card available for later publication.
- A data migration grandfathered each existing finalized student/session/term as `legacy_waived=true`, without retroactive debit or balance changes.

## Credit prices and first-school offer

- The platform owner maintains the standard volume tiers and full-session discount in **Platform administration → Report-card credit pricing**. The billing page asks the server for a current quote and displays the amount before checkout; older fixed package prices are not the active pricing policy.
- A school can buy credits for one term or all three terms in an academic session. Full-session savings apply only when configured and when the purchase covers the session's active-student requirement.
- The grandfathered rate is ₦100 per credit for the first successful termly purchase only. It is limited to two school approvals, and each approved school must have no more than 100 active students. The benefit cannot be used for a full-session purchase, cannot stack with volume/session savings, and is consumed only after provider verification succeeds. A pending checkout reserves the benefit; failed or abandoned checkout does not consume it.
- The platform owner must verify the school and its active-student count before using one of the two grandfathered approvals. Existing and future school payments use the standard rates after the one-term benefit is consumed.

## Packages and provider setup

Prices are stored in kobo. Legacy package rows are retained for old clients and payment history; their descriptions no longer publish a fixed rate. New checkout uses server-side volume tiers, with the quote saved onto the payment before the provider checkout begins.

Set `PAYSTACK_SECRET_KEY` in `backend/.env` or the deployment secret manager. Keep it server-side. The API initializes checkout in NGN kobo with an internal unique reference, then redirects to the returned Paystack authorization URL. A browser callback alone never grants credits. Callback verification and signed webhook events converge on the same idempotent fulfillment service.

Configure the public HTTPS webhook in Paystack's test/live dashboard:

```text
https://<api-host>/api/v1/billing/paystack/webhook/
```

The endpoint validates `x-paystack-signature` as HMAC-SHA512 over the raw body. Paystack's official docs cover [transaction initialization](https://paystack.com/docs/api/transaction/), [server-side verification](https://paystack.com/docs/payments/verify-payments/), and [webhook verification](https://paystack.com/docs/payments/webhooks/). Configure `FRONTEND_BASE_URL` to the HTTPS frontend origin. The callback route is `/app/billing?reference=<reference>`.

## APIs

School APIs use authentication and the selected authorized school in `X-School-ID`. School admins and accountants may view billing and purchase credits. Teachers, school managers, receptionists, and legacy members have no billing access. Platform manual adjustments and reconciliation issue resolution require a Django superuser.

| Endpoint | Purpose |
| --- | --- |
| `GET billing/credits/` | Own school's balance and credit rule |
| `GET billing/public-pricing/` | Public live volume tiers for the welcome page |
| `GET billing/pricing/` / `POST billing/pricing/` | Read pricing and request a server-calculated quote |
| `GET billing/packages/` | Active legacy packages, with current server pricing |
| `POST billing/purchases/` | Initialize checkout using a credit quantity and term/session scope |
| `GET billing/payments/` | Paginated own-school payment history |
| `GET/POST billing/payments/{reference}/` | Read status / verify a pending payment with Paystack |
| `GET billing/transactions/` | Paginated append-only credit ledger |
| `GET billing/report-card-records/` | Paginated charged and grandfathered periods |
| `POST billing/paystack/webhook/` | Public signed Paystack event receiver |
| `GET/PATCH platform/billing/pricing/` | Superuser-managed volume tiers and full-session discount |
| `POST platform/billing/pricing/eligibility/` | Audit a school-specific rate approval; grandfathered approvals enforce the two-school and 100-student limits |
| `POST platform/billing/adjustments/` | Superuser adjustment with signed amount, reason, and unique reference |
| `GET platform/billing/issues/` | Open reversal/mismatch review issues |
| `POST platform/billing/issues/{id}/resolve/` | Superuser resolution note; does not change a balance |

Payment serializers omit provider payloads and access secrets. Ledger rows are not editable/deletable through model or admin interfaces. Cached balances update in the same transaction as each ledger movement.

## Failures, reversals, and reconciliation

Pending, failed, and abandoned payments grant no credits. Unique internal references and ledger constraints make duplicate webhooks and verification retries idempotent. A processed refund marks the payment reversed; refund and dispute notifications create reconciliation issues. Credits are not automatically removed: no refund/chargeback business policy is approved, and credits may already have been spent. A platform superuser reviews provider evidence and the balance, records any approved adjustment through the audited adjustment API, and adds a resolution note. Never delete ledger history or directly edit the cached balance.

## Local development and verification

1. Copy `backend/.env.example` to `backend/.env`; add a Paystack test secret only when testing checkout.
2. Create active package rows in Django Admin.
3. Apply migrations without resetting data: `.venv\Scripts\python.exe backend\manage.py migrate`.
4. Run mocked tests: `.venv\Scripts\python.exe backend\manage.py test apps.billing.tests`, then run the full Module 1–10 regression suite.

Tests mock provider requests and never make charges. Real checkout/webhook verification needs valid test credentials and a publicly reachable HTTPS webhook. Local development uses SQLite. PostgreSQL row locking and uniqueness provide production serialization; PostgreSQL concurrency has not been exercised in this local environment.

# stripe_lookup_customer: overview

> **A read-only LangChain `@tool` that finds a customer by email in every ZIM Stripe account and returns their subscriptions, payments and invoices as masked JSON, each with a Stripe dashboard link.** It's the second evidence-gathering tool for the `zim_incident` workflow, after `cognito_lookup_user`.

Code: [`stripe_lookup_customer.py`](stripe_lookup_customer.py). Tests: [`tests/zim/unit/stripe_lookup_customer/`](../../../../tests/zim/unit/stripe_lookup_customer/). Keep this file in step with both.

## What it does

`stripe_lookup_customer(email: str, account: str | None = None) -> str`

- **`account=None` (or `""`) searches every configured Stripe account.** Each ZIM app is a separate Stripe account (not Connect), with its own key. A name searches just that one.
- **For each account,** it runs these calls, all `list`/`search` and all read-only:

| Step | Stripe call | Limit |
| --- | --- | --- |
| Find the customer (exact case) | `customers.list(email=...)` | 10 |
| Find the customer (any case) | `customers.search(query="email:'...'")`, merged and de-duplicated | 10 |
| Per customer: subscriptions | `subscriptions.list(customer, status="all")` (no expand) | 5 |
| Product names | one `products.list(ids=[...])` | as many as the subscriptions need |
| Payments | `charges.list(customer)` | 10 |
| Refunds, only if `amount_refunded` | `refunds.list(charge)` | 5 |
| Disputes, only if `disputed` | `disputes.list(charge)` | 5 |
| Invoices | `invoices.list(customer)` | 10 |

- Stripe's `list` email filter is **case-sensitive**, so `search` fills the gap. Search can lag about a minute for brand-new customers. If an account has no search, the `list` result still stands.
- **Product names are fetched separately.** Expanding `data.items.data.price.product` is 5 levels deep, and Stripe allows only 4.
- **Returns a JSON list with one entry per account:** `{account, account_id, customers: [...]}`, plus `warnings` or `error` when needed. Each customer has:
  - `customer`: `id`, masked `email`, `created`, `delinquent`, `currency`, `link`
  - `subscriptions`: `status`, `product`, `amount`, `currency`, `interval`, the current period, `cancel_at_period_end`, `canceled_at`, `latest_invoice`, `link`. Only the first item is read.
  - `charges`: `status`, `failure_code`/`failure_message`, `refunded`, `amount_refunded`, `disputed`, `link`, plus any `refunds` and `disputes`
  - `invoices`: `number`, `status`, `amount_due`/`amount_paid`, `attempt_count`, `link`
- **Amounts are in the smallest currency unit** (pence), and dates are ISO UTC.
- **Links:** `https://dashboard.stripe.com/{acct_id}/[test/]{customers|subscriptions|payments|invoices|disputes}/{id}`. They need a Stripe login, so they're safe to keep in traces.
- **The logic lives in `find_stripe_evidence(email, account=None) -> list[dict]`**, which raises `StripeNotConfiguredError` (no accounts) or `UnknownStripeAccountError`. The `@tool` wraps it.
- **The tool never raises.** It returns text instead:
  - `No Stripe customer for j***@domain in account(s): ...` (every account was empty, with no warnings)
  - `Error: Stripe not configured ...`, `Error: unknown Stripe account '<x>'. Configured: ...`, `Error: email is required`
  - `Error: <ExceptionType>: <message>`

### Per-account errors (one bad account never hides the others)

| `error` / `warnings` | Meaning |
| --- | --- |
| `not configured: add STRIPE_API_KEY_<NAME> to the 1Password item` | The account is in `STRIPE_ACCOUNTS` but has no key |
| `invalid or revoked key for <name>` | 401: the key was rolled or deleted |
| `missing Stripe permission for customers` | 403 on the customer lookup: that account can't be checked |
| warning `missing Stripe permission for <resource>` | 403 on one resource: that part is skipped and the rest is still returned |
| `rate limited by Stripe after retries` | 429 after 2 SDK retries with backoff (the key shares live rate limits) |
| `resource_missing: ... different Stripe account` | Usually the wrong account, not a deleted object |
| `<StripeErrorType>: <message>` (e.g. `APIConnectionError`, `APIError`) | A network blip or a Stripe 5xx for that account only |

If an error happens part-way through, the customers already gathered are kept next to the `error`.

## Config (`app/core/config.py` → `settings`, from 1Password via `./run.sh`)

| Setting | Example | Use |
| --- | --- | --- |
| `STRIPE_ACCOUNTS` | `{"app-one":"acct_...","app-two":"acct_..."}` | Account name → `acct_` ID (JSON). Builds the dashboard links |
| `STRIPE_API_KEY_<NAME>` | `rk_live_...` | One restricted key per account. `<NAME>` is the account name in upper case with `-` → `_` (`stripe_key_name()`) |

- `settings.stripe_api_key(name)` reads `STRIPE_API_KEY_<NAME>` when it's called. Because the names are dynamic, `config.py` is the one place allowed to read `os.environ` here.
- **To add an account:** create a restricted key in that Stripe account, add a `STRIPE_API_KEY_<NAME>` field to the 1Password item, add the name → `acct_` entry to `STRIPE_ACCOUNTS`, then restart `./run.sh`. For Docker, also add the variable to `docker-compose.yml`.
- A new `StripeClient(key, max_network_retries=2)` is created per account on every call.

## Safety: read-only and minimised

1. **Code:** only `list` and `search` calls. There's no generic Stripe passthrough, and the tests' fake client has no write methods.
2. **Stripe:** each key is restricted to **Read** on Customers, Subscriptions, Charges and Refunds, Payment Intents, Disputes, Invoices, Products and Prices, and **None** on everything else. A write gets `PermissionError`.
3. **Minimised output:** emails are masked (`j***@domain`). Names, phones, addresses, card details, billing details, dispute evidence and the public `hosted_invoice_url`/`invoice_pdf` links are dropped.

- **Secrets:** the keys are only in 1Password (`Employee/Incident-Trawlers`) and in the process environment under `./run.sh`. Never put them in `.env`, code or docs. Live data is for ZIM staff only.
- **Not in `TOOLS`.** Workflows opt in explicitly, so `default` can't see Stripe.
- **One key per account.** A key never works across accounts, and the `Stripe-Account` header is never used.

## Where it's used

- `app/core/langgraph/tools/__init__.py`: exported, but not in `TOOLS`.
- `app/workflows/zim_incident.py`: `tools=[cognito_lookup_user, stripe_lookup_customer, apm_service_health, apm_errors, apm_error_detail, apm_endpoints]` (no file or shell tools). Its `system_prompt` has step 3 (call this with the user's email), a diagnosis table (no customer, `past_due`/`unpaid`/`incomplete`, failed-charge `failure_code`, open invoice with `attempt_count>0`, refunded, disputed, `delinquent`, `cancel_at_period_end`), and the per-account error meanings above. Change those if the output fields change.
- No direct HTTP route yet. It's only called through a workflow run.

## Depends on

- `stripe>=12` (pyproject; StripeClient `v1` API), `langchain_core.tools.tool` and `app.core.config.settings`/`stripe_key_name`.
- The SDK returns `StripeObject`s, which have no `.get`, so `_list` converts them with `.to_dict()`.

## How to check it

- **Unit:** `tests/zim/unit/stripe_lookup_customer/`. **Integration** (real service, read-only, staff only): `tests/zim/integration/stripe_lookup_customer/`, run with `./integration_test.sh -k stripe`.

```bash
./test.sh -k stripe        # offline unit tests: fake StripeClient, fake PII from 1Password (Incident-Trawlers-TestData)
```

```bash
./run.sh -- uv run python -c "from app.core.langgraph.tools import stripe_lookup_customer as t; print(t.invoke({'email':'<email>'}))"
```

```bash
curl -X POST localhost:8000/api/v1/workflows/zim_incident/runs -H 'Content-Type: application/json' \
  -d '{"prompt":"Why can'\''t <email> log in?"}'
```

- An unknown email gives `No Stripe customer ...`.
- Run without `./run.sh` and you get `Error: Stripe not configured ...`.
- A missing key gives a per-account `not configured` entry.

## Ideas, not built

- **Incomplete payments:** PaymentIntents that never created a charge are invisible. Add `payment_intents.list` with `status` and `last_payment_error`.
- **Truncation flag:** results silently stop at 10. Return `has_more`, and tell Claude about it.
- **All subscription items,** not just the first.
- **Tokenisation** in place of masking, so Claude can still search by the real email without seeing it.
- A direct `find-stripe-customer` route, like Cognito's `find-user`.

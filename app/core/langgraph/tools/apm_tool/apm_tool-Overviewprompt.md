# apm_tool: overview

> **Four read-only LangChain `@tool`s that read ZIM's production Elastic APM (Kibana 8.15) for `zim-api`, `zim-provider-connector` and `zim-timeseries`, and return masked JSON with Kibana links as evidence.** They're the third set of evidence for the `zim_incident` workflow, after `cognito_lookup_user` and `stripe_lookup_customer`.

Code:
- the tools in this folder: [`apm_service_health.py`](apm_service_health.py), [`apm_errors.py`](apm_errors.py), [`apm_error_detail.py`](apm_error_detail.py), [`apm_endpoints.py`](apm_endpoints.py)
- the shared client: [`app/services/kibana_apm.py`](../../../../services/kibana_apm.py)

Tests:
- unit: [`tests/zim/unit/apm_*/`](../../../../../tests/zim/unit/) and [`tests/zim/unit/kibana_apm/`](../../../../../tests/zim/unit/kibana_apm/)
- integration: [`tests/zim/integration/apm_*/`](../../../../../tests/zim/integration/) and [`tests/zim/integration/scenarios/`](../../../../../tests/zim/integration/scenarios/)

Keep this file in step with all of them.

## What they do

All four take a window: the last `minutes` before `end` (ISO 8601 UTC, default now; up to 14 days). They always read the prod environment only (`KIBANA_APM_ENVIRONMENT`, `prod`).

| Tool | Answers | Returns |
| --- | --- | --- |
| `apm_service_health(minutes=15, compare="1d", end=None)` | "Is the backend down?" | Per service: throughput/min, avg latency (ms) and failure rate (%) now, and the same window `compare` earlier (`1d`, `1w` or none). For `zim-provider-connector` and `zim-timeseries` it also gives **`background_now` / `background_<compare>_earlier`**: queue-handler throughput (`cli` / `custom`) and how many handlers ran. Their `now` is HTTP only (mostly health checks), so judge them by the background numbers, where a big drop means a stalled queue. Each service has an overview link with the comparison. |
| `apm_errors(service=None, minutes=60, user_sub=None, end=None)` | "What's failing?" / "What failed for this user?" | **Without `user_sub`:** error groups per service (all 3 by default), most frequent first, max 15: `group_id`, `type`, masked `message`, `culprit` (where in the code), `handled`, `occurrences`, `last_seen`, link. One service failing doesn't hide the others. **With `user_sub`** (zim-api only): `activity` (all of that user's requests and routes; 0 means they didn't reach the API), then `failed_requests` per route and status, most serious first: **5xx, 401, 403, other 4xx, 404**, plus `status_meanings`. |
| `apm_error_detail(service, group_id, minutes=1440, end=None)` | "Where in the code?" | The latest sample of one group: `type`, masked `message`, `handled`, `culprit`, `occurrences_in_window`, **app stack frames** (file, line, function, a few code lines if the agent sent them, at most 15; library frames are only used if there are no app frames), `request` (transaction, method, path without query, status), `user_sub` (only if it's a Cognito sub), `trace_id`, links to the error group and the full trace. |
| `apm_endpoints(service, minutes=60, sort="latency", user_sub=None, end=None, transaction_type="request")` | "What's slow?" | Endpoints (transaction groups) worst first by `latency` (p95), `failure_rate` or `throughput`, max 15: `p95_latency_ms`, `failure_rate_pct`, `throughput_per_min`, link. `transaction_type`: `request` (HTTP), **`cli`** (zim-provider-connector's queue handlers and crons), **`custom`** (zim-timeseries' queue consumers), `messaging` or `scheduled`. `user_sub` works for zim-api only. |

- **Why `user_sub` goes through requests:** zim-api records the user only on the request, as `user.name` = Cognito sub, set by `apm.setUserContext` in `rbac.guard.ts`. Error records never carry it, so a user's problems are found through their failed requests.
  - A **401 with a user** passed JWT validation, so it means zim-api refused the account itself: blocked as FRAUDULENT (it does this after some card declines) or missing from its database. Check Stripe declines next.
  - A 404 on `/notifications/tokens` is normal.
- **Counts are estimates.** Per-user counts are Kibana's per-minute rate × minutes. Error `occurrences` are captures, not requests: zim-api's `TraceSpan` decorator captures some errors twice.
- **APM counts only 5xx as failures.** 401/403/404 show 0% `failure_rate`. Queue handlers often record no failures at all: zim-provider-connector overwrites `failure` with `success`, and zim-timeseries never sets an outcome. So always check `apm_errors` as well as failure rates.
- **Every link** uses absolute `rangeFrom`/`rangeTo`, so it shows the same window later. Opening one needs a Kibana login. The link builders are in `kibana_apm.py`: `service_link`, `errors_link`, `error_group_link`, `transaction_link`, `trace_link`.
- **The logic lives in plain functions** (`service_health`, `find_errors`, `error_detail`, `find_endpoints`) that raise `KibanaNotConfiguredError` or `KibanaError`. Each `@tool` wraps one.
- **The tools never raise.** They return text instead:
  - `Error: Kibana isn't configured (...)`
  - `Error: unknown APM service '<x>'. Tracked: ...`
  - `Error: user_sub must be a Cognito sub (UUID) ...`
  - `Error: user_sub only works for zim-api ...`
  - `Error: compare must be ...` / `sort must be ...` / `transaction_type must be ...` / `minutes must be ...` / `end must be an ISO 8601 time ...`
  - `Error: <ExceptionType>: <message>`
- **Partial failures are kept.** If the comparison window fails, the current window is still returned (`"comparison window failed: ..."`). If one status query fails for a user, the rows already found are kept (`{"status": "403", "error": ...}`).

### Kibana errors (from `_http_get`)

| Message | Meaning |
| --- | --- |
| `Kibana login refused (401)` | Wrong nginx login (`KIBANA_BASIC_*`) or a bad key |
| `missing APM read permission (403)` | The login or key lacks `feature_apm.read` or index read |
| `Kibana's internal APM API changed or rejected the request (400/404 on <path>)` | Kibana was upgraded, or a parameter is no longer accepted: update `PATHS` / params |
| `Kibana timed out` / `couldn't reach Kibana (<type>)` | Network problem |

## Shared client (`app/services/kibana_apm.py`)

- **`PATHS`:** the allow-list of internal APM paths, **GET only**. Path parts are URL-encoded, so a value can't change the path.

| Name | Path |
| --- | --- |
| `environments` | `/internal/apm/environments` |
| `services` | `/internal/apm/services` (with `probability=1`; uses rolled-up metrics) |
| `error_groups` | `/internal/apm/services/{service}/errors/groups/main_statistics` |
| `error_samples` / `error_sample` | `.../errors/{group_id}/samples`, then `.../errors/{group_id}/error/{error_id}` (8.9+) |
| `error_group_legacy` | `.../errors/{group_id}` (older Kibana; fallback when the samples path "changed") |
| `transaction_groups` | `/internal/apm/services/{service}/transactions/groups/main_statistics` (uses **raw events**: `documentType=transactionEvent`; rolled-up metrics return 0 groups on ZIM's cluster; rejects `probability`) |
| `transaction_samples` / `transaction` | sample request ids, then one request (`/internal/apm/transactions/{id}`, which rejects `environment`/`kuery`). Used by the integration tests to discover users. |

- **`time_params`** always sends `environment=prod`.
- **`check_service`** allows only `KIBANA_APM_SERVICES`.
- **`user_kuery`** accepts only a UUID (`\Z`-anchored), so a value can't inject KQL.
- **`mask_text`** runs on every free-text field (messages, culprits, routes, paths, frame code and functions):
  - emails, including URL-encoded ones, become `j***@domain`
  - JWTs, `Bearer`/`ApiKey`/`Basic` credentials, `sk_`/`rk_`/`pk_`/`whsec_` keys and long mixed tokens become `[redacted]`
  - ICCIDs and other 12+ digit ids become `…1234`
  - phone numbers become `[phone]`
  - query strings and `#fragments` are dropped
- **No sensitive request data, ever:** request bodies, headers, cookies, `url.full`, frame variables, and any user field other than a Cognito sub are never returned. A `transaction_link` whose route holds personal data (e.g. an ICCID) is `None`, so the masked text can't leak back through the URL.
- **Auth:** ZIM's Kibana sits behind **nginx basic auth** (the browser pop-up). That uses the same `Authorization` header as an API key, so `KIBANA_BASIC_USER`/`PASSWORD`, when set, replace `KIBANA_API_KEY`. Every request also sends `x-elastic-internal-origin: Kibana`.

## Config (`app/core/config.py` → `settings`, from 1Password via `./run.sh`)

| Setting | Example | Use |
| --- | --- | --- |
| `KIBANA_URL` | `https://<kibana-host>` | Kibana base URL. It's an internal host, so it lives in 1Password only |
| `KIBANA_BASIC_USER` / `KIBANA_BASIC_PASSWORD` | `<user>` / `<password>` | The nginx login. Replaces the key when set. Use a read-only user, not `elastic` (superuser) |
| `KIBANA_API_KEY` | encoded Elastic API key | `feature_apm.read` plus read on `traces-apm*`, `logs-apm*`, `metrics-apm*`, `apm-*`. Only used once nginx lets `ApiKey` requests through |
| `KIBANA_APM_ENVIRONMENT` | `prod` | The only environment read |
| `KIBANA_APM_SERVICES` | `["zim-api","zim-provider-connector","zim-timeseries"]` | The only services allowed (JSON) |

## Safety: read-only, prod-only, minimised

1. **Code:** GET only, to the `PATHS` allow-list. The unit tests' fake Kibana fails on any path a test didn't expect.
2. **Credentials:** a read-only login or key. With `elastic` (superuser), only layer 1 keeps the tools read-only, so replace it with a read-only user.
3. **Output:** everything goes through `mask_text`, and only allow-listed fields are returned.

- **Secrets:** only in 1Password (`Employee/Incident-Trawlers`) and in the process environment under `./run.sh`. APM data is prod data for ZIM staff only.
- **Not in `TOOLS`.** Workflows opt in explicitly, so `default` can't see APM.
- **The internal API isn't versioned for us.** After a Kibana upgrade, run the integration tests. A 400/404 points at the path or parameter that moved.

## Where it's used

- `app/core/langgraph/tools/apm_tool/__init__.py` exports the four. `app/core/langgraph/tools/__init__.py` re-exports them, not in `TOOLS`.
- `app/workflows/zim_incident.py`: `tools=[cognito_lookup_user, stripe_lookup_customer, apm_service_health, apm_errors, apm_error_detail, apm_endpoints]`. Its `system_prompt` covers:
  - step 4: `apm_errors(user_sub=<Cognito sub>)`, then `apm_error_detail` for a 5xx
  - the APM table: 401 means refused or blocked (check Stripe declines), 403 means no role, only 404s means usually harmless, `activity` 0 means they never reached the API, slow endpoints, timeseries "User is null", Bondio 410
  - the warning that failure rates ignore 4xx and queue handlers, and the `background_*` hint

  Change those if the output fields change.

## Depends on

- `httpx` (the HTTP client), `langchain_core.tools.tool` and `app.core.config.settings`.
- Kibana **8.15.1**'s internal APM API, as found by live research on 2026-11-29.

## How to check it

```bash
./test.sh -k "apm or kibana"        # offline unit tests: fake Kibana, fake PII from 1Password
./integration_test.sh -k apm        # real prod Kibana (read-only, staff only): one issue per tool + the scenarios
```

```bash
./run.sh -- uv run python -c "from app.core.langgraph.tools import apm_service_health as t; print(t.invoke({}))"
```

- **Unit:** `tests/zim/unit/apm_service_health/`, `apm_errors/`, `apm_error_detail/`, `apm_endpoints/`, and `kibana_apm/` (`mask_text`, the helpers). The fake is `tests/zim/unit/apm_fakes.py` (`kibana_setup`).
- **Integration:** one made-up issue per tool:
  - "Is the backend down?"
  - "Usage frozen on my old Bondio eSIM"
  - "Notifications won't turn on: where in the code?"
  - "Plans screen slow, Bondio import broken"

  Plus 7 cross-tool prod scenarios in `tests/zim/integration/scenarios/`. The report goes to `tests/output/` (gitignored).
- Run without `./run.sh` and you get `Error: Kibana isn't configured ...`.

## Ideas, not built

- **Trace waterfall** (`/internal/apm/traces/{id}?entryTransactionId=`): spans by name, the biggest gap, and the upstream caller across services. This is how the research found the SQS hop to zim-timeseries isn't traced.
- **Error trend** (`/errors/distribution?groupId=`, optionally `offset`): "since when", and burst vs chronic.
- **Dependencies** (`/services/{svc}/dependencies`): provider and Elasticsearch latency and error rates. This is the only way to see eSIMGo 429s and the 92% zim-api failure rate seen from zim-timeseries.
- **A per-user timeline** with status codes and app version, and KQL filters by `url.path` or `labels.iccid` for one subscription.
- **Group errors by culprit** when the message contains an id, so one root cause isn't split into many groups.
- **A read-only Kibana user** in place of `elastic`, or nginx letting `ApiKey` requests through.

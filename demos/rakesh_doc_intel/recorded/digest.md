# Hosting Incident SLA Digest — November 2026

## Documents Assessed
| File | Type | Handler |
|---|---|---|
| `contract.pdf` | Contract | contract |
| `incident.txt` | Incident report | incident |
| `invoice.docx` | Invoice | invoice |
| `outage.png` | Supporting image (unknown) | unknown |

---

## Incident Summary (`incident.txt`)
- **ID:** INC-1 | **Severity:** SEV-1
- **Vendor:** NimbusHost Ltd
- **Window:** 2026-11-18 14:02 UTC → 14:49 UTC
- **Duration:** 47 minutes (only outage this month)
- **Root cause:** Provider-caused hosting outage

## Corroborating Image (`outage.png`)
The PNG confirms the identical outage window (2026-11-18 14:02–14:49 UTC).
**Image reference: NH77120** (source: `outage.png`)
The incident and image windows overlap entirely; eligible downtime is counted once: **47 minutes**.

---

## Contract (`contract.pdf`)
- **Parties:** NimbusHost Ltd, Example Ltd
- **Effective date:** 2026-01-01
- **SLA clauses 5.1–5.3:**
  - 5.1 Uptime < 99.9% → credit 10% of managed hosting
  - 5.2 Uptime < 99.5% → credit 25% of managed hosting
  - 5.3 Support and tax excluded; only provider outages count

> ⚠️ **Incomplete contract coverage:** No end date is recorded in `contract.pdf`. A start date alone does not establish continued coverage through November 2026. Written confirmation of continued coverage should be obtained from NimbusHost Ltd before any credit claim is pursued.

---

## Invoice (`invoice.docx`)
- **Invoice:** INV-123 | **Period:** 2026-11 | **Vendor:** NimbusHost Ltd
- **Total (unchanged):** GBP 5400
  - Managed hosting: GBP 4800
  - Premium support: GBP 600 *(excluded per clause 5.3)*

---

## SLA Calculation
Eligible downtime: **47 minutes** (non-overlapping, provider-caused, `incident.txt` + `outage.png` NH77120)
Hosting fee applied: **GBP 4800** (support GBP 600 excluded per clause 5.3)
Month: November 2026 (43200 total minutes)

> **Tool result (`calculate_sla`):** "Downtime 47/43200 minutes; uptime 99.89120%; potential credit 4800 × 10% = 480.00"

- **Monthly uptime:** 99.89120% → below 99.9% threshold → clause 5.1 applies (10%)
- **Clause 5.2** (25%) does **not** apply; uptime is above 99.5%

### Provisional Credit
> ⚠️ **PROVISIONAL — pending human review.** This credit has not been approved.
> Do not reduce, withhold, or offset payment against invoice INV-123.
> Verify clause applicability and obtain written confirmation from NimbusHost Ltd.

| Item | Amount |
|---|---|
| Invoice total (unchanged) | GBP 5400 |
| Excluded support | GBP 600 |
| Eligible hosting fee | GBP 4800 |
| Credit rate (clause 5.1) | 10% |
| **Provisional credit** | **GBP 480.00** |

---

## Review Required
- **Missing contract evidence:** No end date in `contract.pdf`; coverage through 2026-11 is unconfirmed. Request written confirmation from NimbusHost Ltd and check the full signed agreement.
- Treat the GBP 480.00 figure as provisional until human review is complete.

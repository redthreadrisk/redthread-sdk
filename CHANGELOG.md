# Changelog

Both packages follow [semantic versioning](https://semver.org). Python and JavaScript are versioned and tagged
separately (`python-v*`, `js-v*`).

## 0.1.3 (Python) and 0.1.4 (JavaScript)

- Documentation only: the README now gives the current source count (1,100+). No code changes.

## 0.1.2 (Python) and 0.1.3 (JavaScript)

- New court source id `court_records`: court records from every court level, including pending cases. Paid
  accounts only; it is never searched or counted for an account without a search allowance or credits.

## 0.1.1 (Python) and 0.1.2 (JavaScript)

- Court source ids are now court_orders, court_judgments, district_courts; responses no longer carry per-source
  notes.

## 0.1.1 (JavaScript)

- First release published from GitHub Actions with npm provenance (signed build attestation). No code changes.

## 0.1.0 (Python and JavaScript)

First public release.

- `RedThread` client covering every public `/rt/v1` endpoint: search, advanced search, coverage, cases and case
  reports (PDF / XLSX), monitors and alerts, batch screening, entities, screening rules, casework, risk scoring
  and ownership graphs, transaction monitoring, AI review, adverse media and reporting.
- Locked search results (accounts without a search allowance): typed `LockedSearchResult` and an `is_locked` /
  `isLocked` helper.
- Error classes per status, including `PaymentRequiredError` (402) with an absolute `upgrade_url` /
  `upgradeUrl`, `RateLimitError` with `retry_after` / `retryAfter`, and `APIConnectionError`.
- Retries with backoff and jitter on 429, 5xx and connection errors, honouring `Retry-After`; writes are retried
  only on 429.
- `paginate` helper for list endpoints.
- https-only base URL (plain http allowed for localhost).
- Request types generated from the public OpenAPI document.

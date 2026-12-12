# redthreadrisk (Python)

The official Python client for the [RedThread](https://redthreadrisk.com) compliance API. Screen people and
companies against sanctions, enforcement, defaulter and PEP lists from 1,100+ sources, then monitor them, score
customer risk, map ownership, monitor transactions and report.

- Typed: request bodies are `TypedDict`s generated from the API's OpenAPI document; the package ships `py.typed`.
- Small: one dependency (`httpx`). Python 3.10+.
- Safe defaults: https only, retries with backoff that honour `Retry-After`, clear error classes.

Docs: [Python guide](https://redthreadrisk.com/docs/sdks/python) ·
[API reference](https://redthreadrisk.com/docs/api)

## Install

```bash
pip install redthreadrisk
```

## Quick start

```python
from redthreadrisk import RedThread, is_locked

rt = RedThread()   # reads REDTHREAD_API_KEY

res = rt.search("Invented Trading LLC", type="company", country="IN")
if is_locked(res):
    print(res["counts"])                      # {"strong": 1, "possible": 0}: unlock in the dashboard
else:
    for hit in res["results"]:
        print(hit["match"], hit["name"], hit["list"]["name"])
```

Matches are **possible matches for review**, never a finding about anyone. **strong** means 90+ on a calibrated
0-100 scale, **possible** means 80-89; weaker similarities are not returned.

## Authentication

Create a key in the RedThread dashboard and pass it as `RedThread("rt_live_...")` or set
`REDTHREAD_API_KEY`. Keys starting `rt_test_` use a sandbox with invented data and no usage: names containing
"sanction" or "sandbox" return sample matches.

Keep the key on your server. It identifies your organisation and spends your allowance, so never put it in
browser or mobile code. The API does not allow cross-origin browser calls.

`REDTHREAD_BASE_URL` (or `base_url=`) changes the endpoint. Only `https://` URLs are accepted; plain `http://` is
allowed for `localhost` only, so the key never travels in clear text.

## Locked results and paying

Accounts without a search allowance can still run a limited number of free searches. Those searches return a **locked**
result: match strength and counts only, with no names, lists or sources:

```python
res = rt.search("Placeholder Exports Ltd", type="company")
if is_locked(res):
    print(res["counts"], res["records"], res["sources"])
    print(res["unlock"])          # credits or price to unlock this search
    print(res["caps"])            # free searches left today and this month
```

Unlock a search from the dashboard, with credits or a one-off report. The full result then becomes a case,
which `rt.cases.get(case_id)` returns. The API does not unlock searches or take payments.

When an action is not in your plan, a limit is reached or credits run out, the API returns HTTP 402 and the
client raises `PaymentRequiredError`:

```python
from redthreadrisk import PaymentRequiredError

try:
    rt.cases.create({"subject": {"name": "Asha Imaginary", "type": "person"}})
except PaymentRequiredError as e:
    print(e.code)          # e.g. free_search_limit, insufficient_credits, limit_reached, not_entitled
    print(e.upgrade_url)   # https://redthreadrisk.com/app/billing
```

## Errors

Every API error raises a subclass of `RedThreadError` with `.status`, `.code` (stable, machine-readable),
`.message` (plain English), `.details` (the full `error` object) and `.headers`.

| Class | When |
|---|---|
| `ValidationError` | 400 / 422: the request was not valid |
| `AuthenticationError` | 401: missing, invalid or revoked key |
| `PaymentRequiredError` | 402: not in the plan, a limit reached or credits ran out (`.upgrade_url`) |
| `PermissionDeniedError` | 403: your key or role may not do this |
| `NotFoundError` | 404 |
| `ConflictError` | 409: the same thing is being changed; try again shortly |
| `RateLimitError` | 429: too many requests (`.retry_after`, in seconds) |
| `InternalServerError` | 5xx |
| `APIConnectionError` | no HTTP response: DNS, TLS, reset or timeout (`.status == 0`) |

## Retries and timeouts

The client retries up to `max_retries` times (default 2) on 429, 5xx and connection errors, waiting for
`Retry-After` when the API sends it (capped at 30 seconds) and backing off with jitter otherwise. Reads (GET)
are retried on all three. Writes are retried only on 429, which the API returns before doing any work, so a create is
never sent twice. For transactions, also pass an `idempotency_key`.

```python
rt = RedThread(timeout=10.0, max_retries=0)
```

To use your own `httpx.Client` (proxies, mTLS, event hooks), pass `http=httpx.Client(...)`.

## Pagination

List endpoints return `{"items": [...], "total": n, "page": p}`. `paginate` walks every page:

```python
for alert in rt.paginate(rt.alerts.list, status="open"):
    print(alert["id"])
```

## What is covered

| Group | Methods |
|---|---|
| top level | `search`, `advanced_search`, `coverage`, `paginate`, `request` (any path) |
| `cases` | `create`, `get`, `report_pdf`, `report` (PDF / XLSX, four report types) |
| `monitors`, `alerts` | `monitors.create`, `monitors.update`, `alerts.list` |
| `batch` | `create` (CSV text), `get`, `results` (CSV / XLSX bytes) |
| `entities` | `list`, `get`, `delta` |
| `rules` | `list`, `test` |
| `casework` | `list_items`, `get_item`, `add_note` |
| `risk` | `upsert_customer`, `list_customers`, `get_customer`, `get_by_external_id`, `rescore`, `add_signal`, `history`, `ownership`, `add_ownership_edge`, `screen_ownership` |
| `tm` | customers, accounts, loans, counterparties, `send_transaction`, `send_transactions`, `upload_csv`, alerts, rules, backtests, CTR / CBWTR reports, STR (FINnet zip, goAML XML), lists, `summary` |
| `ai` | `review_hit`, `narrative`, `qa_flags`, `governance` |
| `media` | `check`, `get_check`, `list_items`, `decide_item` |
| `reporting` | `mis` |

Responses are plain dicts. Files (PDF, XLSX, ZIP, XML, CSV) come back as `bytes`. For anything newer than this
release, use `rt.request("GET", "/some/path", params={...})`.

## Links

- [Python guide](https://redthreadrisk.com/docs/sdks/python)
- [API reference](https://redthreadrisk.com/docs/api)
- [Source and issues](https://github.com/redthreadrisk/redthread-sdk)
- [Security](https://github.com/redthreadrisk/redthread-sdk/blob/main/SECURITY.md): security@redthreadrisk.com

MIT licensed.

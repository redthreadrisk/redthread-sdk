# redthreadrisk (JavaScript / TypeScript)

The official JavaScript and TypeScript client for the [RedThread](https://redthreadrisk.com) compliance API.
Screen people and companies against sanctions, enforcement, defaulter and PEP lists from 1,100+ sources, then
monitor them, score customer risk, map ownership, monitor transactions and report.

- Typed: request bodies are interfaces generated from the API's OpenAPI document.
- No runtime dependencies: uses `fetch`. Node 18+, Deno and Bun. ESM.
- Safe defaults: https only, retries with backoff that honour `Retry-After`, clear error classes.

Docs: [JavaScript guide](https://redthreadrisk.com/docs/sdks/javascript) ·
[API reference](https://redthreadrisk.com/docs/api)

## Install

```bash
npm install redthreadrisk
```

## Quick start

```ts
import { RedThread, isLocked } from "redthreadrisk";

const rt = new RedThread(); // reads REDTHREAD_API_KEY

const res = await rt.search({ name: "Invented Trading LLC", type: "company", country: "IN" });
if (isLocked(res)) {
  console.log(res.counts); // { strong: 1, possible: 0 }: unlock in the dashboard
} else {
  for (const hit of res.results) console.log(hit.match, hit.name, hit.list?.name);
}
```

Matches are **possible matches for review**, never a finding about anyone. **strong** means 90+ on a calibrated
0-100 scale, **possible** means 80-89; weaker similarities are not returned.

## Authentication

Create a key in the RedThread dashboard and pass it as `new RedThread({ apiKey: "rt_live_..." })` or set
`REDTHREAD_API_KEY`. Keys starting `rt_test_` use a sandbox with invented data and no usage: names containing
"sanction" or "sandbox" return sample matches.

**Server-side only.** The key identifies your organisation and spends your allowance, so never put it in browser
or mobile code. The API does not allow cross-origin browser calls; call it from your backend.

`REDTHREAD_BASE_URL` (or `baseUrl`) changes the endpoint. Only `https://` URLs are accepted; plain `http://` is
allowed for `localhost` only, so the key never travels in clear text.

## Locked results and paying

Accounts without a search allowance can still run a limited number of free searches. Those searches return a
**locked** result: match strength and counts only, with no names, lists or sources:

```ts
const res = await rt.search({ name: "Placeholder Exports Ltd", type: "company" });
if (isLocked(res)) {
  console.log(res.counts, res.records, res.sources);
  console.log(res.unlock); // credits or price to unlock this search
  console.log(res.caps);   // free searches left today and this month
}
```

Unlock a search from the dashboard, with credits or a one-off report. The full result then becomes a case,
which `rt.cases.get(caseId)` returns. The API does not unlock searches or take payments.

When an action is not in your plan, a limit is reached or credits run out, the API returns HTTP 402 and the
client throws `PaymentRequiredError`:

```ts
import { PaymentRequiredError } from "redthreadrisk";

try {
  await rt.cases.create({ subject: { name: "Asha Imaginary", type: "person" } });
} catch (e) {
  if (e instanceof PaymentRequiredError) {
    console.log(e.code);       // e.g. free_search_limit, insufficient_credits, limit_reached, not_entitled
    console.log(e.upgradeUrl); // https://redthreadrisk.com/app/billing
  } else throw e;
}
```

## Errors

Every API error is a `RedThreadError` with `status`, `code` (stable, machine-readable), `message`, `details`
(the full `error` object) and `headers`.

| Class | When |
|---|---|
| `ValidationError` | 400 / 422: the request was not valid |
| `AuthenticationError` | 401: missing, invalid or revoked key |
| `PaymentRequiredError` | 402: not in the plan, a limit reached or credits ran out (`upgradeUrl`) |
| `PermissionDeniedError` | 403: your key or role may not do this |
| `NotFoundError` | 404 |
| `ConflictError` | 409: the same thing is being changed; try again shortly |
| `RateLimitError` | 429: too many requests (`retryAfter`, in seconds) |
| `InternalServerError` | 5xx |
| `APIConnectionError` | no HTTP response: DNS, TLS, reset or timeout (`status === 0`) |

## Retries and timeouts

The client retries up to `maxRetries` times (default 2) on 429, 5xx and connection errors, waiting for
`Retry-After` when the API sends it (capped at 30 seconds) and backing off with jitter otherwise. Reads (GET)
are retried on all three. Writes are retried only on 429, which the API returns before doing any work, so a create is
never sent twice. For transactions, also pass an `idempotencyKey`.

```ts
const rt = new RedThread({ timeoutMs: 10_000, maxRetries: 0 });
```

Pass `fetch` to use your own implementation (proxies, instrumentation).

## Pagination

List endpoints return `{ items, total, page }`. `paginate` walks every page:

```ts
for await (const alert of rt.paginate(rt.alerts.list, { status: "open" })) console.log(alert.id);
```

## What is covered

| Group | Methods |
|---|---|
| top level | `search`, `advancedSearch`, `coverage`, `paginate`, `request` (any path) |
| `cases` | `create`, `get`, `reportPdf`, `report` (PDF / XLSX, four report types) |
| `monitors`, `alerts` | `monitors.create`, `monitors.update`, `alerts.list` |
| `batch` | `create` (CSV text), `get`, `results` (CSV / XLSX) |
| `entities` | `list`, `get`, `delta` |
| `rules` | `list`, `test` |
| `casework` | `listItems`, `getItem`, `addNote` |
| `risk` | `upsertCustomer`, `listCustomers`, `getCustomer`, `getByExternalId`, `rescore`, `addSignal`, `history`, `ownership`, `addOwnershipEdge`, `screenOwnership` |
| `tm` | customers, accounts, loans, counterparties, `sendTransaction`, `sendTransactions`, `uploadCsv`, alerts, rules, backtests, CTR / CBWTR reports, STR (FINnet zip, goAML XML), lists, `summary` |
| `ai` | `reviewHit`, `narrative`, `qaFlags`, `governance` |
| `media` | `check`, `getCheck`, `listItems`, `decideItem` |
| `reporting` | `mis` |

Responses are plain objects. Files (PDF, XLSX, ZIP, XML, CSV) come back as `ArrayBuffer`. For anything newer than
this release, use `rt.request("GET", "/some/path", { query: { ... } })`.

## Links

- [JavaScript guide](https://redthreadrisk.com/docs/sdks/javascript)
- [API reference](https://redthreadrisk.com/docs/api)
- [Source and issues](https://github.com/redthreadrisk/redthread-sdk)
- [Security](https://github.com/redthreadrisk/redthread-sdk/blob/main/SECURITY.md): security@redthreadrisk.com

MIT licensed.

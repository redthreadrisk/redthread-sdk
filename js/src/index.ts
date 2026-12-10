// RedThread API client (fetch-based; Node 18+, Deno, Bun). Server-side only: never ship your API key to a browser.
// One method per public endpoint (/rt/v1), grouped by product; `request()` reaches anything else.
// Responses are plain JSON objects; request bodies are typed with the interfaces in ./types (generated from the
// OpenAPI document by scripts/generate_types.py). Files (PDF, XLSX, ZIP, XML, CSV) come back as ArrayBuffer.
import type * as T from "./types.js";
import type { AnySearchResult } from "./results.js";
import { VERSION } from "./version.js";

export type * from "./types.js";
export type { AnySearchResult, Counts, Hit, ListInfo, LockedRow, LockedSearchResult, SearchResult } from "./results.js";
export { isLocked } from "./results.js";
export { VERSION } from "./version.js";
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Json = Record<string, any>;

export const DEFAULT_BASE_URL = "https://api.redthreadrisk.com/rt/v1";
export const USER_AGENT = `redthreadrisk-js/${VERSION}`;
const SITE_URL = "https://redthreadrisk.com";
const RETRY_STATUSES = [429, 500, 502, 503, 504];
const IDEMPOTENT = ["GET", "HEAD", "OPTIONS"];
const MAX_RETRY_DELAY_MS = 30_000;

// ------------------------------------------------------------------ errors
export class RedThreadError extends Error {
  readonly status: number;
  readonly code: string;
  readonly body: Json;
  readonly headers: Headers;
  constructor(status: number, code: string, message: string, body: Json = {}, headers: Headers = new Headers()) {
    super(status ? `${status} ${code}: ${message}` : `${code}: ${message}`);
    this.name = new.target.name;
    this.status = status;
    this.code = code;
    this.body = body;
    this.headers = headers;
  }
  /** The `error` object of the response: {code, message, ...extra} (upgrade_url on 402, fields on 422). */
  get details(): Json {
    const e = this.body && this.body.error;
    return e && typeof e === "object" ? e : {};
  }
  /** Absolute billing link on a 402 (the API may send it relative). */
  get upgradeUrl(): string | undefined {
    const u = this.details.upgrade_url;
    return u ? new URL(String(u), SITE_URL).toString() : undefined;
  }
  /** Seconds to wait, on a 429. */
  get retryAfter(): number | undefined {
    const v = this.headers.get("retry-after") ?? this.headers.get("x-ratelimit-reset");
    const n = v === null ? NaN : Number(v);
    return Number.isFinite(n) ? n : undefined;
  }
}
/** The request got no HTTP response (DNS, TLS, reset, timeout). status is 0. */
export class APIConnectionError extends RedThreadError {}
/** 400 / 422 */
export class ValidationError extends RedThreadError {}
/** 401: missing, invalid or revoked key */
export class AuthenticationError extends RedThreadError {}
/** 402: not in the plan, a limit reached or credits ran out. See `upgradeUrl`. */
export class PaymentRequiredError extends RedThreadError {}
/** 403 */
export class PermissionDeniedError extends RedThreadError {}
/** 404 */
export class NotFoundError extends RedThreadError {}
/** 409 */
export class ConflictError extends RedThreadError {}
/** 429. See `retryAfter`. */
export class RateLimitError extends RedThreadError {}
/** 5xx */
export class InternalServerError extends RedThreadError {}

function errorClass(status: number): typeof RedThreadError {
  if (status >= 500) return InternalServerError;
  const m: Record<number, typeof RedThreadError> = {
    400: ValidationError, 401: AuthenticationError, 402: PaymentRequiredError, 403: PermissionDeniedError,
    404: NotFoundError, 409: ConflictError, 422: ValidationError, 429: RateLimitError,
  };
  return m[status] ?? RedThreadError;
}

// ------------------------------------------------------------------ options
export interface ClientOptions {
  /** `rt_live_...` or `rt_test_...` (test keys hit a sandbox: invented data, no usage). Defaults to the
   * REDTHREAD_API_KEY environment variable where `process.env` exists. */
  apiKey?: string;
  /** Defaults to REDTHREAD_BASE_URL or https://api.redthreadrisk.com/rt/v1. https only (http for localhost). */
  baseUrl?: string;
  /** Retries on 429, 5xx and connection errors. Reads (GET) are retried on all three; writes only on 429. Default 2. */
  maxRetries?: number;
  /** Per request. Default 30 000. */
  timeoutMs?: number;
  fetch?: typeof fetch;
}

type Query = Record<string, string | number | boolean | undefined | null>;
export interface RequestOptions {
  query?: Query;
  json?: unknown;
  body?: BodyInit;
  headers?: Record<string, string>;
  raw?: boolean;
}

export interface Page<I = Json> {
  items: I[];
  total?: number;
  page?: number;
  [extra: string]: unknown;
}

function env(name: string): string | undefined {
  const p = (globalThis as { process?: { env?: Record<string, string | undefined> } }).process;
  return p?.env?.[name] || undefined;
}

/** https only, so the key never travels in clear text; plain http is allowed for localhost testing. */
export function checkBaseUrl(raw: string): string {
  let u: URL;
  try {
    u = new URL(raw);
  } catch {
    throw new Error(`baseUrl must be an https:// URL, got ${JSON.stringify(raw)}`);
  }
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(u.hostname);
  if (u.protocol === "https:" || (u.protocol === "http:" && local)) return raw;
  throw new Error(`baseUrl must be an https:// URL (http is allowed only for localhost), got ${JSON.stringify(raw)}`);
}

const defaultSleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

function backoffMs(attempt: number, retryAfter: string | null): number {
  if (retryAfter !== null && retryAfter.trim() !== "") {
    const s = Number(retryAfter);
    if (Number.isFinite(s) && s >= 0) return Math.min(s * 1000, MAX_RETRY_DELAY_MS);
  }
  return Math.min(500 * 2 ** (attempt - 1), MAX_RETRY_DELAY_MS) * (0.75 + Math.random() * 0.5);
}

// ------------------------------------------------------------------ client
export class RedThread {
  readonly baseUrl: string;
  readonly #apiKey: string;
  private readonly maxRetries: number;
  private readonly timeoutMs: number;
  private readonly fetchImpl: typeof fetch;
  /** @internal replaced in tests */
  _sleep: (ms: number) => Promise<void> = defaultSleep;

  constructor(opts: ClientOptions = {}) {
    const key = opts.apiKey ?? env("REDTHREAD_API_KEY");
    if (!key) throw new Error("Pass apiKey or set REDTHREAD_API_KEY.");
    this.#apiKey = key;
    this.baseUrl = checkBaseUrl((opts.baseUrl ?? env("REDTHREAD_BASE_URL") ?? DEFAULT_BASE_URL).replace(/\/+$/, ""));
    this.maxRetries = Math.max(0, opts.maxRetries ?? 2);
    this.timeoutMs = opts.timeoutMs ?? 30_000;
    const f = opts.fetch ?? globalThis.fetch;
    if (!f) throw new Error("No fetch available: use Node 18+ or pass `fetch`.");
    this.fetchImpl = opts.fetch ? opts.fetch : f.bind(globalThis);
  }

  // ---------------------------------------------------------------- transport
  async request<R = Json>(method: string, path: string, opts: RequestOptions = {}): Promise<R> {
    method = method.toUpperCase();
    const url = new URL(this.baseUrl + (path.startsWith("/") ? path : `/${path}`));
    for (const [k, v] of Object.entries(opts.query ?? {})) {
      if (v !== undefined && v !== null) url.searchParams.set(k, String(v));
    }
    const headers: Record<string, string> = {
      Accept: opts.raw ? "*/*" : "application/json",
      ...(opts.json !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(opts.headers ?? {}),
      Authorization: `Bearer ${this.#apiKey}`,
    };
    // Browsers forbid setting User-Agent; send it where the runtime allows (Node, Deno, Bun).
    if (typeof (globalThis as { window?: unknown }).window === "undefined") headers["User-Agent"] = USER_AGENT;
    const body = opts.json !== undefined ? JSON.stringify(opts.json) : opts.body;
    const idempotent = IDEMPOTENT.includes(method);
    for (let attempt = 0; ; attempt++) {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), this.timeoutMs);
      let res: Response;
      try {
        res = await this.fetchImpl(url, { method, headers, body, signal: ctl.signal });
      } catch (e) {
        clearTimeout(timer);
        if (idempotent && attempt < this.maxRetries) {
          await this._sleep(backoffMs(attempt + 1, null));
          continue;
        }
        const msg = e instanceof Error ? `${e.name}: ${e.message}` : String(e);
        throw new APIConnectionError(0, "connection_error", msg);
      }
      clearTimeout(timer);
      if (res.ok) {
        if (opts.raw) return (await res.arrayBuffer()) as R;
        const text = await res.text();
        return (text ? JSON.parse(text) : null) as R;
      }
      const retryable = RETRY_STATUSES.includes(res.status) && (idempotent || res.status === 429);
      if (retryable && attempt < this.maxRetries) {
        await res.arrayBuffer().catch(() => undefined);
        await this._sleep(backoffMs(attempt + 1, res.headers.get("retry-after")));
        continue;
      }
      let errBody: Json = {};
      try {
        const parsed = JSON.parse(await res.text());
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) errBody = parsed;
      } catch {
        /* not JSON */
      }
      let e: Json = errBody.error && typeof errBody.error === "object" ? errBody.error : {};
      if (!errBody.error && (typeof errBody.detail === "string" || Array.isArray(errBody.detail))) {
        e = { code: "error", message: typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail) };
      }
      const Cls = errorClass(res.status);
      throw new Cls(res.status, e.code ?? "error", e.message ?? (res.statusText || "error"), errBody, res.headers);
    }
  }

  /** Iterate every item of a paged list method ({items, total, page}), fetching pages as needed.
   *
   *     for await (const alert of rt.paginate(rt.alerts.list, { status: "open" })) { ... }
   */
  async *paginate<Q extends { page?: number }, I = Json>(
    listMethod: (q: Q) => Promise<Page<I> | Json>,
    query: Q = {} as Q,
  ): AsyncGenerator<I, void, undefined> {
    let page = query.page ?? 1;
    let seen = 0;
    for (;;) {
      const res = ((await listMethod({ ...query, page })) ?? {}) as Page<I>;
      const items = res.items ?? [];
      for (const it of items) yield it;
      seen += items.length;
      if (!items.length || (typeof res.total === "number" && seen >= res.total)) return;
      page += 1;
    }
  }

  toJSON(): Json {
    return { baseUrl: this.baseUrl }; // never serialise the key
  }

  // ---------------------------------------------------------------- screening
  /** Quick name search (1 search). Results are possible matches for a person to review.
   * Accounts without a search allowance get a locked result: check with `isLocked(result)`.
   * `sources`: only these lists (ids from `sources()`); `include: ["legal"]` adds court cases (`result.legal`). */
  search(body: T.SearchIn): Promise<AnySearchResult> {
    return this.request("POST", "/search", { json: body });
  }
  /** Name search with filters (vessel / aircraft types, list categories, countries...). Can be locked too. */
  advancedSearch(body: T.AdvSearchIn): Promise<AnySearchResult> {
    return this.request("POST", "/screening/search", { json: body });
  }
  /** Sources, countries and categories covered. */
  coverage(): Promise<Json> {
    return this.request("GET", "/coverage");
  }
  /** The full source catalogue (not charged): {total, sources: [{id, name, country, category, records,
   * last_refresh, ...}], court_sources}. Pass ids as `sources` to `search` to target lists. */
  sources(q: { country?: string; category?: string; q?: string } = {}): Promise<Json> {
    return this.request("GET", "/sources", { query: q });
  }

  // ---------------------------------------------------------------- court cases
  /** Court cases naming a similar party: possible matches for review, not findings. Paid accounts get names,
   * courts, case numbers and dates (one legal search per query per day; later pages are free); accounts without
   * a search allowance or credits get a locked result: the match band and a count band ("0", "1-2", "3-9", "10+")
   * for the name only (filters and sources are ignored). */
  readonly legal = {
    /** Search by party name (3+ letters or digits); page 1-10, page_size 1-50. */
    search: (body: T.LegalSearchIn): Promise<Json> => this.request("POST", "/legal/search", { json: body }),
    /** One case: parties, court, dates, acts and sections, status and source. */
    getCase: (caseId: string): Promise<Json> => this.request("GET", `/legal/cases/${enc(caseId)}`),
    /** States (and for one state, its districts and courts) to filter by. */
    courts: (q: { state?: string } = {}): Promise<Json> => this.request("GET", "/legal/courts", { query: q }),
  };

  readonly cases = {
    /** Screen a subject and up to 10 related parties (1 case). */
    create: (body: T.CaseIn): Promise<Json> => this.request("POST", "/cases", { json: body }),
    get: (caseId: string): Promise<Json> => this.request("GET", `/cases/${enc(caseId)}`),
    /** The detailed case report as PDF. */
    reportPdf: (caseId: string) => this.request<ArrayBuffer>("GET", `/cases/${enc(caseId)}/report.pdf`, { raw: true }),
    /** The case report: type hits_only | summary | detailed | concise, format pdf | xlsx. */
    report: (
      caseId: string,
      q: { type?: "hits_only" | "summary" | "detailed" | "concise"; format?: "pdf" | "xlsx" } = {},
    ) => this.request<ArrayBuffer>("GET", `/cases/${enc(caseId)}/report`, { query: q, raw: true }),
  };

  readonly monitors = {
    /** Monitor a party (or every party of a case). */
    create: (body: T.MonitorIn): Promise<Json> => this.request("POST", "/monitors", { json: body }),
    /** Change how often a monitored party is re-screened. */
    update: (monitorId: string, body: T.MonitorPatch): Promise<Json> =>
      this.request("PATCH", `/monitors/${enc(monitorId)}`, { json: body }),
  };

  readonly alerts = {
    /** Monitoring alerts: {items, total, page}. */
    list: (q: { status?: "open" | "reviewed" | "dismissed"; page?: number } = {}): Promise<Page> =>
      this.request("GET", "/alerts", { query: q }),
  };

  readonly batch = {
    /** Start an asynchronous batch screen from CSV text (columns: name, type, country, ...). */
    create: (csv: string): Promise<Json> =>
      this.request("POST", "/batch", { body: csv, headers: { "Content-Type": "text/csv" } }),
    get: (jobId: string): Promise<Json> => this.request("GET", `/batch/${enc(jobId)}`),
    results: (jobId: string, fmt: "csv" | "xlsx" = "csv") =>
      this.request<ArrayBuffer>("GET", `/batch/${enc(jobId)}/results.${enc(fmt)}`, { raw: true }),
  };

  // ---------------------------------------------------------------- case management
  readonly casework = {
    listItems: (q: { state?: string; kind?: string; page?: number; per_page?: number } = {}): Promise<Page> =>
      this.request("GET", "/casework/items", { query: q }),
    getItem: (itemId: string): Promise<Json> => this.request("GET", `/casework/items/${enc(itemId)}`),
    addNote: (itemId: string, body: T.CommentIn): Promise<Json> =>
      this.request("POST", `/casework/items/${enc(itemId)}/notes`, { json: body }),
  };

  // ---------------------------------------------------------------- risk scoring + ownership
  readonly risk = {
    /** Create or update a customer (by your external_id) and score it. */
    upsertCustomer: (body: T.CustomerIn): Promise<Json> => this.request("POST", "/risk/customers", { json: body }),
    listCustomers: (q: { q?: string; band?: "low" | "medium" | "high" | "prohibited"; page?: number } = {}): Promise<Page> =>
      this.request("GET", "/risk/customers", { query: q }),
    getCustomer: (id: string): Promise<Json> => this.request("GET", `/risk/customers/${enc(id)}`),
    getByExternalId: (externalId: string): Promise<Json> =>
      this.request("GET", `/risk/customers/by-external/${enc(externalId)}`),
    rescore: (id: string): Promise<Json> => this.request("POST", `/risk/customers/${enc(id)}/rescore`),
    addSignal: (id: string, body: T.SignalIn): Promise<Json> =>
      this.request("POST", `/risk/customers/${enc(id)}/signals`, { json: body }),
    history: (id: string): Promise<Json> => this.request("GET", `/risk/customers/${enc(id)}/history`),
    /** Ownership / UBO graph: nodes, edges, effective ownership %, UBOs. */
    ownership: (id: string, threshold?: number): Promise<Json> =>
      this.request("GET", `/risk/customers/${enc(id)}/ownership`, { query: { threshold } }),
    addOwnershipEdge: (id: string, body: T.EdgeIn): Promise<Json> =>
      this.request("POST", `/risk/customers/${enc(id)}/ownership/edges`, { json: body }),
    /** Screen every node (1 search each); possible matches feed the customer's risk score. */
    screenOwnership: (id: string, nodeIds?: string[]): Promise<Json> =>
      this.request("POST", `/risk/customers/${enc(id)}/ownership/screen`, { json: nodeIds ? { node_ids: nodeIds } : {} }),
  };

  // ---------------------------------------------------------------- transaction monitoring
  readonly tm = {
    upsertCustomer: (body: Json): Promise<Json> => this.request("POST", "/tm/customers", { json: body }),
    upsertAccount: (body: Json): Promise<Json> => this.request("POST", "/tm/accounts", { json: body }),
    upsertLoan: (body: Json): Promise<Json> => this.request("POST", "/tm/loans", { json: body }),
    upsertCounterparty: (body: Json): Promise<Json> => this.request("POST", "/tm/counterparties", { json: body }),
    /** Score one transaction in real time (decision: allow / review / block). */
    sendTransaction: (txn: T.TxnIn, opts: { mode?: "sync" | "async"; idempotencyKey?: string } = {}): Promise<Json> =>
      this.request("POST", "/tm/transactions", {
        json: txn,
        query: { mode: opts.mode },
        headers: opts.idempotencyKey ? { "Idempotency-Key": opts.idempotencyKey } : {},
      }),
    sendTransactions: (txns: T.TxnIn[]): Promise<Json> =>
      this.request("POST", "/tm/transactions/batch", { json: { transactions: txns } }),
    uploadCsv: (csv: string): Promise<Json> =>
      this.request("POST", "/tm/transactions/csv", { body: csv, headers: { "Content-Type": "text/csv" } }),
    listTransactions: (q: { customer_id?: string; account_id?: string; page?: number } = {}): Promise<Page> =>
      this.request("GET", "/tm/transactions", { query: q }),
    listAlerts: (
      q: { status?: string; rule?: string; customer_id?: string; visibility?: "live" | "shadow"; page?: number } = {},
    ): Promise<Page> => this.request("GET", "/tm/alerts", { query: q }),
    getAlert: (id: string): Promise<Json> => this.request("GET", `/tm/alerts/${enc(id)}`),
    decideAlert: (id: string, body: T.TmDecisionIn): Promise<Json> =>
      this.request("POST", `/tm/alerts/${enc(id)}/decision`, { json: body }),
    listRules: (): Promise<Json> => this.request("GET", "/tm/rules"),
    getRule: (id: string): Promise<Json> => this.request("GET", `/tm/rules/${enc(id)}`),
    createRule: (body: T.CustomRuleIn): Promise<Json> => this.request("POST", "/tm/rules", { json: body }),
    updateRule: (id: string, body: T.RuleIn): Promise<Json> => this.request("PUT", `/tm/rules/${enc(id)}`, { json: body }),
    ruleVersions: (id: string): Promise<Json> => this.request("GET", `/tm/rules/${enc(id)}/versions`),
    validateRule: (body: T.ValidateIn): Promise<Json> => this.request("POST", "/tm/rules/validate", { json: body }),
    backtest: (body: T.BacktestIn): Promise<Json> => this.request("POST", "/tm/backtests", { json: body }),
    getBacktest: (jobId: string): Promise<Json> => this.request("GET", `/tm/backtests/${enc(jobId)}`),
    listBacktests: (): Promise<Json> => this.request("GET", "/tm/backtests"),
    runBatchRules: (body: T.BatchRunIn = {}): Promise<Json> => this.request("POST", "/tm/batch/run", { json: body }),
    /** India CTR for a month (YYYY-MM). format "csv" returns an ArrayBuffer. */
    reportCtr: (month: string, opts: { format?: "json" | "csv"; exclude_below_inr?: number } = {}) =>
      this.request<Json | ArrayBuffer>("GET", "/tm/reports/ctr", { query: { month, ...opts }, raw: opts.format === "csv" }),
    /** India CBWTR for a month (YYYY-MM). format "csv" returns an ArrayBuffer. */
    reportCbwtr: (month: string, opts: { format?: "json" | "csv" } = {}) =>
      this.request<Json | ArrayBuffer>("GET", "/tm/reports/cbwtr", { query: { month, ...opts }, raw: opts.format === "csv" }),
    reportQueue: (q: { report?: string; period?: string } = {}): Promise<Json> =>
      this.request("GET", "/tm/reports/queue", { query: q }),
    createStr: (body: T.StrIn): Promise<Json> => this.request("POST", "/tm/str", { json: body }),
    getStr: (id: string): Promise<Json> => this.request("GET", `/tm/str/${enc(id)}`),
    strFinnetZip: (id: string) => this.request<ArrayBuffer>("GET", `/tm/str/${enc(id)}/finnet.zip`, { raw: true }),
    strGoamlXml: (id: string, q: { fiu?: string; rentity_id?: string } = {}) =>
      this.request<ArrayBuffer>("GET", `/tm/str/${enc(id)}/goaml.xml`, { query: q, raw: true }),
    addListEntries: (name: string, body: T.ListEntriesIn): Promise<Json> =>
      this.request("POST", `/tm/lists/${enc(name)}`, { json: body }),
    summary: (): Promise<Json> => this.request("GET", "/tm/summary"),
  };

  // ---------------------------------------------------------------- AI forensics, adverse media, reporting
  readonly ai = {
    /** AI suggestion for a screening hit (a suggestion only; a person decides). */
    reviewHit: (body: T.ReviewIn): Promise<Json> => this.request("POST", "/ai/review", { json: body }),
    narrative: (body: T.NarrativeIn): Promise<Json> => this.request("POST", "/ai/narrative", { json: body }),
    qaFlags: (status?: "open" | "resolved"): Promise<Json> => this.request("GET", "/ai/qa/flags", { query: { status } }),
    /** Monthly AI governance report (period YYYY-MM). format "pdf" returns an ArrayBuffer. */
    governance: (period: string, opts: { format?: "json" | "pdf" } = {}) =>
      this.request<Json | ArrayBuffer>("GET", `/ai/governance/${enc(period)}`, { query: opts, raw: opts.format === "pdf" }),
  };

  readonly media = {
    check: (body: T.CheckIn): Promise<Json> => this.request("POST", "/media/check", { json: body }),
    getCheck: (id: string): Promise<Json> => this.request("GET", `/media/checks/${enc(id)}`),
    listItems: (q: { subject?: string; case_id?: string; linked?: "confirmed" | "possible"; page?: number } = {}): Promise<Page> =>
      this.request("GET", "/media/items", { query: q }),
    decideItem: (id: string, body: T.MediaDecisionIn): Promise<Json> =>
      this.request("POST", `/media/items/${enc(id)}/decision`, { json: body }),
  };

  readonly reporting = {
    /** Compliance MIS for a date range: screenings, hit and false-positive rates, alerts, SLA, risk mix. */
    mis: (q: { since?: string; until?: string; module?: string; granularity?: "day" | "week" | "month" } = {}): Promise<Json> =>
      this.request("GET", "/reporting/mis", { query: q }),
  };

  // ---------------------------------------------------------------- screening rules + entities
  readonly rules = {
    /** Your screening rules and rule engine settings. */
    list: (): Promise<Json> => this.request("GET", "/rules"),
    /** Try the rule engine on a sample subject and record (no search, no usage). */
    test: (body: T.TestIn): Promise<Json> => this.request("POST", "/rules/test", { json: body }),
  };

  readonly entities = {
    /** Entities your organisation has screened, with their latest outcome: {items, total, page, per_page}. */
    list: (
      q: {
        q?: string;
        type?: "person" | "company" | "vessel" | "aircraft" | "any";
        outcome?: "red" | "amber" | "green";
        monitored?: boolean;
        page?: number;
        per_page?: number;
      } = {},
    ): Promise<Page> => this.request("GET", "/entities", { query: q }),
    /** One entity with its screening timeline. */
    get: (entityId: string): Promise<Json> => this.request("GET", `/entities/${enc(entityId)}`),
    /** Re-screen an entity and compare with its last result (1 search). */
    delta: (entityId: string): Promise<Json> => this.request("POST", `/entities/${enc(entityId)}/delta`),
  };
}

function enc(s: string): string {
  return encodeURIComponent(s);
}

export default RedThread;

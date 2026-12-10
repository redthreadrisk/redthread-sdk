// Unit tests with a mock fetch: no network. Run after `npm run build` (npm test does both). Names are invented.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  APIConnectionError, AuthenticationError, InternalServerError, isLocked, NotFoundError, PaymentRequiredError,
  RateLimitError, RedThread, RedThreadError, ValidationError, VERSION,
} from "../dist/index.js";

const KEY = "rt_test_" + "0".repeat(24);
const BASE = "https://api.example.test/rt/v1";

function client(handler, opts = {}) {
  const calls = [];
  const sleeps = [];
  const fetch = async (url, init) => {
    calls.push({ url: String(url), init });
    return handler({ url: new URL(String(url)), init, n: calls.length });
  };
  const rt = new RedThread({ apiKey: KEY, baseUrl: BASE, fetch, ...opts });
  rt._sleep = async (ms) => { sleeps.push(ms); };
  return { rt, calls, sleeps };
}

const json = (status, body, headers = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });
const err = (status, code, extra = {}, headers = {}) => json(status, { error: { code, message: "Plain message", ...extra } }, headers);

test("version matches package.json", () => {
  const pkg = JSON.parse(readFileSync(new URL("../package.json", import.meta.url)));
  assert.equal(VERSION, pkg.version);
});

test("auth header, user agent and JSON body", async () => {
  const { rt, calls } = client(() => json(200, { search_id: "s", results: [], counts: { strong: 0, possible: 0 } }));
  const res = await rt.search({ name: "Invented Trading LLC", type: "company" });
  const { url, init } = calls[0];
  assert.equal(url, BASE + "/search");
  assert.equal(init.method, "POST");
  assert.equal(init.headers.Authorization, `Bearer ${KEY}`);
  assert.equal(init.headers["User-Agent"], `redthreadrisk-js/${VERSION}`);
  assert.equal(init.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(init.body), { name: "Invented Trading LLC", type: "company" });
  assert.equal(isLocked(res), false);
});

test("caller headers cannot override Authorization; key is not serialised", async () => {
  const { rt, calls } = client(() => json(200, {}));
  await rt.request("GET", "/coverage", { headers: { Authorization: "Bearer other" } });
  assert.equal(calls[0].init.headers.Authorization, `Bearer ${KEY}`);
  assert.ok(!JSON.stringify(rt).includes(KEY));
});

test("api key from the environment, error without one", () => {
  const old = process.env.REDTHREAD_API_KEY;
  process.env.REDTHREAD_API_KEY = KEY;
  try {
    assert.equal(new RedThread().baseUrl, "https://api.redthreadrisk.com/rt/v1");
    delete process.env.REDTHREAD_API_KEY;
    assert.throws(() => new RedThread(), /REDTHREAD_API_KEY/);
  } finally {
    if (old === undefined) delete process.env.REDTHREAD_API_KEY; else process.env.REDTHREAD_API_KEY = old;
  }
});

test("rejects non-https base URLs except localhost", () => {
  for (const u of ["http://api.example.test/rt/v1", "ftp://x", "not a url"]) {
    assert.throws(() => new RedThread({ apiKey: KEY, baseUrl: u }), /https/);
  }
  for (const u of ["http://localhost:8000/rt/v1", "http://127.0.0.1/rt/v1", "https://x.test/rt/v1"]) {
    assert.equal(new RedThread({ apiKey: KEY, baseUrl: u }).baseUrl, u);
  }
});

test("path ids are encoded and undefined query values dropped", async () => {
  const { rt, calls } = client(() => json(200, {}));
  await rt.risk.getByExternalId("CUST/42 a");
  assert.equal(calls[0].url, BASE + "/risk/customers/by-external/CUST%2F42%20a");
  await rt.alerts.list({ status: undefined, page: 2 });
  assert.equal(calls[1].url, BASE + "/alerts?page=2");
});

test("locked search result", async () => {
  const locked = { search_id: "s9", locked: true, subject_kind: "company", counts: { strong: 1, possible: 2 },
    rows: [{ match: "strong", removed: false, has: [] }], records: 3, sources: 2,
    unlock: { credits: 1, sku: "report_company", price: { amount: 1, currency: "USD", gst_included: true } },
    caps: { day_left: 2, month_left: 9 } };
  const { rt } = client(() => json(200, locked));
  const res = await rt.search({ name: "Placeholder Exports Ltd" });
  assert.ok(isLocked(res));
  assert.deepEqual(res.counts, { strong: 1, possible: 2 });
  assert.equal(res.results, undefined);
});

for (const code of ["free_search_limit", "insufficient_credits", "limit_reached", "not_entitled"]) {
  test(`402 ${code} -> PaymentRequiredError with absolute upgradeUrl, no retry`, async () => {
    const { rt, calls, sleeps } = client(() => err(402, code, { upgrade_url: "/app/billing" }));
    await assert.rejects(rt.search({ name: "x" }), (e) => {
      assert.ok(e instanceof PaymentRequiredError && e instanceof RedThreadError);
      assert.equal(e.status, 402);
      assert.equal(e.code, code);
      assert.equal(e.upgradeUrl, "https://redthreadrisk.com/app/billing");
      assert.equal(e.name, "PaymentRequiredError");
      return true;
    });
    assert.equal(calls.length, 1);
    assert.equal(sleeps.length, 0);
  });
}

test("error mapping", async () => {
  const cases = [[400, ValidationError], [401, AuthenticationError], [404, NotFoundError], [422, ValidationError],
    [500, InternalServerError], [418, RedThreadError]];
  for (const [status, Cls] of cases) {
    const { rt } = client(() => err(status, "some_code"), { maxRetries: 0 });
    await assert.rejects(rt.cases.get("case_1"), (e) => e instanceof Cls && e.status === status && e.code === "some_code");
  }
});

test("FastAPI detail and non-JSON errors", async () => {
  let { rt } = client(() => json(422, { detail: [{ loc: ["body", "name"] }] }));
  await assert.rejects(rt.search({ name: "x" }), ValidationError);
  ({ rt } = client(() => new Response("teapot", { status: 418, statusText: "I'm a teapot" })));
  await assert.rejects(rt.coverage(), (e) => e.code === "error" && e.status === 418);
});

test("GET retried on 429 honouring Retry-After (capped)", async () => {
  const { rt, calls, sleeps } = client(({ n }) =>
    n === 1 ? err(429, "rate_limited", {}, { "retry-after": "3" })
      : n === 2 ? err(429, "rate_limited", {}, { "retry-after": "3600" }) : json(200, { ok: true }));
  assert.deepEqual(await rt.coverage(), { ok: true });
  assert.equal(calls.length, 3);
  assert.deepEqual(sleeps, [3000, 30000]);
});

test("gives up with RateLimitError and retryAfter", async () => {
  const { rt, sleeps } = client(() => err(429, "rate_limited", {}, { "retry-after": "1" }), { maxRetries: 1 });
  await assert.rejects(rt.coverage(), (e) => e instanceof RateLimitError && e.retryAfter === 1);
  assert.equal(sleeps.length, 1);
});

test("POST retried on 429, not on 5xx; GET retried on 5xx with backoff", async () => {
  let { rt, calls } = client(({ n }) => (n === 1 ? err(429, "rate_limited", {}, { "retry-after": "0" }) : json(200, { id: "case_1" })));
  assert.equal((await rt.cases.create({ subject: { name: "Asha Imaginary" } })).id, "case_1");
  assert.equal(calls.length, 2);
  ({ rt, calls } = client(() => err(503, "unavailable")));
  await assert.rejects(rt.cases.create({ subject: { name: "Asha Imaginary" } }), InternalServerError);
  assert.equal(calls.length, 1);
  let sleeps;
  ({ rt, calls, sleeps } = client(({ n }) => (n === 1 ? err(502, "bad_gateway") : json(200, {}))));
  await rt.coverage();
  assert.equal(calls.length, 2);
  assert.ok(sleeps[0] > 0 && sleeps[0] <= 1000);
});

test("connection errors: GET retried, POST not", async () => {
  let { rt, calls } = client(() => { throw new TypeError("fetch failed"); }, { maxRetries: 2 });
  await assert.rejects(rt.coverage(), (e) => e instanceof APIConnectionError && e.status === 0);
  assert.equal(calls.length, 3);
  ({ rt, calls } = client(() => { throw new TypeError("fetch failed"); }));
  await assert.rejects(rt.search({ name: "x" }), APIConnectionError);
  assert.equal(calls.length, 1);
});

test("paginate walks every page", async () => {
  const pages = { 1: ["a", "b"], 2: ["c", "d"], 3: ["e"] };
  const { rt, calls } = client(({ url }) => {
    const p = Number(url.searchParams.get("page"));
    return json(200, { items: pages[p] ?? [], total: 5, page: p });
  });
  const out = [];
  for await (const it of rt.paginate(rt.alerts.list, { status: "open" })) out.push(it);
  assert.deepEqual(out, ["a", "b", "c", "d", "e"]);
  assert.equal(calls.length, 3);
  assert.ok(calls.every((c) => c.url.includes("status=open")));
});

test("paginate stops on an empty page without total", async () => {
  const { rt } = client(({ url }) => json(200, { items: url.searchParams.get("page") === "1" ? ["x"] : [] }));
  const out = [];
  for await (const it of rt.paginate(rt.entities.list)) out.push(it);
  assert.deepEqual(out, ["x"]);
});

test("raw responses and new endpoints", async () => {
  const { rt, calls } = client(({ url }) =>
    url.pathname.endsWith("/report") ? new Response(new Uint8Array([37, 80, 68, 70])) : json(200, {}));
  const buf = await rt.cases.report("case_1", { type: "summary", format: "xlsx" });
  assert.equal(new TextDecoder().decode(buf), "%PDF");
  assert.equal(calls[0].url, BASE + "/cases/case_1/report?type=summary&format=xlsx");
  assert.equal(calls[0].init.headers.Accept, "*/*");
  await rt.monitors.update("mon_1", { frequency: "weekly" });
  assert.equal(calls[1].init.method, "PATCH");
  assert.equal(calls[1].url, BASE + "/monitors/mon_1");
  await rt.entities.delta("ent_1");
  assert.equal(calls[2].url, BASE + "/entities/ent_1/delta");
  await rt.rules.list();
  assert.equal(calls[3].url, BASE + "/rules");
});

test("legal search, case, courts and the source catalogue", async () => {
  const { rt, calls } = client(({ url }) =>
    url.pathname.endsWith("/legal/search") ? json(200, { results: [], total: 0, page: 1 }) : json(200, { ok: true }));
  await rt.legal.search({ name: "Invented Party Name", level: "district", sources: ["district_courts"], page: 2 });
  assert.equal(calls[0].url, BASE + "/legal/search");
  assert.equal(calls[0].init.method, "POST");
  assert.deepEqual(JSON.parse(calls[0].init.body),
    { name: "Invented Party Name", level: "district", sources: ["district_courts"], page: 2 });
  await rt.legal.getCase("lc_abc/../x");
  assert.equal(calls[1].url, BASE + "/legal/cases/lc_abc%2F..%2Fx");
  await rt.legal.courts({ state: "Demo State" });
  assert.equal(calls[2].url, BASE + "/legal/courts?state=Demo+State");
  await rt.sources({ country: "IN" });
  assert.equal(calls[3].url, BASE + "/sources?country=IN");
  await rt.search({ name: "Invented Trading LLC", sources: ["SRC9001"], include: ["legal"] });
  assert.deepEqual(JSON.parse(calls[4].init.body), { name: "Invented Trading LLC", sources: ["SRC9001"], include: ["legal"] });
});

test("legal: locked result and 402", async () => {
  const { rt } = client(({ url }) =>
    url.pathname.endsWith("/legal/search")
      ? json(200, { locked: true, available: true, match_band: "strong", count_band: "1-2" })
      : err(402, "insufficient_credits", { upgrade_url: "/app/billing" }));
  assert.equal(isLocked(await rt.legal.search({ name: "Invented Party Name" })), true);
  await assert.rejects(rt.legal.getCase("lc_AbCdEfGhIjKlMnOpQrStUvWx"), PaymentRequiredError);
});

test("PUT not retried on 5xx", async () => {
  const { rt, calls } = client(() => err(502, "bad_gateway"));
  await assert.rejects(rt.tm.updateRule("rule_1", { enabled: true }), InternalServerError);
  assert.equal(calls.length, 1);
});

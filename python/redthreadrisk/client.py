"""The client. One method per public endpoint (/rt/v1), grouped by product; `request()` reaches anything else.

Responses are returned as plain dicts (the JSON documented at https://redthreadrisk.com/docs/api); request bodies
are typed with the TypedDicts in redthreadrisk.types. Files (PDF, XLSX, ZIP, XML, CSV) come back as bytes.
"""
from __future__ import annotations

import os
import random
import time
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Union
from urllib.parse import quote, urlsplit

import httpx

from . import types as T
from ._version import __version__
from .errors import APIConnectionError, RedThreadError, for_status
from .results import AnySearchResult

DEFAULT_BASE_URL = "https://api.redthreadrisk.com/rt/v1"
USER_AGENT = f"redthreadrisk-python/{__version__}"
RETRY_STATUSES = (429, 500, 502, 503, 504)
IDEMPOTENT = ("GET", "HEAD", "OPTIONS")
MAX_RETRY_DELAY = 30.0
JSON = Dict[str, Any]


def _seg(v: str) -> str:
    """One path segment, percent-encoded (ids from your own systems may hold '/' or spaces)."""
    return quote(str(v), safe="")


def check_base_url(url: str) -> str:
    """https only, so the key never travels in clear text; plain http is allowed for localhost testing."""
    u = urlsplit(url)
    if u.scheme == "https" and u.hostname:
        return url
    if u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1"):
        return url
    raise ValueError(f"base_url must be an https:// URL (http is allowed only for localhost), got {url!r}")


def _clean(d: Optional[dict]) -> Optional[dict]:
    return None if d is None else {k: v for k, v in d.items() if v is not None}


class _Group:
    def __init__(self, client: "RedThread"):
        self._c = client


# ------------------------------------------------------------------ screening
class Cases(_Group):
    def create(self, body: T.CaseIn) -> JSON:
        """Screen a subject and up to 10 related parties (1 case)."""
        return self._c.request("POST", "/cases", json=body)

    def get(self, case_id: str) -> JSON:
        return self._c.request("GET", f"/cases/{_seg(case_id)}")

    def report_pdf(self, case_id: str) -> bytes:
        """The detailed case report as PDF bytes."""
        return self._c.request("GET", f"/cases/{_seg(case_id)}/report.pdf", raw=True)

    def report(self, case_id: str, *, type: str = "detailed", format: str = "pdf") -> bytes:
        """The case report as bytes. type: hits_only | summary | detailed | concise; format: pdf | xlsx."""
        return self._c.request("GET", f"/cases/{_seg(case_id)}/report", params={"type": type, "format": format},
                               raw=True)


class Monitors(_Group):
    def create(self, body: T.MonitorIn) -> JSON:
        """Monitor a party (or every party of a case). `frequency`: daily | weekly | monthly | quarterly."""
        return self._c.request("POST", "/monitors", json=body)

    def update(self, monitor_id: str, *, frequency: str) -> JSON:
        """Change how often a monitored party is re-screened."""
        body: T.MonitorPatch = {"frequency": frequency}  # type: ignore[typeddict-item]
        return self._c.request("PATCH", f"/monitors/{_seg(monitor_id)}", json=body)


class Alerts(_Group):
    def list(self, status: Optional[str] = None, page: int = 1) -> JSON:
        """Monitoring alerts, newest first: {items, total, page}. status: open | reviewed | dismissed."""
        return self._c.request("GET", "/alerts", params={"status": status, "page": page})


class Batch(_Group):
    def create(self, csv_text: Union[str, bytes], *, content_type: str = "text/csv") -> JSON:
        """Start an asynchronous batch screen from CSV text (columns: name, type, country, ...)."""
        data = csv_text.encode() if isinstance(csv_text, str) else csv_text
        return self._c.request("POST", "/batch", content=data, headers={"Content-Type": content_type})

    def get(self, job_id: str) -> JSON:
        return self._c.request("GET", f"/batch/{_seg(job_id)}")

    def results(self, job_id: str, fmt: str = "csv") -> bytes:
        """The finished batch as CSV or XLSX bytes."""
        if fmt not in ("csv", "xlsx"):
            raise ValueError("fmt must be csv or xlsx")
        return self._c.request("GET", f"/batch/{_seg(job_id)}/results.{_seg(fmt)}", raw=True)


# ------------------------------------------------------------------ case management
class Casework(_Group):
    def list_items(self, state: Optional[str] = None, kind: Optional[str] = None, page: int = 1,
                   per_page: int = 50) -> JSON:
        return self._c.request("GET", "/casework/items", params={"state": state, "kind": kind, "page": page,
                                                                  "per_page": per_page})

    def get_item(self, item_id: str) -> JSON:
        return self._c.request("GET", f"/casework/items/{_seg(item_id)}")

    def add_note(self, item_id: str, body: T.CommentIn) -> JSON:
        return self._c.request("POST", f"/casework/items/{_seg(item_id)}/notes", json=body)


# ------------------------------------------------------------------ risk scoring + ownership
class Risk(_Group):
    def upsert_customer(self, body: T.CustomerIn) -> JSON:
        """Create or update a customer (by your external_id) and score it."""
        return self._c.request("POST", "/risk/customers", json=body)

    def list_customers(self, q: Optional[str] = None, band: Optional[str] = None, page: int = 1) -> JSON:
        return self._c.request("GET", "/risk/customers", params={"q": q, "band": band, "page": page})

    def get_customer(self, customer_id: str) -> JSON:
        return self._c.request("GET", f"/risk/customers/{_seg(customer_id)}")

    def get_by_external_id(self, external_id: str) -> JSON:
        return self._c.request("GET", f"/risk/customers/by-external/{_seg(external_id)}")

    def rescore(self, customer_id: str) -> JSON:
        return self._c.request("POST", f"/risk/customers/{_seg(customer_id)}/rescore")

    def add_signal(self, customer_id: str, body: T.SignalIn) -> JSON:
        return self._c.request("POST", f"/risk/customers/{_seg(customer_id)}/signals", json=body)

    def history(self, customer_id: str) -> JSON:
        return self._c.request("GET", f"/risk/customers/{_seg(customer_id)}/history")

    def ownership(self, customer_id: str, threshold: Optional[float] = None) -> JSON:
        """Ownership / UBO graph: nodes, edges, effective ownership %, UBOs."""
        return self._c.request("GET", f"/risk/customers/{_seg(customer_id)}/ownership", params={"threshold": threshold})

    def add_ownership_edge(self, customer_id: str, body: T.EdgeIn) -> JSON:
        return self._c.request("POST", f"/risk/customers/{_seg(customer_id)}/ownership/edges", json=body)

    def screen_ownership(self, customer_id: str, node_ids: Optional[List[str]] = None) -> JSON:
        """Screen every node (1 search each); possible PEP / sanctions matches feed the customer's risk score."""
        return self._c.request("POST", f"/risk/customers/{_seg(customer_id)}/ownership/screen",
                               json={"node_ids": node_ids} if node_ids else None)


# ------------------------------------------------------------------ transaction monitoring
class TM(_Group):
    def upsert_customer(self, body: JSON) -> JSON:
        return self._c.request("POST", "/tm/customers", json=body)

    def upsert_account(self, body: JSON) -> JSON:
        return self._c.request("POST", "/tm/accounts", json=body)

    def upsert_loan(self, body: JSON) -> JSON:
        return self._c.request("POST", "/tm/loans", json=body)

    def upsert_counterparty(self, body: JSON) -> JSON:
        return self._c.request("POST", "/tm/counterparties", json=body)

    def send_transaction(self, txn: T.TxnIn, *, mode: Optional[str] = None,
                         idempotency_key: Optional[str] = None) -> JSON:
        """Score one transaction in real time (decision: allow / review / block)."""
        h = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        return self._c.request("POST", "/tm/transactions", json=txn, params={"mode": mode}, headers=h)

    def send_transactions(self, txns: Iterable[T.TxnIn]) -> JSON:
        return self._c.request("POST", "/tm/transactions/batch", json={"transactions": list(txns)})

    def upload_csv(self, csv_text: Union[str, bytes]) -> JSON:
        data = csv_text.encode() if isinstance(csv_text, str) else csv_text
        return self._c.request("POST", "/tm/transactions/csv", content=data, headers={"Content-Type": "text/csv"})

    def list_transactions(self, customer_id: Optional[str] = None, account_id: Optional[str] = None,
                          page: int = 1) -> JSON:
        return self._c.request("GET", "/tm/transactions", params={"customer_id": customer_id,
                                                                   "account_id": account_id, "page": page})

    def list_alerts(self, status: Optional[str] = None, rule: Optional[str] = None,
                    customer_id: Optional[str] = None, visibility: Optional[str] = None, page: int = 1) -> JSON:
        return self._c.request("GET", "/tm/alerts", params={"status": status, "rule": rule,
                                                             "customer_id": customer_id, "visibility": visibility,
                                                             "page": page})

    def get_alert(self, alert_id: str) -> JSON:
        return self._c.request("GET", f"/tm/alerts/{_seg(alert_id)}")

    def decide_alert(self, alert_id: str, body: T.TmDecisionIn) -> JSON:
        return self._c.request("POST", f"/tm/alerts/{_seg(alert_id)}/decision", json=body)

    def list_rules(self) -> JSON:
        return self._c.request("GET", "/tm/rules")

    def get_rule(self, rule_id: str) -> JSON:
        return self._c.request("GET", f"/tm/rules/{_seg(rule_id)}")

    def create_rule(self, body: T.CustomRuleIn) -> JSON:
        return self._c.request("POST", "/tm/rules", json=body)

    def update_rule(self, rule_id: str, body: T.RuleIn) -> JSON:
        return self._c.request("PUT", f"/tm/rules/{_seg(rule_id)}", json=body)

    def rule_versions(self, rule_id: str) -> JSON:
        return self._c.request("GET", f"/tm/rules/{_seg(rule_id)}/versions")

    def validate_rule(self, body: T.ValidateIn) -> JSON:
        return self._c.request("POST", "/tm/rules/validate", json=body)

    def backtest(self, body: T.BacktestIn) -> JSON:
        return self._c.request("POST", "/tm/backtests", json=body)

    def get_backtest(self, job_id: str) -> JSON:
        return self._c.request("GET", f"/tm/backtests/{_seg(job_id)}")

    def list_backtests(self) -> JSON:
        return self._c.request("GET", "/tm/backtests")

    def run_batch_rules(self, body: Optional[T.BatchRunIn] = None) -> JSON:
        return self._c.request("POST", "/tm/batch/run", json=body or {})

    def report_ctr(self, month: str, fmt: str = "json", exclude_below_inr: Optional[float] = None) -> Any:
        return self._c.request("GET", "/tm/reports/ctr", params={"month": month, "format": fmt,
                                                                  "exclude_below_inr": exclude_below_inr},
                               raw=fmt != "json")

    def report_cbwtr(self, month: str, fmt: str = "json") -> Any:
        return self._c.request("GET", "/tm/reports/cbwtr", params={"month": month, "format": fmt}, raw=fmt != "json")

    def report_queue(self, report: Optional[str] = None, period: Optional[str] = None) -> JSON:
        return self._c.request("GET", "/tm/reports/queue", params={"report": report, "period": period})

    def create_str(self, body: T.StrIn) -> JSON:
        return self._c.request("POST", "/tm/str", json=body)

    def get_str(self, str_id: str) -> JSON:
        return self._c.request("GET", f"/tm/str/{_seg(str_id)}")

    def str_finnet_zip(self, str_id: str) -> bytes:
        return self._c.request("GET", f"/tm/str/{_seg(str_id)}/finnet.zip", raw=True)

    def str_goaml_xml(self, str_id: str, fiu: Optional[str] = None, rentity_id: Optional[str] = None) -> bytes:
        return self._c.request("GET", f"/tm/str/{_seg(str_id)}/goaml.xml", params={"fiu": fiu, "rentity_id": rentity_id},
                               raw=True)

    def add_list_entries(self, name: str, body: T.ListEntriesIn) -> JSON:
        return self._c.request("POST", f"/tm/lists/{_seg(name)}", json=body)

    def summary(self) -> JSON:
        return self._c.request("GET", "/tm/summary")


# ------------------------------------------------------------------ AI forensics, adverse media, reporting
class AI(_Group):
    def review_hit(self, body: T.ReviewIn) -> JSON:
        """AI suggestion for a screening hit (a suggestion only; a person decides)."""
        return self._c.request("POST", "/ai/review", json=body)

    def narrative(self, body: T.NarrativeIn) -> JSON:
        return self._c.request("POST", "/ai/narrative", json=body)

    def qa_flags(self, status: Optional[str] = None) -> JSON:
        return self._c.request("GET", "/ai/qa/flags", params={"status": status})

    def governance(self, period: str, fmt: str = "json") -> Any:
        return self._c.request("GET", f"/ai/governance/{_seg(period)}", params={"format": fmt}, raw=fmt != "json")


class Media(_Group):
    def check(self, body: T.CheckIn) -> JSON:
        return self._c.request("POST", "/media/check", json=body)

    def get_check(self, check_id: str) -> JSON:
        return self._c.request("GET", f"/media/checks/{_seg(check_id)}")

    def list_items(self, subject: Optional[str] = None, case_id: Optional[str] = None,
                   linked: Optional[str] = None, page: int = 1) -> JSON:
        return self._c.request("GET", "/media/items", params={"subject": subject, "case_id": case_id,
                                                               "linked": linked, "page": page})

    def decide_item(self, item_id: str, body: T.MediaDecisionIn) -> JSON:
        return self._c.request("POST", f"/media/items/{_seg(item_id)}/decision", json=body)


class Reporting(_Group):
    def mis(self, since: Optional[str] = None, until: Optional[str] = None, module: Optional[str] = None,
            granularity: str = "day") -> JSON:
        """Compliance MIS for a date range: screenings, hit and false-positive rates, alerts, SLA, risk mix."""
        return self._c.request("GET", "/reporting/mis", params={"since": since, "until": until, "module": module,
                                                                 "granularity": granularity})



# ------------------------------------------------------------------ screening rules + entities
class Rules(_Group):
    def list(self) -> JSON:
        """Your screening rules and rule engine settings."""
        return self._c.request("GET", "/rules")

    def test(self, body: T.TestIn) -> JSON:
        """Try the rule engine on a sample subject and record (no search, no usage)."""
        return self._c.request("POST", "/rules/test", json=body)


class Entities(_Group):
    def list(self, q: Optional[str] = None, type: Optional[str] = None, outcome: Optional[str] = None,
             monitored: Optional[bool] = None, page: int = 1, per_page: int = 50) -> JSON:
        """Entities your organisation has screened, with their latest outcome: {items, total, page, per_page}."""
        return self._c.request("GET", "/entities", params={"q": q, "type": type, "outcome": outcome,
                                                            "monitored": monitored, "page": page,
                                                            "per_page": per_page})

    def get(self, entity_id: str) -> JSON:
        """One entity with its screening timeline."""
        return self._c.request("GET", f"/entities/{_seg(entity_id)}")

    def delta(self, entity_id: str) -> JSON:
        """Re-screen an entity and compare with its last result (1 search)."""
        return self._c.request("POST", f"/entities/{_seg(entity_id)}/delta")


# ------------------------------------------------------------------ court cases
class Legal(_Group):
    """Court cases naming a similar party. Results are possible matches for review, not findings.

    Paid accounts get names, courts, case numbers and dates (one legal search per query per day; later pages of
    the same query are free). Accounts without a search allowance or credits get a locked result: the match band and
    a count band ("0", "1-2", "3-9", "10+") for the name only, filters and sources ignored
    (`result["locked"] is True`)."""

    def search(self, name: str, *, type: str = "any", state: Optional[str] = None, district: Optional[str] = None,
               court: Optional[str] = None, level: Optional[str] = None, status: Optional[str] = None,
               year_from: Optional[int] = None, year_to: Optional[int] = None, case_type: Optional[str] = None,
               act: Optional[str] = None, section: Optional[str] = None, sources: Optional[List[str]] = None,
               page: int = 1, page_size: int = 25) -> JSON:
        """Search court cases by party name (3+ letters or digits). level: district | high | supreme | tribunal;
        status: pending | disposed; sources: court_orders | court_judgments | district_courts | court_records (paid accounts only). page 1-10,
        page_size 1-50."""
        body: T.LegalSearchIn = _clean({  # type: ignore[assignment]
            "name": name, "type": type, "state": state, "district": district, "court": court, "level": level,
            "status": status, "year_from": year_from, "year_to": year_to, "case_type": case_type, "act": act,
            "section": section, "sources": sources, "page": page, "page_size": page_size})
        return self._c.request("POST", "/legal/search", json=body)

    def get_case(self, case_id: str) -> JSON:
        """One case: parties, court, dates, acts and sections, status and source. Free for a case already
        returned to you in a paid search."""
        return self._c.request("GET", f"/legal/cases/{_seg(case_id)}")

    def courts(self, state: Optional[str] = None) -> JSON:
        """States (and for one state, its districts and courts) to filter court-case searches by."""
        return self._c.request("GET", "/legal/courts", params={"state": state})


# ------------------------------------------------------------------ client
class RedThread:
    """RedThread API client.

    api_key      `rt_live_...` or `rt_test_...` (test keys hit a sandbox: invented data, no usage). Defaults to
                 the REDTHREAD_API_KEY environment variable. Keep it on your server; never ship it to a browser.
    base_url     defaults to REDTHREAD_BASE_URL or https://api.redthreadrisk.com/rt/v1 (https only; plain http is
                 accepted for localhost)
    timeout      seconds per request (default 30)
    max_retries  retries on 429, 5xx and connection errors (default 2). Reads (GET) are retried on all three;
                 writes only on 429, which the API returns before doing any work.
    http         an httpx.Client to use instead of the built-in one (proxies, mTLS, tests)
    """

    def __init__(self, api_key: Optional[str] = None, *, base_url: Optional[str] = None, timeout: float = 30.0,
                 max_retries: int = 2, http: Optional[httpx.Client] = None):
        self.api_key = api_key or os.environ.get("REDTHREAD_API_KEY")
        if not self.api_key:
            raise ValueError("Pass api_key or set REDTHREAD_API_KEY.")
        base = (base_url or os.environ.get("REDTHREAD_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.base_url = check_base_url(base)
        self.max_retries = max(0, int(max_retries))
        self._own = http is None
        self._http = http or httpx.Client(timeout=timeout)
        self._sleep: Callable[[float], None] = time.sleep
        self.cases = Cases(self)
        self.monitors = Monitors(self)
        self.alerts = Alerts(self)
        self.batch = Batch(self)
        self.casework = Casework(self)
        self.risk = Risk(self)
        self.tm = TM(self)
        self.ai = AI(self)
        self.media = Media(self)
        self.reporting = Reporting(self)
        self.rules = Rules(self)
        self.entities = Entities(self)
        self.legal = Legal(self)

    def __repr__(self) -> str:      # never print the key
        return f"RedThread(base_url={self.base_url!r})"

    # -------------------------------------------------------------- top-level endpoints
    def search(self, name: str, *, type: str = "any", country: Optional[str] = None, dob: Optional[str] = None,
               nationality: Optional[str] = None, identifiers: Optional[Dict[str, str]] = None,
               broad: Optional[bool] = None, sources: Optional[List[str]] = None,
               include: Optional[List[str]] = None, **details: Any) -> AnySearchResult:
        """Quick name search (1 search). Results are possible matches for a person to review.

        Accounts without a search allowance get a locked result (`result["locked"] is True`): match strength and
        counts only. Check with `redthreadrisk.is_locked(result)`. `sources`: only these lists (ids from
        `sources()`). `include=["legal"]` adds court cases (`result["legal"]`, paid like `legal.search`). Extra
        keyword arguments (gender, address, phone, email) are sent as subject details for your screening rules."""
        body: T.SearchIn = _clean({"name": name, "type": type, "country": country, "dob": dob,  # type: ignore
                                   "nationality": nationality, "identifiers": identifiers, "broad": broad,
                                   "sources": sources, "include": include, **details})
        return self.request("POST", "/search", json=body)

    def advanced_search(self, body: T.AdvSearchIn) -> AnySearchResult:
        """Name search with filters (vessel / aircraft types, list categories, countries...). Can be locked too."""
        return self.request("POST", "/screening/search", json=body)

    def coverage(self) -> JSON:
        """Sources, countries and categories covered."""
        return self.request("GET", "/coverage")

    def sources(self, *, country: Optional[str] = None, category: Optional[str] = None,
                q: Optional[str] = None) -> JSON:
        """The full source catalogue (not charged): {total, sources: [{id, name, publisher, country, category,
        records, last_refresh, ...}], court_sources}. Pass ids as `sources` to `search` to target lists."""
        return self.request("GET", "/sources", params={"country": country, "category": category, "q": q})

    # -------------------------------------------------------------- pagination
    def paginate(self, list_method: Callable[..., JSON], **params: Any) -> Iterator[JSON]:
        """Iterate every item of a paged list method ({items, total, page}), fetching pages as needed.

            for alert in rt.paginate(rt.alerts.list, status="open"):
                ...
        """
        page = int(params.pop("page", 1) or 1)
        seen = 0
        while True:
            res = list_method(page=page, **params) or {}
            items = res.get("items") or []
            for it in items:
                yield it
            seen += len(items)
            total = res.get("total")
            if not items or (isinstance(total, int) and seen >= total):
                return
            page += 1

    # -------------------------------------------------------------- transport
    def request(self, method: str, path: str, *, params: Optional[dict] = None, json: Any = None,
                content: Optional[bytes] = None, headers: Optional[dict] = None, raw: bool = False) -> Any:
        """Call any /rt/v1 path. Returns parsed JSON, or bytes when raw=True."""
        method = method.upper()
        url = self.base_url + (path if path.startswith("/") else "/" + path)
        h = {"User-Agent": USER_AGENT, "Accept": "*/*" if raw else "application/json", **(headers or {}),
             "Authorization": f"Bearer {self.api_key}"}
        attempt = 0
        while True:
            try:
                r = self._http.request(method, url, params=_clean(params), json=json, content=content, headers=h)
            except httpx.TransportError as e:
                if method in IDEMPOTENT and attempt < self.max_retries:
                    attempt += 1
                    self._sleep(self._backoff(attempt, None))
                    continue
                raise APIConnectionError(f"{type(e).__name__}: {e}") from e
            if r.status_code < 400:
                if raw:
                    return r.content
                return r.json() if r.content else None
            retryable = r.status_code in RETRY_STATUSES and (method in IDEMPOTENT or r.status_code == 429)
            if retryable and attempt < self.max_retries:
                attempt += 1
                self._sleep(self._backoff(attempt, r.headers.get("retry-after")))
                continue
            raise self._error(r)

    @staticmethod
    def _backoff(attempt: int, retry_after: Optional[str]) -> float:
        if retry_after:
            try:
                return max(0.0, min(float(retry_after), MAX_RETRY_DELAY))
            except ValueError:
                pass
        return min(0.5 * 2 ** (attempt - 1), MAX_RETRY_DELAY) * (0.75 + random.random() * 0.5)

    @staticmethod
    def _error(r: httpx.Response) -> RedThreadError:
        try:
            body = r.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        err = body.get("error") if isinstance(body.get("error"), dict) else {}
        if not err and isinstance(body.get("detail"), (str, list)):
            err = {"code": "error", "message": str(body["detail"])}
        cls = for_status(r.status_code)
        return cls(r.status_code, err.get("code") or "error", err.get("message") or r.reason_phrase, body,
                   {k.lower(): v for k, v in r.headers.items()})

    def close(self) -> None:
        if self._own:
            self._http.close()

    def __enter__(self) -> "RedThread":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


__all__ = ["RedThread", "DEFAULT_BASE_URL", "USER_AGENT"]

"""Unit tests with httpx.MockTransport: no network. All names are invented."""
from __future__ import annotations

import json

import httpx
import pytest

import redthreadrisk
from redthreadrisk import (APIConnectionError, AuthenticationError, InternalServerError, NotFoundError,
                           PaymentRequiredError, RateLimitError, RedThread, ValidationError, is_locked)

KEY = "rt_test_" + "0" * 24
BASE = "https://api.example.test/rt/v1"


def make(handler, **kw):
    rt = RedThread(KEY, base_url=BASE, http=httpx.Client(transport=httpx.MockTransport(handler)), **kw)
    rt._sleep = lambda s: sleeps.append(s)  # type: ignore[assignment]
    return rt


sleeps: list = []


@pytest.fixture(autouse=True)
def _reset():
    sleeps.clear()


def err(status, code, message="x", headers=None, **extra):
    return httpx.Response(status, json={"error": {"code": code, "message": message, **extra}}, headers=headers)


# ------------------------------------------------------------------ auth + headers
def test_auth_header_user_agent_and_body():
    seen = {}

    def h(req: httpx.Request):
        seen["auth"] = req.headers["authorization"]
        seen["ua"] = req.headers["user-agent"]
        seen["url"] = str(req.url)
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"search_id": "srch_1", "results": [], "counts": {"strong": 0, "possible": 0}})

    res = make(h).search("Invented Trading LLC", type="company", country="IN")
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["ua"] == f"redthreadrisk-python/{redthreadrisk.__version__}"
    assert seen["url"] == BASE + "/search"
    assert seen["body"] == {"name": "Invented Trading LLC", "type": "company", "country": "IN"}
    assert not is_locked(res)


def test_caller_headers_cannot_override_auth():
    seen = {}

    def h(req):
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json={})

    make(h).request("GET", "/coverage", headers={"Authorization": "Bearer other"})
    assert seen["auth"] == f"Bearer {KEY}"


def test_env_key_and_missing_key(monkeypatch):
    monkeypatch.setenv("REDTHREAD_API_KEY", KEY)
    monkeypatch.delenv("REDTHREAD_BASE_URL", raising=False)
    rt = RedThread()
    assert rt.api_key == KEY and rt.base_url == "https://api.redthreadrisk.com/rt/v1"
    assert KEY not in repr(rt)
    monkeypatch.delenv("REDTHREAD_API_KEY")
    with pytest.raises(ValueError):
        RedThread()


@pytest.mark.parametrize("url", ["http://api.example.test/rt/v1", "ftp://x", "api.example.test"])
def test_rejects_non_https_base_url(url):
    with pytest.raises(ValueError):
        RedThread(KEY, base_url=url)


@pytest.mark.parametrize("url", ["http://localhost:8000/rt/v1", "http://127.0.0.1/rt/v1", "https://x.test/rt/v1"])
def test_allows_https_and_localhost(url):
    assert RedThread(KEY, base_url=url).base_url == url


def test_path_ids_are_encoded_and_none_params_dropped():
    seen = {}

    def h(req):
        seen["path"] = req.url.raw_path.decode()
        return httpx.Response(200, json={})

    make(h).risk.get_by_external_id("CUST/42 a")
    assert seen["path"] == "/rt/v1/risk/customers/by-external/CUST%2F42%20a"
    make(h).alerts.list()
    assert seen["path"] == "/rt/v1/alerts?page=1"


# ------------------------------------------------------------------ locked results + 402
LOCKED = {"search_id": "srch_9", "locked": True, "subject_kind": "company", "counts": {"strong": 1, "possible": 2},
          "by_strength": {"strong": 1, "possible": 2}, "rows": [{"match": "strong", "removed": False, "has": []}],
          "records": 3, "sources": 2, "unlock": {"credits": 1, "sku": "report_company",
                                                 "price": {"amount": 1, "currency": "USD", "gst_included": True}},
          "caps": {"day_left": 2, "month_left": 9}}


def test_locked_search_result():
    res = make(lambda req: httpx.Response(200, json=LOCKED)).search("Placeholder Exports Ltd")
    assert is_locked(res)
    assert res["counts"] == {"strong": 1, "possible": 2}
    assert "results" not in res


@pytest.mark.parametrize("code", ["free_search_limit", "insufficient_credits", "limit_reached", "not_entitled"])
def test_402_payment_required(code):
    rt = make(lambda req: err(402, code, "Buy a report or credits to keep searching.", upgrade_url="/app/billing"))
    with pytest.raises(PaymentRequiredError) as e:
        rt.search("Placeholder Exports Ltd")
    assert e.value.status == 402 and e.value.code == code
    assert e.value.upgrade_url == "https://redthreadrisk.com/app/billing"
    assert sleeps == []                     # never retried


def test_402_absolute_upgrade_url_kept():
    rt = make(lambda req: err(402, "limit_reached", upgrade_url="https://redthreadrisk.com/pricing"))
    with pytest.raises(PaymentRequiredError) as e:
        rt.cases.get("case_1")
    assert e.value.upgrade_url == "https://redthreadrisk.com/pricing"


# ------------------------------------------------------------------ error mapping
@pytest.mark.parametrize("status,cls", [(400, ValidationError), (401, AuthenticationError), (404, NotFoundError),
                                        (422, ValidationError), (500, InternalServerError)])
def test_error_mapping(status, cls):
    rt = make(lambda req: err(status, "some_code", "Plain message"), max_retries=0)
    with pytest.raises(cls) as e:
        rt.cases.get("case_1")
    assert e.value.code == "some_code" and e.value.message == "Plain message" and e.value.status == status


def test_fastapi_detail_and_non_json_errors():
    rt = make(lambda req: httpx.Response(422, json={"detail": [{"loc": ["body", "name"]}]}))
    with pytest.raises(ValidationError):
        rt.search("x")
    rt = make(lambda req: httpx.Response(418, text="teapot"))
    with pytest.raises(redthreadrisk.RedThreadError) as e:
        rt.coverage()
    assert e.value.status == 418 and e.value.code == "error"


# ------------------------------------------------------------------ retries
def test_retries_get_honouring_retry_after():
    calls = []

    def h(req):
        calls.append(1)
        if len(calls) < 3:
            return err(429, "rate_limited", headers={"Retry-After": "3"})
        return httpx.Response(200, json={"ok": True})

    assert make(h).coverage() == {"ok": True}
    assert len(calls) == 3 and sleeps == [3.0, 3.0]


def test_retry_after_is_capped():
    calls = []

    def h(req):
        calls.append(1)
        return err(429, "rate_limited", headers={"Retry-After": "3600"}) if len(calls) == 1 else httpx.Response(200)

    make(h).coverage()
    assert sleeps == [30.0]


def test_gives_up_and_raises_rate_limit_error():
    rt = make(lambda req: err(429, "rate_limited", headers={"Retry-After": "1"}), max_retries=1)
    with pytest.raises(RateLimitError) as e:
        rt.coverage()
    assert e.value.retry_after == 1.0 and len(sleeps) == 1


def test_post_retried_on_429_but_not_on_5xx():
    calls = []

    def h(req):
        calls.append(1)
        return err(429, "rate_limited", headers={"Retry-After": "0"}) if len(calls) == 1 else \
            httpx.Response(200, json={"id": "case_1"})

    assert make(h).cases.create({"subject": {"name": "Asha Imaginary"}})["id"] == "case_1"
    calls.clear()
    rt = make(lambda req: (calls.append(1), err(503, "unavailable"))[1])
    with pytest.raises(InternalServerError):
        rt.cases.create({"subject": {"name": "Asha Imaginary"}})
    assert len(calls) == 1


def test_get_retried_on_5xx_with_backoff():
    calls = []

    def h(req):
        calls.append(1)
        return err(502, "bad_gateway") if len(calls) == 1 else httpx.Response(200, json={})

    make(h).coverage()
    assert len(calls) == 2 and len(sleeps) == 1 and 0 < sleeps[0] <= 1


def test_connection_errors():
    calls = []

    def h(req):
        calls.append(1)
        raise httpx.ConnectError("boom", request=req)

    with pytest.raises(APIConnectionError) as e:
        make(h, max_retries=2).coverage()
    assert len(calls) == 3 and e.value.status == 0
    calls.clear()
    with pytest.raises(APIConnectionError):
        make(h).search("x")                  # POST: not retried
    assert len(calls) == 1


# ------------------------------------------------------------------ pagination + files + new endpoints
def test_paginate():
    pages = {1: ["a", "b"], 2: ["c", "d"], 3: ["e"]}
    seen = []

    def h(req):
        p = int(req.url.params["page"])
        seen.append((p, req.url.params.get("status")))
        return httpx.Response(200, json={"items": pages.get(p, []), "total": 5, "page": p})

    rt = make(h)
    assert list(rt.paginate(rt.alerts.list, status="open")) == ["a", "b", "c", "d", "e"]
    assert seen == [(1, "open"), (2, "open"), (3, "open")]


def test_paginate_stops_on_empty_page_without_total():
    def h(req):
        p = int(req.url.params["page"])
        return httpx.Response(200, json={"items": ["x"] if p == 1 else []})

    rt = make(h)
    assert list(rt.paginate(rt.entities.list)) == ["x"]


def test_raw_bytes_and_report_params():
    seen = {}

    def h(req):
        seen["url"] = str(req.url)
        seen["accept"] = req.headers["accept"]
        return httpx.Response(200, content=b"%PDF-1.7")

    assert make(h).cases.report("case_1", type="summary", format="xlsx") == b"%PDF-1.7"
    assert seen["url"] == BASE + "/cases/case_1/report?type=summary&format=xlsx"
    assert seen["accept"] == "*/*"


def test_monitor_update_and_entity_delta():
    seen = []

    def h(req):
        seen.append((req.method, req.url.path, req.content and json.loads(req.content)))
        return httpx.Response(200, json={})

    rt = make(h)
    rt.monitors.update("mon_1", frequency="weekly")
    rt.entities.delta("ent_1")
    rt.rules.test({"subject": {"name": "Asha Imaginary"}, "record": {"name": "Asha Imaginary"}})
    assert seen[0] == ("PATCH", "/rt/v1/monitors/mon_1", {"frequency": "weekly"})
    assert seen[1][:2] == ("POST", "/rt/v1/entities/ent_1/delta")
    assert seen[2][:2] == ("POST", "/rt/v1/rules/test")


def test_context_manager_closes_own_client():
    with RedThread(KEY) as rt:
        assert rt.base_url.startswith("https://")
    assert rt._http.is_closed


def test_put_not_retried_on_5xx():
    calls = []
    rt = make(lambda req: (calls.append(req.method), err(502, "bad_gateway"))[1])
    with pytest.raises(InternalServerError):
        rt.tm.update_rule("rule_1", {"enabled": True})  # type: ignore[typeddict-item]
    assert calls == ["PUT"]


# ------------------------------------------------------------------ court cases + source catalogue
def test_legal_search_get_case_courts_and_sources():
    seen = []

    def h(req: httpx.Request):
        seen.append((req.method, str(req.url), json.loads(req.content) if req.content else None))
        if req.url.path.endswith("/legal/search"):
            return httpx.Response(200, json={"results": [{"case_id": "lc_AbCdEfGhIjKlMnOpQrStUvWx"}], "total": 1, "page": 1})
        return httpx.Response(200, json={"ok": True})

    rt = make(h)
    out = rt.legal.search("Invented Party Name", state="Demo State", level="district", year_from=2020,
                          sources=["district_courts"], page=2, page_size=50)
    assert out["total"] == 1
    assert seen[0] == ("POST", BASE + "/legal/search",
                       {"name": "Invented Party Name", "type": "any", "state": "Demo State", "level": "district",
                        "year_from": 2020, "sources": ["district_courts"], "page": 2, "page_size": 50})
    rt.legal.get_case("lc_abc/../x")
    assert seen[1][1] == BASE + "/legal/cases/lc_abc%2F..%2Fx"
    rt.legal.courts(state="Demo State")
    assert seen[2][1] == BASE + "/legal/courts?state=Demo+State"
    rt.legal.courts()
    assert seen[3][1] == BASE + "/legal/courts"
    rt.sources(country="IN")
    assert seen[4][:2] == ("GET", BASE + "/sources?country=IN")
    rt.search("Invented Trading LLC", sources=["SRC9001"], include=["legal"])
    assert seen[5][2] == {"name": "Invented Trading LLC", "type": "any", "sources": ["SRC9001"], "include": ["legal"]}


def test_legal_locked_result_and_402():
    def h(req):
        if req.url.path.endswith("/legal/search"):
            return httpx.Response(200, json={"locked": True, "available": True, "match_band": "strong",
                                             "count_band": "1-2"})
        return err(402, "insufficient_credits", upgrade_url="/app/billing")

    rt = make(h)
    assert is_locked(rt.legal.search("Invented Party Name"))
    with pytest.raises(PaymentRequiredError) as e:
        rt.legal.get_case("lc_AbCdEfGhIjKlMnOpQrStUvWx")
    assert e.value.code == "insufficient_credits"

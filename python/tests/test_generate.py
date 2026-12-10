"""The OpenAPI sanitizer in scripts/generate_types.py (runs only inside the SDK repository checkout)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "generate_types.py"
pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="scripts/ not present (installed package)")


@pytest.fixture(scope="module")
def gen():
    spec = importlib.util.spec_from_file_location("generate_types", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _doc():
    bearer = [{"HTTPBearer": []}]
    ref = {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/pkg__saas__tm__api__DecisionIn"}}}}
    return {
        "openapi": "3.1.0",
        "info": {"title": "x", "version": "1.0", "description": "rate limits: trial 10/min"},
        "servers": [{"url": "/rt/v1"}, {"url": "https://staging.example.test"}],
        "paths": {
            "/search": {"post": {"security": bearer, "summary": "cash > ₹10 lakh", "requestBody": ref}},
            "/risk/customers": {"get": {"tags": ["risk"]}},                       # allow-listed prefix
            "/secret/thing": {"get": {}},                                        # no auth: dropped
            "/internal/jobs": {"post": {"security": bearer}},                    # internal path: dropped
            "/flagged": {"get": {"security": bearer, "x-internal": True}},       # dropped
        },
        "components": {"schemas": {
            "pkg__saas__tm__api__DecisionIn": {"type": "object", "properties": {"decision": {"type": "string"}}},
            "Orphan": {"type": "object"},
        }, "securitySchemes": {"HTTPBearer": {"type": "http", "scheme": "bearer"}, "Other": {"type": "apiKey"}}},
    }


def test_sanitize(gen):
    s = gen.sanitize(_doc(), verbose=False)
    assert s["servers"] == [{"url": "https://api.redthreadrisk.com/rt/v1"}]
    assert sorted(s["paths"]) == ["/risk/customers", "/search"]
    assert s["paths"]["/risk/customers"]["get"]["security"] == [{"HTTPBearer": []}]
    assert list(s["components"]["schemas"]) == ["TmDecisionIn"]
    assert list(s["components"]["securitySchemes"]) == ["HTTPBearer"]
    assert s["paths"]["/search"]["post"]["summary"] == "cash > ₹1M"
    text = json.dumps(s)
    assert "__saas__" not in text and "trial" not in text.lower()


def test_sanitize_is_idempotent(gen):
    once = gen.sanitize(_doc(), verbose=False)
    assert gen.sanitize(once, verbose=False) == once


def test_fails_on_leftover_internal_text(gen):
    d = _doc()
    d["paths"]["/search"]["post"]["description"] = "contact ops@example.org for access"
    with pytest.raises(SystemExit):
        gen.sanitize(d, verbose=False)


@pytest.mark.parametrize("old,new", [("pkg__saas__routes__PartyIn", "PartyIn"), ("pkg__saas__risk__routes__PartyIn",
                                     "RiskPartyIn"), ("pkg__saas__media__routes__RelatedIn", "MediaRelatedIn"),
                                     ("TmDecisionIn", "TmDecisionIn")])
def test_clean_names(gen, old, new):
    assert gen.clean(old) == new


def test_lakh_to_international(gen):
    assert gen._lakh("₹10 lakh and ₹5 lakh, ₹2 crore") == "₹1M and ₹500K, ₹20M"


def test_committed_snapshot_is_clean(gen):
    snap = json.loads((SCRIPT.parents[1] / "openapi.json").read_text())
    assert gen.sanitize(snap, verbose=False) == snap


def test_external_denylist(gen, tmp_path, monkeypatch):
    deny = tmp_path / "deny.txt"
    deny.write_text("# comment\nzebra-host\n")
    monkeypatch.setenv(gen.DENYLIST_ENV, str(deny))
    d = _doc()
    d["paths"]["/search"]["post"]["description"] = "served by zebra-host"
    with pytest.raises(SystemExit):
        gen.sanitize(d, verbose=False)

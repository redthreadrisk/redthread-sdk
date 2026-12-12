"""Snapshot the public OpenAPI document and regenerate the SDKs' request types from it.

    python scripts/generate_types.py                 # from the live API (the default source)
    python scripts/generate_types.py openapi.json    # from a local file or another URL
    python scripts/generate_types.py --check         # fail if the committed files are out of date

Steps:
  1. load the document,
  2. sanitize it (see `sanitize`): keep only key-authenticated public operations, one public server URL, clean
     schema names, public-safe wording; fail on anything that still looks internal,
  3. write openapi.json, python/redthreadrisk/types.py (TypedDicts) and js/src/types.ts (interfaces).

Paths are relative to the SDK root (the directory above this script). Standard library only.
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

SDK = Path(__file__).resolve().parents[1]
PUBLIC_SERVER = "https://api.redthreadrisk.com/rt/v1"
LIVE_SPEC = PUBLIC_SERVER + "/openapi.json"
SKIP_TYPES = {"HTTPValidationError", "ValidationError"}       # FastAPI's 422 shapes: not request bodies
BEARER = "HTTPBearer"

# Every operation under /rt/v1 authenticates with the API key. Some routers accept the key through a dependency
# that does not declare a security scheme in the document, so an operation without a declared scheme is kept only
# when its path starts with one of these prefixes (each checked in the API source: key-accepting auth dependency).
# Anything else without a declared bearer scheme is dropped and printed. Fail closed.
KEY_AUTH_PREFIXES = (
    "/casework/", "/risk/", "/screening/search", "/batch", "/reporting/", "/rules", "/entities",
)
# Never public, whatever the document says.
INTERNAL_PATH = re.compile(r"(^|/)(internal|admin|ops|debug|cron|_)(/|$)", re.I)

DESCRIPTION = """Screen people and companies against sanctions, enforcement, defaulter and PEP lists from 1,100+ sources.

Authenticate with `Authorization: Bearer <key>`. Keys starting `rt_test_` hit a sandbox with invented data and no
usage (try names containing "sanction" or "sandbox"). Rate limits are per key and reported in `X-RateLimit-Limit`,
`X-RateLimit-Remaining` and `X-RateLimit-Reset`; a 429 carries `Retry-After`. Errors are
`{"error": {"code", "message", ...}}`. 402 means the plan does not include the action or a limit was reached; the
error carries `upgrade_url`. Accounts without a search allowance get a locked search result: match strength and
counts only, unlocked from the dashboard.

Matches are possible matches for review, not findings: **strong** (90+ on a calibrated 0-100 scale) or
**possible** (80-89); weaker similarities are not returned.
"""

# Fails the run if found anywhere in the sanitized document (case-insensitive): copy rules, module-path names,
# internal paths and email addresses other than ours.
FORBIDDEN = re.compile(
    r"\btrial\b|7 days free|\bno card\b|lakh|crore|1,000\+|/internal\b"
    r"|[a-z0-9._%+-]+@(?!redthreadrisk\.com)[a-z0-9.-]+\.[a-z]{2,}",
    re.I,
)
# Extra patterns, one regex per line, from a file kept outside this repository: the path in RT_SDK_DENYLIST, else
# ../scripts/sdk_denylist.txt next to the SDK directory when it exists (the private monorepo layout).
DENYLIST_ENV = "RT_SDK_DENYLIST"
DENYLIST_DEFAULT = SDK.parent / "scripts" / "sdk_denylist.txt"


def _denylist() -> list:
    path = os.environ.get(DENYLIST_ENV) or (str(DENYLIST_DEFAULT) if DENYLIST_DEFAULT.exists() else "")
    if not path:
        return []
    lines = Path(path).read_text().splitlines()
    return [re.compile(x.strip(), re.I) for x in lines if x.strip() and not x.lstrip().startswith("#")]


def load(src: str) -> dict:
    if src.startswith(("http://", "https://")):
        req = urllib.request.Request(src, headers={"User-Agent": "redthreadrisk-sdk-generator"})
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - developer tool, fixed public URL by default
            return json.load(r)
    return json.loads(Path(src).read_text())


# ------------------------------------------------------------------ sanitize
LEAF_MODULES = {"routes", "api", "v1", "models", "schemas"}
ROOT_MODULES = {"", "saas", "app", "src", "routes", "api", "v1"}


def clean(name: str) -> str:
    """Schema names without module paths, so old and new API builds give the same names. FastAPI writes
    `<pkg>__<module>__...__<Name>` when two models share a name; the product module becomes a prefix:
    pkg__saas__tm__api__DecisionIn -> TmDecisionIn; pkg__saas__routes__PartyIn -> PartyIn;
    pkg__saas__media__routes__RelatedIn -> MediaRelatedIn; TmDecisionIn -> TmDecisionIn."""
    if "__" not in name:
        return name
    parts = [p for p in name.split("__") if p]
    base, mods = parts[-1], parts[:-1]
    while mods and mods[-1] in LEAF_MODULES:
        mods = mods[:-1]
    owner = mods[-1] if mods else ""
    if owner in ROOT_MODULES or len(mods) < 2:
        return base
    return owner[:1].upper() + owner[1:] + base


def _lakh(text: str) -> str:
    """Indian units to K / M / B: '10 lakh' -> '1M', '5 lakh' -> '500K', '2 crore' -> '20M'."""
    def fmt(n: float) -> str:
        for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
            if n >= div:
                v = n / div
                return (f"{v:.1f}".rstrip("0").rstrip(".")) + suf
        return f"{n:g}"

    def rep(m: re.Match) -> str:
        n = float(m.group(1).replace(",", "")) * (1e5 if m.group(2).lower() == "lakh" else 1e7)
        return fmt(n)
    return re.sub(r"(\d[\d,]*(?:\.\d+)?)\s*(lakh|crore)s?", rep, text, flags=re.I)


def _walk(node, fn):
    """Apply fn to every dict in the tree (in place)."""
    if isinstance(node, dict):
        fn(node)
        for v in node.values():
            _walk(v, fn)
    elif isinstance(node, list):
        for v in node:
            _walk(v, fn)


def _refs(node) -> set[str]:
    out: set[str] = set()

    def f(d):
        r = d.get("$ref")
        if isinstance(r, str) and r.startswith("#/components/schemas/"):
            out.add(r.rsplit("/", 1)[-1])
    _walk(node, f)
    return out


def _key_authenticated(path: str, op: dict) -> bool:
    if any(BEARER in s for s in op.get("security") or []):
        return True
    return path.startswith(KEY_AUTH_PREFIXES)


def sanitize(spec: dict, *, verbose: bool = True) -> dict:
    s = copy.deepcopy(spec)
    log = print if verbose else (lambda *a, **k: None)

    # servers: only the public one
    s["servers"] = [{"url": PUBLIC_SERVER}]
    s["info"] = {"title": "RedThread API", "version": str(s.get("info", {}).get("version") or "1.0"),
                 "description": DESCRIPTION}
    s.pop("x-internal", None)

    # operations: key-authenticated, public paths only
    paths = {}
    for path, item in (s.get("paths") or {}).items():
        if INTERNAL_PATH.search(path):
            log(f"  drop (internal path)        {path}")
            continue
        kept = {}
        for method, op in item.items():
            if method == "parameters" or not isinstance(op, dict):
                kept[method] = op
                continue
            tags = {str(t).lower() for t in op.get("tags") or []}
            if op.get("x-internal") or "internal" in tags or op.get("deprecated"):
                log(f"  drop (internal/deprecated)  {method.upper()} {path}")
                continue
            if not _key_authenticated(path, op):
                log(f"  drop (no key auth)          {method.upper()} {path}")
                continue
            op["security"] = [{BEARER: []}]
            kept[method] = op
        if any(k != "parameters" for k in kept):
            paths[path] = kept
    s["paths"] = paths
    s["security"] = [{BEARER: []}]

    # schema names without module paths; refs rewritten
    comps = s.setdefault("components", {})
    schemas = comps.get("schemas") or {}
    renamed: dict[str, str] = {}
    for old in schemas:
        new = clean(old)
        if new in renamed.values():
            raise SystemExit(f"schema name collision after cleaning: {old} -> {new}")
        renamed[old] = new
    comps["schemas"] = {renamed[k]: v for k, v in schemas.items()}
    left = [k for k in comps["schemas"] if "__" in k]
    if left:
        raise SystemExit(f"schema names still carry module paths: {left}")

    def fix(d):
        r = d.get("$ref")
        if isinstance(r, str) and r.startswith("#/components/schemas/"):
            d["$ref"] = "#/components/schemas/" + renamed.get(r.rsplit("/", 1)[-1], r.rsplit("/", 1)[-1])
        if d.get("title") in renamed:
            d["title"] = renamed[d["title"]]
        for k in ("summary", "description"):
            if isinstance(d.get(k), str):
                d[k] = _lakh(d[k])
    _walk(s, fix)

    # drop schemas nothing references any more
    while True:
        used = _refs(s["paths"]) | _refs(list(comps["schemas"].values()))
        unused = [k for k in comps["schemas"] if k not in used]
        if not unused:
            break
        for k in unused:
            log(f"  drop (unused schema)        {k}")
            del comps["schemas"][k]

    schemes = comps.setdefault("securitySchemes", {})
    schemes[BEARER] = {"type": "http", "scheme": "bearer",
                       "description": "Your RedThread API key: `rt_live_...` or `rt_test_...`"}
    for k in [k for k in schemes if k != BEARER]:
        del schemes[k]

    text = json.dumps(s, ensure_ascii=False)
    bad = sorted({m.group(0) for rx in [FORBIDDEN, *_denylist()] for m in rx.finditer(text)})
    if bad:
        raise SystemExit(f"sanitized document still contains: {bad}")
    if re.search(r'"url":\s*"(?!https://api\.redthreadrisk\.com/rt/v1")[^"]*"', json.dumps(s["servers"])):
        raise SystemExit("unexpected server URL")
    return s


# ------------------------------------------------------------------ types
def _py(s: dict) -> str:
    if "$ref" in s:
        return f'"{clean(s["$ref"].split("/")[-1])}"'
    if "anyOf" in s:
        parts = [x for x in s["anyOf"] if x.get("type") != "null"]
        alts = list(dict.fromkeys(_py(x) for x in parts)) or ["Any"]
        inner = alts[0] if len(alts) == 1 else "Union[" + ", ".join(alts) + "]"
        return f"Optional[{inner}]" if len(parts) < len(s["anyOf"]) else inner
    if "enum" in s:
        return "Literal[" + ", ".join(json.dumps(v) for v in s["enum"]) + "]"
    if "const" in s:
        return f"Literal[{json.dumps(s['const'])}]"
    t = s.get("type")
    if t == "string":
        return "str"
    if t == "integer":
        return "int"
    if t == "number":
        return "float"
    if t == "boolean":
        return "bool"
    if t == "array":
        return f"List[{_py(s.get('items') or {})}]"
    if t == "object":
        ap = s.get("additionalProperties")
        return f"Dict[str, {_py(ap) if isinstance(ap, dict) else 'Any'}]"
    return "Any"


def _ts(s: dict) -> str:
    if "$ref" in s:
        return clean(s["$ref"].split("/")[-1])
    if "anyOf" in s:
        return " | ".join(dict.fromkeys(_ts(x) for x in s["anyOf"]))
    if "enum" in s:
        return " | ".join(json.dumps(v) for v in s["enum"])
    if "const" in s:
        return json.dumps(s["const"])
    t = s.get("type")
    if t == "null":
        return "null"
    if t == "string":
        return "string"
    if t in ("integer", "number"):
        return "number"
    if t == "boolean":
        return "boolean"
    if t == "array":
        return f"Array<{_ts(s.get('items') or {})}>"
    if t == "object":
        ap = s.get("additionalProperties")
        return f"Record<string, {_ts(ap) if isinstance(ap, dict) else 'unknown'}>"
    return "unknown"


def _ident(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) else json.dumps(k)


def render(spec: dict) -> dict[Path, str]:
    schemas = {clean(k): v for k, v in spec["components"]["schemas"].items() if clean(k) not in SKIP_TYPES}
    ver = spec["info"].get("version")
    py = ['"""Request types for the RedThread public API. GENERATED by scripts/generate_types.py from the',
          f'OpenAPI document (API version {ver}); do not edit by hand."""',
          "from __future__ import annotations", "", "import sys",
          "from typing import Any, Dict, List, Literal, Optional, Union", "",
          "if sys.version_info >= (3, 11):", "    from typing import Required, TypedDict",
          "else:  # pragma: no cover", "    from typing_extensions import Required, TypedDict", "", ""]
    ts = ["// Request types for the RedThread public API. GENERATED by scripts/generate_types.py from the",
          f"// OpenAPI document (API version {ver}); do not edit by hand.", ""]
    for name, s in sorted(schemas.items()):
        props = s.get("properties") or {}
        req = set(s.get("required") or [])
        doc = (s.get("description") or s.get("title") or name).replace('"""', "'")
        py.append(f"# {doc.splitlines()[0][:100]}")
        py.append(f'{name} = TypedDict("{name}", {{')
        for k, v in props.items():
            t = _py(v)
            py.append(f"    {json.dumps(k)}: {'Required[' + t + ']' if k in req else t},")
        py += ["}, total=False)", "", ""]
        ts.append(f"export interface {name} {{")
        for k, v in props.items():
            ts.append(f"  {_ident(k)}{'' if k in req else '?'}: {_ts(v)};")
        ts += ["}", ""]
    return {
        SDK / "openapi.json": json.dumps(spec, indent=1, ensure_ascii=False) + "\n",
        SDK / "python" / "redthreadrisk" / "types.py": "\n".join(py).rstrip() + "\n",
        SDK / "js" / "src" / "types.ts": "\n".join(ts).rstrip() + "\n",
    }


def main(argv: list[str]) -> int:
    check = "--check" in argv
    args = [a for a in argv if not a.startswith("--")]
    src = args[0] if args else LIVE_SPEC
    print(f"source: {src}")
    spec = sanitize(load(src))
    files = render(spec)
    ops = sum(1 for p in spec["paths"].values() for m in p if m != "parameters")
    if check:
        stale = [str(p.relative_to(SDK)) for p, body in files.items() if not p.exists() or p.read_text() != body]
        if stale:
            print("out of date: " + ", ".join(stale))
            return 1
        print(f"up to date ({ops} operations)")
        return 0
    for p, body in files.items():
        p.write_text(body)
    print(f"{ops} operations, {len(spec['components']['schemas'])} schemas -> openapi.json, types.py, types.ts")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

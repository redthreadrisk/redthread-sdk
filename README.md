# RedThread SDKs

Official clients for the [RedThread](https://redthreadrisk.com) compliance API: screen people and companies
against sanctions, enforcement, defaulter and PEP lists from 1,100+ sources, monitor them, score customer risk,
map ownership, monitor transactions and report.

| Language | Package | Install | Source |
|---|---|---|---|
| Python 3.10+ | [`redthreadrisk`](https://pypi.org/project/redthreadrisk/) | `pip install redthreadrisk` | [`python/`](python/) |
| JavaScript / TypeScript (Node 18+, Deno, Bun) | [`redthreadrisk`](https://www.npmjs.com/package/redthreadrisk) | `npm install redthreadrisk` | [`js/`](js/) |

Both clients cover the same endpoints, handle locked search results and payment errors (HTTP 402) the same way,
and retry rate-limited and failed requests with backoff. The API key belongs on your server: never ship it to a
browser or mobile app.

Docs: [guides](https://redthreadrisk.com/docs) · [Python](https://redthreadrisk.com/docs/sdks/python) ·
[JavaScript](https://redthreadrisk.com/docs/sdks/javascript) · [API reference](https://redthreadrisk.com/docs/api)

## Repository layout

```
python/         the Python package (redthreadrisk), tests and examples
js/             the npm package (redthreadrisk), tests and examples
openapi.json    the public OpenAPI document the SDKs were built against
scripts/        generate_types.py: snapshots openapi.json and regenerates the request types
```

## Regenerating types

```bash
python scripts/generate_types.py            # from the live API document
python scripts/generate_types.py --check    # CI: fail if openapi.json or the types are out of date
```

The script keeps only public, key-authenticated operations and fails if anything else slips in.

## Releasing

Releases publish from GitHub Actions with PyPI Trusted Publishing and npm provenance; no tokens are stored.
Bump the version (`python/redthreadrisk/_version.py` or `js/package.json` plus `js/src/version.ts`), update
[CHANGELOG.md](CHANGELOG.md), then push a tag: `python-v0.1.0` or `js-v0.1.0`.

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). MIT licensed.

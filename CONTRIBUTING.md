# Contributing

Issues and pull requests are welcome at https://github.com/redthreadrisk/redthread-sdk.

## Development

Python (3.10+):

```bash
cd python
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
pytest
```

JavaScript (Node 18+):

```bash
cd js
npm ci
npm test            # builds, then runs node --test
npm run typecheck
```

## Guidelines

- Keep both clients in step: a new endpoint gets a method in Python and in JavaScript, with a test in each.
- Request types are generated: run `python scripts/generate_types.py` instead of editing `types.py` / `types.ts`.
- Tests never call the network; use `httpx.MockTransport` (Python) or a mock `fetch` (JavaScript).
- Example data must be obviously invented ("Invented Trading LLC", "Asha Placeholder").
- Never commit API keys.

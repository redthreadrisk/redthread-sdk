# Security

## Reporting a vulnerability

Email **security@redthreadrisk.com** with a description, steps to reproduce and the affected version. Please do
not open a public issue for security problems.

This covers the SDKs in this repository and the RedThread API they call. Please do not test against other
customers' data, run denial-of-service tests or use social engineering.

## Supported versions

Security fixes go into the latest release of each package.

## Using the SDKs safely

- Keep API keys on your server. Never put them in browser, mobile or desktop code, or in source control.
- Use `rt_test_` keys in development and CI; they reach a sandbox with invented data.
- Revoke a key in the dashboard as soon as you suspect it has leaked.
- The clients accept only `https://` base URLs (plain `http://` for localhost only).

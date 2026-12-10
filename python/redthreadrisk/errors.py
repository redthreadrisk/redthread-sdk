"""Errors raised by the client. Every API error has the shape {"error": {"code", "message", ...}}."""
from __future__ import annotations

from typing import Any, Dict, Optional
from urllib.parse import urljoin

SITE_URL = "https://redthreadrisk.com"


class RedThreadError(Exception):
    """An API error (4xx / 5xx). `code` is the stable machine code, `message` is plain English."""

    def __init__(self, status: int, code: str, message: str, body: Optional[dict] = None,
                 headers: Optional[dict] = None):
        super().__init__(f"{status} {code}: {message}" if status else f"{code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.body = body or {}
        self.headers = headers or {}

    @property
    def details(self) -> Dict[str, Any]:
        """The `error` object of the response: {code, message, ...extra}."""
        err = (self.body or {}).get("error")
        return err if isinstance(err, dict) else {}


class APIConnectionError(RedThreadError):
    """The request got no HTTP response (DNS, TLS, connection reset, timeout). `status` is 0."""

    def __init__(self, message: str):
        super().__init__(0, "connection_error", message)


class AuthenticationError(RedThreadError):
    """401: missing, invalid or revoked API key."""


class PermissionDeniedError(RedThreadError):
    """403: the key or your role may not do this."""


class PaymentRequiredError(RedThreadError):
    """402: the plan does not include this, a limit was reached, or credits ran out.

    Codes include `not_entitled`, `limit_reached`, `free_search_limit`, `insufficient_credits` and
    `account_suspended`. `upgrade_url` is an absolute link to the billing page."""

    @property
    def upgrade_url(self) -> Optional[str]:
        u = self.details.get("upgrade_url")
        return urljoin(SITE_URL + "/", str(u)) if u else None


class NotFoundError(RedThreadError):
    """404."""


class ConflictError(RedThreadError):
    """409: another request is changing the same thing; try again shortly."""


class ValidationError(RedThreadError):
    """400 / 422: the request was not valid. `details['fields']` lists the fields when known."""


class RateLimitError(RedThreadError):
    """429: too many requests. `retry_after` is in seconds."""

    @property
    def retry_after(self) -> Optional[float]:
        v = self.headers.get("retry-after") or self.headers.get("x-ratelimit-reset")
        try:
            return float(v) if v is not None else None
        except ValueError:
            return None


class InternalServerError(RedThreadError):
    """5xx: something failed on our side. Safe to retry reads."""


def for_status(status: int) -> type:
    if status >= 500:
        return InternalServerError
    return {400: ValidationError, 401: AuthenticationError, 402: PaymentRequiredError, 403: PermissionDeniedError,
            404: NotFoundError, 409: ConflictError, 422: ValidationError,
            429: RateLimitError}.get(status, RedThreadError)

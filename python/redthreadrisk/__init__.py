"""Python client for the RedThread compliance API.

    from redthreadrisk import RedThread
    rt = RedThread()                         # reads REDTHREAD_API_KEY; keep the key on your server
    res = rt.search("Invented Trading LLC", type="company", country="IN")

Docs: https://redthreadrisk.com/docs/sdks/python
"""
from ._version import __version__
from .client import DEFAULT_BASE_URL, RedThread
from .errors import (APIConnectionError, AuthenticationError, ConflictError, InternalServerError, NotFoundError,
                     PaymentRequiredError, PermissionDeniedError, RateLimitError, RedThreadError, ValidationError)
from .results import AnySearchResult, Hit, LockedSearchResult, SearchResult, is_locked

__all__ = ["RedThread", "DEFAULT_BASE_URL", "__version__", "is_locked", "SearchResult", "LockedSearchResult",
           "AnySearchResult", "Hit", "RedThreadError", "APIConnectionError", "AuthenticationError",
           "PermissionDeniedError", "PaymentRequiredError", "NotFoundError", "ConflictError", "ValidationError",
           "RateLimitError", "InternalServerError"]

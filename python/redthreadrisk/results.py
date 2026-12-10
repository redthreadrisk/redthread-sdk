"""Response shapes of the search endpoints (hand-written; the request types in `types` are generated).

A search returns one of two shapes, told apart by `locked`:

* `SearchResult`: the full result (paid plans and test keys): every possible match with its list and source.
* `LockedSearchResult`: accounts without a search allowance. Match strength and counts only: no names, lists or
  sources. Unlock it from the dashboard (credits or a one-off report); the full result then becomes a case you
  can fetch with `cases.get`.

Matches are possible matches for a person to review, never a finding about anyone.
"""
from __future__ import annotations

import sys
from typing import Any, Dict, List, Literal, Optional, Union

if sys.version_info >= (3, 11):
    from typing import TypedDict
else:  # pragma: no cover
    from typing_extensions import TypedDict


class ListInfo(TypedDict, total=False):
    name: str
    publisher: str
    country: str
    category: str


class Hit(TypedDict, total=False):
    hit_key: str
    record_id: str
    name: str
    match: Literal["strong", "possible"]
    score_band: str
    why: List[str]
    list: ListInfo
    status: Literal["listed", "delisted"]
    listed_on: Optional[str]
    delisted_on: Optional[str]
    source_url: Optional[str]
    details: Dict[str, Any]


class Counts(TypedDict):
    strong: int
    possible: int


class SearchResult(TypedDict, total=False):
    search_id: str
    results: List[Hit]
    weaker: List[Hit]
    counts: Counts
    previously_cleared: List[Hit]
    sources_checked: int
    data_as_of: Optional[str]
    weaker_matches_hidden: int
    sandbox: bool


class LockedRow(TypedDict):
    match: Literal["strong", "possible"]
    removed: bool
    has: List[Literal["reference", "document", "dates", "identifiers", "address", "listing_history"]]


class UnlockPrice(TypedDict):
    amount: float
    currency: str
    gst_included: bool


class UnlockOffer(TypedDict):
    credits: float
    sku: str
    price: UnlockPrice


class FreeSearchesLeft(TypedDict):
    day_left: int
    month_left: int


class LockedSearchResult(TypedDict, total=False):
    search_id: str
    locked: Literal[True]
    subject_kind: Literal["person", "company"]
    counts: Counts
    by_strength: Counts
    rows: List[LockedRow]
    records: int
    sources: int
    sources_checked: int
    data_as_of: Optional[str]
    unlock: UnlockOffer
    caps: FreeSearchesLeft
    kinds: List[str]


AnySearchResult = Union[SearchResult, LockedSearchResult]


def is_locked(result: Any) -> bool:
    """True when a search result is the locked shape (counts only, no names or sources)."""
    return isinstance(result, dict) and result.get("locked") is True

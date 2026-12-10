// Response shapes of the search endpoints (hand-written; the request types in ./types are generated).
//
// A search returns one of two shapes, told apart by `locked`:
//  * SearchResult: the full result (paid plans and test keys): every possible match with its list and source.
//  * LockedSearchResult: accounts without a search allowance. Match strength and counts only: no names, lists or
//    sources. Unlock it from the dashboard (credits or a one-off report); the full result then becomes a case.
//
// Matches are possible matches for a person to review, never a finding about anyone.

export interface ListInfo {
  name?: string;
  publisher?: string;
  country?: string;
  category?: string;
}

export interface Hit {
  hit_key?: string;
  record_id?: string;
  name?: string;
  match: "strong" | "possible";
  score_band?: string;
  why?: string[];
  list?: ListInfo;
  status?: "listed" | "delisted";
  listed_on?: string | null;
  delisted_on?: string | null;
  source_url?: string | null;
  details?: Record<string, unknown>;
}

export interface Counts {
  strong: number;
  possible: number;
}

export interface SearchResult {
  search_id: string;
  locked?: false;
  results: Hit[];
  weaker?: Hit[];
  counts: Counts;
  previously_cleared?: Hit[];
  sources_checked?: number;
  data_as_of?: string | null;
  weaker_matches_hidden?: number;
  sandbox?: boolean;
  [extra: string]: unknown;
}

export interface LockedRow {
  match: "strong" | "possible";
  removed: boolean;
  has: Array<"reference" | "document" | "dates" | "identifiers" | "address" | "listing_history">;
}

export interface LockedSearchResult {
  search_id: string;
  locked: true;
  subject_kind: "person" | "company";
  counts: Counts;
  by_strength?: Counts;
  rows: LockedRow[];
  records: number;
  sources: number;
  sources_checked?: number;
  data_as_of?: string | null;
  unlock: { credits: number; sku: string; price: { amount: number; currency: string; gst_included: boolean } };
  caps: { day_left: number; month_left: number };
  kinds?: string[];
}

export type AnySearchResult = SearchResult | LockedSearchResult;

/** True when a search result is the locked shape (counts only, no names or sources). */
export function isLocked(result: unknown): result is LockedSearchResult {
  return typeof result === "object" && result !== null && (result as { locked?: unknown }).locked === true;
}

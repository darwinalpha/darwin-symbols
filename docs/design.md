# darwin-symbols — design specification

[简体中文](design.cn.md)

Status: design locked, not yet implemented. Python >= 3.12.

---

## 1. Goal and scope

`darwin-symbols` provides a single, flat symbol table for `loop`-style iteration
in downstream fetchers. It replaces the "fetch a code table first" step with a
single call. The library owns three things and nothing else:

1. A **unified schema** covering stocks, ETFs, indexes and commodities across
   CN, US and HK, using `type` to distinguish instrument classes.
2. A **self-managed local cache**: download on first use, refresh when stale,
   lock across processes, degrade gracefully on failure.
3. A **small set of compiled-in constants** for stable reference codes that
   are project-owned, not provider data.

Explicitly out of scope:

- No market/OHLCV data, no historical price storage.
- No bundled provider data of any kind. The wheel and sdist contain code and
  project-owned constants only.
- No sector/industry/classification data in v1 (deferred to a separate
  `classifications` table in a later iteration; `stock_sw_level3` is
  deliberately excluded).
- No trading-calendar logic (`darwin-calendar` owns that).
- No business configuration writing, no scraping of HTML pages.

### Design drivers

| Driver | Consequence |
| --- | --- |
| Loop callers want zero setup | Refresh-on-miss / refresh-on-stale inside `get_symbols()` |
| Many fetcher processes may call concurrently | Cross-process file lock + double-check |
| Data rights belong to providers | No bundled data; `source` column for auditability |
| Codes are not uniformly reliable | `list_date`/`delist_date` are hints, never auto-filtered |
| A few stable code sets are project-owned | Compile them in as constants, not cache |

---

## 2. Unified schema

One table `symbols`, one row per instrument. Columns:

| Column | Type | Required | Meaning |
| --- | --- | --- | --- |
| `symbol` | str | yes | Primary key; provider-native code (`600000.SH`, `AAPL.US`, `100.DJIA`, `Au99.95`) |
| `region` | str | yes | `cn` / `us` / `hk`; provider-specific for global indexes |
| `exchange` | str \| null | no | Exchange label (`SSE`, `SZSE`, `BSE`, `NASDAQ`, ...); null when inapplicable |
| `code` | str | yes | Bare code without market suffix |
| `type` | str | yes | `stock` / `etf` / `index` / `commodity` |
| `name` | str | no | Display name, provider language |
| `currency` | str \| null | no | `CNY` / `USD` / `HKD` |
| `list_date` | str \| null | no | Reference only, `YYYYMMDD` when present |
| `delist_date` | str \| null | no | Reference only, `YYYYMMDD` when present |
| `source` | str | yes | `tickflow` / `nasdaq` / `static` |

Notes on the schema:

- `symbol` is deliberately the provider-native code. A single unified code
  space avoids a mapping layer; `code` holds the bare portion for callers that
  need it. The earlier candidate name `canonical` was dropped: with only one
  code column there is no "original vs canonical" distinction to express.
- `type` is the sole discriminator. Downstream loops filter by `type`, so both
  stock and index codes with the same shape (`000300.SH` vs `600000.SH`) coexist
  without conflict.
- `list_date` / `delist_date` are best-effort. Filtering is **never** applied
  implicitly. A caller doing point-in-time work must filter explicitly and
  accept the known incompleteness.
- `source` is provenance, not a quality grade. `static` marks compiled-in
  constants; cached rows carry the source that supplied their fields.

### Type-specific conventions

| Type | symbol format | region | exchange | Notes |
| --- | --- | --- | --- | --- |
| `stock` | `600000.SH` / `AAPL.US` / `00700.HK` | cn/us/hk | native | Full fidelity from tickflow |
| `etf` | `510300.SH` | cn | native | Full fidelity from tickflow |
| `index` (domestic) | `000300.SH` | cn | `SSE` / `SZSE` | Same format as stock; `publisher` from legacy config maps to `exchange` |
| `index` (global) | `100.DJIA` | provider-specific | null | ftshare pseudo-code retained as-is; do not invent a mapping in v1 |
| `commodity` | `Au99.95` | cn | `SGE` | No market suffix in source; parsed as-is |

Domestic index duplication (`000300.SH` and `399300.SZ` refer to the same index)
is intentionally preserved: `exchange` distinguishes them. No deduplication.

---

## 3. Compiled-in constants

These are the maintainer's own stable configuration values, carried over from
`darwin-fetch/scripts/conf`. They are **not** provider data and carry no third-party
data-licence implications. They ship inside the library and require no network.

| Legacy file | Rows | Included | Mapping |
| --- | --- | --- | --- |
| `global_indexes.csv` | 16 | yes | `type=index`, `symbol=alias` (`100.*`), `region` from target market, `exchange=null`, `source=static` |
| `stock_index.csv` | 12 | yes | `type=index`, `symbol=symbol`, `exchange=publisher`, `source=static` |
| `gold_code.csv` | 4 | yes | `type=commodity`, `exchange=SGE`, `currency=CNY`, `source=static` |
| `stock_sw_level3.csv` | 347 | **no** | Excluded by decision; sector data deferred |
| `concept_boards.csv` | 478 | no | Dynamic; belongs to the future `classifications` table |
| `stock_calendar.csv` | 13162 | no | Owned by `darwin-calendar` |
| `gold_code_old.csv` | 12 | no | Superseded legacy file |

Static rows are merged into query results regardless of cache state. They are
returned verbatim and are never overwritten by a refresh.

---

## 4. Cache lifecycle

### 4.1 Location and files

```
<platformdirs.user_cache_dir("darwin-symbols")>/
    symbols.parquet        # unified table, all types, all sources
    manifest.json          # {version, as_of, sources, counts, schema_version}
    symbols.parquet.tmp    # transient during atomic write
    .lock                  # cross-process lock file
```

Nothing is written into the installed package directory. The cache is per-user
and shared across projects/venvs that use the same library version.

### 4.2 Trigger

`get_symbols()` checks the cache on every call:

- missing → refresh
- `as_of` older than `TTL_DAYS = 7` → refresh
- otherwise → return cached frame immediately, zero network

`update(force=True)` bypasses TTL. `snapshot_info()` reports `as_of`, sources,
row counts and cache path without refreshing.

### 4.3 Refresh sequence

1. Acquire the cross-process lock (blocking with timeout).
2. Re-check cache state after acquiring the lock — another process may have
   refreshed it while this one waited. If fresh, release and return.
3. Download base rows from tickflow:
   - `universes.get("CN_Equity_A")`, `CN_ETF`, `HK_Equity`, `US_Equity`
   - `instruments.batch(...)` for `name`, `type`, `exchange`, `region`,
     `currency`, and `listing_date` where available (A-share `ext`).
4. Override US classification from the Nasdaq Trader Symbol Directory:
   - download `nasdaqlisted.txt` and `otherlisted.txt` (pipe-delimited; skip
     the trailing `File Creation Time` line; drop `Test Issue=Y`)
   - `ETF=Y` -> `etf`; `ETF=N` without derivative / preferred / depositary
     keywords in `Security Name` -> `stock`; exclude all other instruments
   - replace the entire `region=us` subset with Nasdaq-classified rows:
     Nasdaq supplies `type`, `name` and `exchange`, tickflow only contributes
     `list_date`, and `source=nasdaq`
   - missing columns or fewer than 1000 rows per file is a hard failure —
     never fall back to tickflow's incorrect US `type` values
5. Concatenate cached-independent static constants (`source=static`).
6. **Validate before any write.** Verify exact column set/order/dtypes, type
   enum, and `symbol` uniqueness. Upstream schema drift (missing, renamed, or
   retyped columns) is a hard failure — never coerce or pass through an
   unrecognised shape.
7. Only after validation succeeds: write `symbols.parquet.tmp`, atomically
   rename to `symbols.parquet`, then write `manifest.json` last with the new
   `as_of`. **No file is touched on validation or fetch failure** — in
   particular the manifest's `as_of` must never advance without a matching
   data write, or the cache would appear fresh while still stale.
8. Release the lock and return the fresh frame.

### 4.4 Failure and degradation

| Condition | Behaviour |
| --- | --- |
| Fetch fails (any provider error, timeout, malformed payload) | No cache write; stale cache served with `RuntimeWarning` including the source error |
| **Upstream schema drift** (columns missing/renamed/retyped) | **No cache write; `RuntimeWarning` naming the unexpected columns; stale cache served unchanged** |
| Refresh fails, no cache | Raise `SymbolsCacheError` with the underlying cause |
| Lock timeout | Raise `SymbolsLockError`; do not serve partially written data |
| Single provider fails | Either tickflow or Nasdaq failure writes nothing and serves the stale cache with a warning; a Nasdaq outage must never degrade to tickflow's wrong US types |

**Atomicity invariant:** a refresh either replaces `symbols.parquet` and
`manifest.json` together, or touches neither. Failure never produces a partial
or newer-looking cache. Partial refreshes are preferable to total failure, but
the manifest must accurately record which sources contributed so callers can
judge fitness.

### 4.5 TTL rationale

Seven days balances code-list freshness (IPOs, delistings are rare at the
market level) against network cost and provider rate limits. The value is a
module-level constant, overridable by `update(force=True)` rather than by an
environment variable, keeping the public surface small.

---

## 5. Source integration

### tickflow (base)

- SDK: `tickflow`, free tier via `TickFlow.free()`, no API key.
- Covers SH/SZ/BJ/US/HK; native `symbol` format already matches our schema.
- Provides `code`, `exchange`, `region`, `name`, `type`, and A-share
  `ext.listing_date`.
- Limitation: US/HK `ext` has no listing date; no provider has `delist_date`.

### Nasdaq Trader Symbol Directory (US classification authority)

- Two pipe-delimited files: `nasdaqlisted.txt`
  (`Symbol|Security Name|Market Category|Test Issue|...|ETF|NextShares`) and
  `otherlisted.txt` (`ACT Symbol|Security Name|Exchange|...|ETF|...|Test Issue|NASDAQ Symbol`);
  the trailing `File Creation Time: ...` line is skipped.
- Free, anonymous, no API key, updated every trading day; upstream of the
  tickflow / ohlcvault / Eastmoney US code lists.
- `ETF=Y` -> `etf`; `ETF=N` whose `Security Name` does not match the word-boundary
  regex for `warrant(s)/unit(s)/preferred/right(s)/depositary/note(s)/debenture(s)/when issued`
  -> `stock`; test issues and derivatives are excluded from these two classes.
- Exchange mapping: `nasdaqlisted` -> `XNAS`; `otherlisted` `N/P/A/Z` ->
  `XNYS/ARCX/XASE/BATS`, unknown codes kept verbatim.
- Fewer than 1000 rows per file raises `SymbolsSourceError` and leaves the
  existing cache untouched.

Measured (2026-12-25): 11,495 US rows (`stock` 5,610 / `etf` 5,885); merged
with tickflow base rows and 32 static constants -> 21,709 rows (`stock` 14,055 /
`etf` 7,622 / `index` 28 / `commodity` 4). `SPY.US`/`QQQ.US`/`AAA.US` are `etf`,
`AAPL.US` is `stock`.

### Legal separation

tickflow's MIT licence covers the SDK code, not the data returned by its API.
The library is a technical client: it does not bundle, resell or redistribute
provider data. Data rights remain with providers; users must comply with each
provider's current terms. The README carries a prominent notice and a
maintenance reminder to update it if terms change.

---

## 6. Public API contract

| Function | Contract |
| --- | --- |
| `get_symbols(region=None, exchange=None, type=None, symbol=None) -> DataFrame` | Filters are conjunctive; refresh-on-miss/stale; returns a copy |
| `lookup(raw, source=None) -> str \| None` | Normalizes a provider code to `symbol`; uses cache |
| `snapshot_info() -> dict` | `{as_of, sources, counts, cache_path}`; never refreshes |
| `update(force=False) -> dict` | Acquires lock, refreshes, returns manifest |
| `get_static_codes(type=None) -> DataFrame` | Compiled-in constants only; zero network, zero cache |

CLI: `darwin-symbols status`, `darwin-symbols update [--force]`.

Exceptions: `SymbolsCacheError`, `SymbolsLockError`, `SymbolsSourceError`,
all subclasses of `DarwinSymbolsError`, carrying context (source, operation).

---

## 7. Test plan

Fast, offline, independent tests are mandatory.

| Area | Tests |
| --- | --- |
| Schema | Column names/order/dtypes; `symbol` uniqueness; type enum; static rows present |
| Filtering | Each filter and conjunction; empty result; copy semantics (mutation does not affect cache) |
| Cache hit | No network when fresh; `as_of` respected |
| Cache miss / stale | Download invoked; Nasdaq overrides US classification; static rows survive refresh |
| Locking | Double-check prevents duplicate download; lock timeout raises |
| Degradation | Stale fallback with warning; no-cache raises; single-provider failure records partial sources |
| Schema drift | Missing/renamed/retyped upstream columns → `RuntimeWarning`, cache bytes unchanged, `as_of` unchanged |
| Atomicity | Interrupted write leaves old cache intact; manifest `as_of` never advances without a matching data write |
| Static codes | All three legacy files fully mapped; no `stock_sw_level3` rows |
| CLI | `status`, `update`, `update --force` output and exit codes |
| Contract | UTF-8/LF; public API docstrings; no bundled provider data in wheel |

Live-source tests are opt-in, marked `live`, and excluded from the default run.

---

## 8. Future work (not in v1)

- `classifications` table: concept boards, industry classifications, keyed by
  `symbol` with `scheme` and `value` columns; one-to-many so it cannot pollute
  the flat `symbols` table.
- Provider-specific code aliases if a unified `symbol` becomes necessary
  (would add a `source_symbols` column without changing `symbol`).
- Point-in-time snapshots if historical universe queries prove necessary;
  requires dated archives and is explicitly out of scope today.

---

## 9. Implementation sequence

1. Verify Nasdaq Symbol Directory fields and exchange codes (completed 2026-12-25).
2. `pyproject.toml` + package skeleton (`uv_build`, src layout, `platformdirs`,
   `pandas`, `pyarrow`, `tickflow`).
3. Static constants module + tests.
4. Schema + normalization/merge module + tests.
5. Cache module (lock, TTL, atomic write, degradation) + tests.
6. Public API + CLI + tests.
7. Wheel/sdist data-leak check; README and docs final pass.

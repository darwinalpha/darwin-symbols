# darwin-symbols

[简体中文](https://github.com/darwinalpha/darwin-symbols/blob/main/README.cn.md)

> **Data notice — read before use.** This package ships **no market data**.
> On first use it downloads symbol tables from third-party providers into a
> local cache and refreshes them automatically after 7 days. The package does
> not bundle, resell, or redistribute any provider data. All data rights remain
> with the respective providers; you are responsible for complying with their
> terms of service. See [Data sources and legal notice](#5-data-sources-and-legal-notice).

A lightweight, cache-backed symbol directory for the Darwin data tools.
One flat table covers stocks, ETFs, indexes and commodities across CN, US and
HK markets — designed for `loop`-style iteration with zero per-call setup.

- **One schema, four types.** `type` distinguishes `stock` / `etf` / `index` /
  `commodity`. `000300.SH` (index) and `600000.SH` (stock) share the same code
  format and the same table.
- **Local cache, self-healing.** Missing or stale cache (>7 days) triggers an
  automatic, cross-process-locked refresh on first call. Failed refresh falls
  back to the previous cache. No key is required for the default source.
- **Static constants bundled.** A small set of stable reference codes
  (domestic/international indexes, gold spots) is compiled into the library —
  these are project-owned constants, not provider data.
- **No no-op setup.** No "fetch the code table first" step; callers go straight
  to `get_symbols()`.

```bash
pip install darwin-symbols
```

Python >= 3.12.

---

## 1. Quick start

```python
from darwin_symbols import get_symbols

# First call: downloads and caches if missing/stale. Later calls: cache hit.
df = get_symbols(region="cn", type="stock")
for symbol in df["symbol"]:
    ...  # feed directly into a fetch loop

indexes = get_symbols(type="index")          # domestic + international
gold = get_symbols(type="commodity")         # Au99.95, Au99.99, ...
```

```bash
darwin-symbols update          # force refresh now
darwin-symbols status          # show as_of, sources, row counts
```

---

## 2. Schema

One flat `symbols` table; one row per instrument.

| Field | Meaning | Example |
| --- | --- | --- |
| `symbol` | Primary key, provider-native code | `600000.SH`, `AAPL.US`, `100.DJIA` |
| `region` | `cn` / `us` / `hk` (or provider-specific for global indexes) | `cn` |
| `exchange` | Exchange label; null when not applicable | `SSE` |
| `code` | Bare code without suffix | `600000` |
| `type` | `stock` / `etf` / `index` / `commodity` | `stock` |
| `name` | Display name | `浦发银行` |
| `currency` | `CNY` / `USD` / `HKD` | `CNY` |
| `list_date` | Reference only, nullable | `19991110` |
| `delist_date` | Reference only, nullable | null |
| `source` | `tickflow` / `nasdaq` / `static` | `tickflow` |

**US classification:** tickflow labels every US instrument (including ETFs,
warrants, units and preferred shares) as `stock`. US `type` is therefore
overridden by the official Nasdaq Trader Symbol Directory: `ETF=Y` -> `etf`,
`ETF=N` without derivative keywords in `Security Name` -> `stock`; test issues
and derivative/unit/preferred/depositary instruments are excluded from these
two classes. US rows carry `source=nasdaq`, with `list_date` preserved from
tickflow when available.

`list_date` and `delist_date` are best-effort hints. `get_symbols()` does **not**
filter by them by default — silent filtering would introduce survivorship bias.
Callers decide explicitly.

---

## 3. Public API

| Function | Returns |
| --- | --- |
| `get_symbols(region=None, exchange=None, type=None, symbol=None)` | `DataFrame` from cache (refresh-on-miss / refresh-on-stale) |
| `lookup(raw, source=None)` | `symbol` or `None`; normalizes provider codes |
| `snapshot_info()` | `{as_of, sources, counts, cache_path}` |
| `update(force=False)` | Refresh cache; `force=True` ignores TTL |
| `get_static_codes(type=None)` | Bundled constants only, zero network |

---

## 4. Cache lifecycle

1. `get_symbols()` reads `platformdirs.user_cache_dir("darwin-symbols")`.
2. Cache missing or `as_of` older than 7 days → acquire a cross-process file
   lock → re-check (avoid duplicate downloads) → download → normalize → merge
   → **validate schema** → atomic write (`parquet` + `manifest.json`) → release.
3. Fetch failure or **upstream schema change** → **no cache write**; serve stale
   data with a warning (no cache → raise). The manifest's `as_of` never advances
   unless the data file was actually replaced.
4. `source` on each row makes the origin auditable.

See [design document](docs/design.md) for the full contract and test plan.

---

## 5. Data sources and legal notice

| Source | Role | License / terms |
| --- | --- | --- |
| [tickflow](https://github.com/tickflow-org/tickflow) | Base rows: CN/US/HK codes and `list_date`; US `type` is not trusted for classification | SDK is MIT; free tier requires no registration. **The MIT license covers the SDK code, not API-returned data.** Data rights belong to the provider. |
| [Nasdaq Trader Symbol Directory](https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs) | Authoritative US classification: `nasdaqlisted.txt` + `otherlisted.txt`, `ETF` flag and `Security Name` decide `stock` / `etf` | Free, anonymous, updated each trading day, no API key; the site's terms lean personal/non-commercial. Internal use and local caching are fine; redistribution requires legal review. |
| Project-owned constants | Domestic/international indexes, gold spots | Static codes from the maintainer's own configuration; no third-party data involved. |

This library is a **technical client**, not a data licensor. It neither bundles
nor redistributes provider data, and makes no warranty about data accuracy,
completeness, or fitness for any purpose. You must review and comply with each
provider's current terms; terms may change, and this document will be updated
accordingly. If a provider's terms prohibit the use described here, stop using
the affected source.

---

## 6. Conventions

- UTF-8 + LF; source files checked by contract tests.
- Bilingual documentation and docstrings; public APIs documented.
- Fast, offline unit tests with fakes; live-source tests are opt-in and marked.
- Typed exceptions with context; secrets never enter source or docs.

---

## 7. License

MIT. See [LICENSE](LICENSE). The MIT license applies to this library's code only
and does not grant any rights to third-party data.

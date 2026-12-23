"""Upstream adapters: tickflow base rows + ohlcvault row/column fill.

Network calls live behind injectable callables so unit tests are fully offline.
Raw provider frames are validated before normalisation — an unrecognised shape
is a hard failure, never silently coerced.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd

from .exceptions import SymbolsSourceError
from .schema import validate_upstream_frame

__all__ = [
    "TICKFLOW_UNIVERSES",
    "TICKFLOW_REQUIRED_FIELDS",
    "OHLCVAULT_REQUIRED_FIELDS",
    "fetch_tickflow",
    "fetch_ohlcvault",
    "normalize_tickflow",
    "normalize_ohlcvault",
    "fill_from_ohlcvault",
]

TICKFLOW_UNIVERSES: tuple[str, ...] = (
    "CN_Equity_A",
    "CN_ETF",
    "HK_Equity",
    "US_Equity",
)

TICKFLOW_REQUIRED_FIELDS: tuple[str, ...] = (
    "symbol", "code", "exchange", "region", "type",
)

# ohlcvault uses ``api`` for the provider-native code (e.g. 600000.SH).
# ``s`` is an internal key (sh.600000); ``ipo``/``out`` are listing dates.
OHLCVAULT_REQUIRED_FIELDS: tuple[str, ...] = ("api", "code", "exchange", "name", "type")


def _default_tickflow_client() -> Any:
    try:
        from tickflow import TickFlow
    except ImportError as exc:
        raise SymbolsSourceError("tickflow SDK not installed", extra=str(exc)) from exc
    return TickFlow.free()


def _to_frame(value: Any, source: str) -> pd.DataFrame:
    if isinstance(value, pd.DataFrame):
        return value
    try:
        return pd.DataFrame(value)
    except Exception as exc:
        raise SymbolsSourceError(
            "cannot convert upstream payload to DataFrame", source=source,
        ) from exc


def fetch_tickflow(client: Any | None = None) -> pd.DataFrame:
    """Fetch all base instruments from tickflow.

    ``client`` is injectable for offline tests. The client must expose
    ``universes.get(universe)`` and ``instruments.batch(symbols)``.
    """
    tf = client if client is not None else _default_tickflow_client()
    try:
        raw_symbols: list[str] = []
        for universe in TICKFLOW_UNIVERSES:
            payload = tf.universes.get(universe)
            if isinstance(payload, pd.DataFrame):
                candidates = payload["symbol"].tolist() if "symbol" in payload.columns else payload.iloc[:, 0].tolist()
            elif isinstance(payload, dict):
                candidates = payload.get("symbols", payload.get("data", []))
            else:
                candidates = list(payload)
            raw_symbols.extend(str(item) for item in candidates)
        # Universes may overlap; ask the provider for each symbol only once.
        raw_symbols = list(dict.fromkeys(raw_symbols))

        if not raw_symbols:
            raise SymbolsSourceError("tickflow returned no symbols", universes=TICKFLOW_UNIVERSES)

        batch = tf.instruments.batch(raw_symbols)
        frame = _to_frame(batch, "tickflow")
    except SymbolsSourceError:
        raise
    except Exception as exc:
        raise SymbolsSourceError("tickflow fetch failed", extra=str(exc)) from exc

    validate_upstream_frame(frame, TICKFLOW_REQUIRED_FIELDS, "tickflow")
    return frame


def normalize_tickflow(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalise a validated tickflow frame into the unified symbol schema."""
    type_map = {"stock": "stock", "etf": "etf", "index": "index"}
    rows: list[dict[str, str | None]] = []

    for record in frame.to_dict("records"):
        symbol = str(record.get("symbol") or "").strip()
        if not symbol:
            continue
        raw_type = str(record.get("type") or "stock").strip().lower()
        instrument_type = type_map.get(raw_type)
        if instrument_type is None:
            # Unknown provider types are skipped, not coerced into a wrong class.
            continue

        region = str(record.get("region") or "").strip().lower() or None
        if region == "cn":
            region = "cn"
        elif region in {"us", "hk"}:
            pass
        else:
            region = None

        ext = record.get("ext") or {}
        listing_date = ext.get("listing_date") if isinstance(ext, dict) else None

        rows.append(
            {
                "symbol": symbol,
                "region": region,
                "exchange": str(record.get("exchange") or "").strip() or None,
                "code": str(record.get("code") or symbol.split(".")[0]).strip(),
                "type": instrument_type,
                "name": str(record.get("name") or "").strip() or None,
                "currency": {"cn": "CNY", "us": "USD", "hk": "HKD"}.get(region),
                "list_date": str(listing_date) if listing_date not in (None, "") else None,
                "delist_date": None,
                "source": "tickflow",
            }
        )

    from .schema import SYMBOL_COLUMNS, empty_symbols_frame

    result = empty_symbols_frame()
    if rows:
        result = pd.DataFrame(rows)[list(SYMBOL_COLUMNS)].astype("string")
        # The provider may echo one instrument across universes; the symbol is
        # the primary key, so keep the first occurrence deterministically.
        result = result.drop_duplicates(subset=["symbol"], keep="first")
    return result


def _default_ohlcvault_client() -> Any:
    try:
        import ohlcvault as ov
    except ImportError as exc:
        raise SymbolsSourceError("ohlcvault SDK not installed", extra=str(exc)) from exc
    try:
        return ov.connect()
    except Exception as exc:
        raise SymbolsSourceError("ohlcvault connect failed", extra=str(exc)) from exc


def _concat_provider_frames(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Concatenate market frames with deterministic dtypes and no pandas warning.

    Markets with no listings can return empty frames or all-NA columns (often
    float64/object while a populated market carries datetime64/string values).
    pandas 2.3 warns that concat will stop excluding such entries when inferring
    result dtypes in pandas 3. Aligning columns and casting to a common object
    dtype makes the result independent of which markets answered.
    """
    non_empty = [frame for frame in frames if not frame.empty]
    if not non_empty:
        return pd.DataFrame()
    columns = list(dict.fromkeys(col for frame in non_empty for col in frame.columns))
    aligned = [frame.reindex(columns=columns).astype("object") for frame in non_empty]
    return pd.concat(aligned, ignore_index=True)


def fetch_ohlcvault(
    client: Any | None = None,
    markets: tuple[str, ...] = ("cn", "us", "hk"),
) -> pd.DataFrame:
    """Fetch symbol lists from ohlcvault for all configured markets.

    ``client`` must expose ``symbols(market, type=...)``. Failures are raised
    as ``SymbolsSourceError``; the caller decides whether to skip the fill.
    """
    ov = client if client is not None else _default_ohlcvault_client()
    frames: list[pd.DataFrame] = []
    try:
        for market in markets:
            payload = ov.symbols(market, type="stock")
            frame = _to_frame(payload, "ohlcvault")
            validate_upstream_frame(frame, OHLCVAULT_REQUIRED_FIELDS, "ohlcvault")
            frames.append(frame)
    except SymbolsSourceError:
        raise
    except Exception as exc:
        raise SymbolsSourceError("ohlcvault fetch failed", extra=str(exc)) from exc

    if not frames:
        return pd.DataFrame()
    return _concat_provider_frames(frames)


def normalize_ohlcvault(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalise an ohlcvault frame to the unified schema (fill source)."""
    from .schema import SYMBOL_COLUMNS, empty_symbols_frame

    rows: list[dict[str, str | None]] = []
    for record in frame.to_dict("records"):
        symbol = str(record.get("api") or "").strip()
        if not symbol:
            continue
        region = "cn" if symbol.endswith((".SH", ".SZ", ".BJ")) else (
            "hk" if symbol.endswith(".HK") else "us" if symbol.endswith(".US") else None
        )
        exchange = str(record.get("exchange") or "").strip() or None
        ipo = record.get("ipo")
        out = record.get("out")

        rows.append(
            {
                "symbol": symbol,
                "region": region,
                "exchange": exchange,
                "code": str(record.get("code") or symbol.split(".")[0]).strip(),
                "type": "stock",
                "name": str(record.get("name") or "").strip() or None,
                "currency": {"cn": "CNY", "us": "USD", "hk": "HKD"}.get(region),
                "list_date": str(ipo) if ipo not in (None, "") and not pd.isna(ipo) else None,
                "delist_date": str(out) if out not in (None, "") and not pd.isna(out) else None,
                "source": "ohlcvault",
            }
        )

    result = empty_symbols_frame()
    if rows:
        result = pd.DataFrame(rows)[list(SYMBOL_COLUMNS)].astype("string")
    return result


def fill_from_ohlcvault(base: pd.DataFrame, fill: pd.DataFrame) -> pd.DataFrame:
    """Merge ohlcvault rows into base. Base fields always win.

    Row fill adds symbols absent from base. Column fill only populates nulls in
    ``list_date`` / ``delist_date`` on existing base rows.
    """
    from .schema import SYMBOL_COLUMNS

    result = base.copy()
    base_keys = set(result["symbol"])

    # Providers can return the same symbol more than once (e.g. one market
    # endpoint echoing another). Duplicates violate the primary-key contract.
    # Symbols already in base — including static constants — are never added.
    if "symbol" not in fill.columns or fill.empty:
        return result[list(SYMBOL_COLUMNS)].astype("string")

    unique_fill = fill.drop_duplicates(subset=["symbol"], keep="first")
    additions = unique_fill[~unique_fill["symbol"].isin(base_keys)].copy()
    if not additions.empty:
        additions["source"] = "ohlcvault"
        additions["type"] = "stock"
        for column in SYMBOL_COLUMNS:
            if column not in additions.columns:
                additions[column] = pd.NA
        # Same empty/all-NA dtype caveat as fetch_ohlcvault: additions may have
        # all-NA columns for fields absent in the fill source.
        result = _concat_provider_frames([result, additions[list(SYMBOL_COLUMNS)]])

    if "list_date" in fill.columns:
        date_map = dict(zip(fill["symbol"], fill["list_date"]))
        mask = result["list_date"].isna() & result["symbol"].isin(date_map)
        result.loc[mask, "list_date"] = result.loc[mask, "symbol"].map(date_map)

    if "delist_date" in fill.columns:
        date_map = dict(zip(fill["symbol"], fill["delist_date"]))
        mask = result["delist_date"].isna() & result["symbol"].isin(date_map)
        result.loc[mask, "delist_date"] = result.loc[mask, "symbol"].map(date_map)

    return result[list(SYMBOL_COLUMNS)].astype("string")

"""Public API for darwin-symbols."""

from __future__ import annotations

from typing import Any

import pandas as pd

from .cache import RefreshResult, refresh, read_manifest, read_symbols
from .constants import build_static_frame
from .schema import SYMBOL_COLUMNS, validate_symbols_frame

__all__ = [
    "get_symbols",
    "lookup",
    "snapshot_info",
    "update",
    "get_static_codes",
]


def _ensure_data(*, force: bool = False, **kwargs: Any) -> RefreshResult | None:
    """Return cached data, refreshing on miss/stale; None only when unusable."""
    from .cache import is_stale

    manifest = read_manifest()
    if not force and not is_stale(manifest):
        frame = read_symbols()
        if frame is not None:
            return RefreshResult(frame, manifest or {})

    # De-duplicate static rows if a stale cache was read but refresh failed.
    return refresh(force=force, **kwargs)


def _filter(
    frame: pd.DataFrame,
    *,
    region: str | None,
    exchange: str | None,
    type: str | None,
    symbol: str | None,
) -> pd.DataFrame:
    mask = pd.Series(True, index=frame.index)
    if region is not None:
        mask &= frame["region"] == region
    if exchange is not None:
        mask &= frame["exchange"] == exchange
    if type is not None:
        mask &= frame["type"] == type
    if symbol is not None:
        mask &= frame["symbol"] == symbol
    return frame[mask][list(SYMBOL_COLUMNS)].reset_index(drop=True).copy()


def get_symbols(
    region: str | None = None,
    exchange: str | None = None,
    type: str | None = None,
    symbol: str | None = None,
    *,
    _tickflow_client: Any | None = None,
    _ohlcvault_client: Any | None = None,
    _skip_ohlcvault: bool = False,
) -> pd.DataFrame:
    """Return symbols matching filters, refreshing cache when missing or stale.

    Filters are conjunctive. The returned frame is a copy; mutating it never
    affects the cache.
    """
    kwargs: dict[str, Any] = {}
    if _tickflow_client is not None:
        kwargs["tickflow_client"] = _tickflow_client
    if _ohlcvault_client is not None:
        kwargs["ohlcvault_client"] = _ohlcvault_client
    if _skip_ohlcvault:
        kwargs["skip_ohlcvault"] = True

    result = _ensure_data(**kwargs)
    if result is None:
        from .exceptions import SymbolsCacheError

        raise SymbolsCacheError("no symbol data available")
    return _filter(result.frame, region=region, exchange=exchange, type=type, symbol=symbol)


def lookup(raw: str, source: str | None = None) -> str | None:
    """Normalise a provider code to the unified ``symbol``.

    ``source`` is reserved for future multi-code mappings; currently the raw
    code is matched directly against the symbol column.
    """
    result = _ensure_data()
    if result is None:
        return None
    matches = result.frame[result.frame["symbol"] == raw]
    if matches.empty:
        return None
    return str(matches.iloc[0]["symbol"])


def snapshot_info() -> dict[str, Any]:
    """Report cache metadata without triggering a refresh."""
    manifest = read_manifest() or {}
    from .cache import CACHE_DIR

    return {
        "as_of": manifest.get("as_of"),
        "sources": manifest.get("sources", []),
        "counts": manifest.get("counts", {}),
        "cache_path": str(CACHE_DIR),
    }


def update(force: bool = False, **kwargs: Any) -> dict[str, Any]:
    """Force or conditionally refresh the cache; return the new manifest."""
    result = refresh(force=True, **kwargs) if force else refresh(**kwargs)
    return result.manifest


def get_static_codes(type: str | None = None) -> pd.DataFrame:
    """Return compiled-in constants only — zero network, zero cache."""
    frame = build_static_frame()
    if type is not None:
        frame = frame[frame["type"] == type].reset_index(drop=True)
    validate_symbols_frame(frame)
    return frame.copy()

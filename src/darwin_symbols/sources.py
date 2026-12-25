"""Upstream adapters: tickflow base rows + Nasdaq US classification.

Network calls live behind injectable callables so unit tests are fully offline.
Raw provider frames are validated before normalisation — an unrecognised shape
is a hard failure, never silently coerced.

Nasdaq Trader Symbol Directory is the authority for US ``stock`` / ``etf``
classification: tickflow labels every US instrument (including ETFs, warrants,
units and preferred shares) as ``stock``, so its US ``type`` column is replaced
rather than trusted.
"""

from __future__ import annotations

import csv
import io
import re
import urllib.request
from collections.abc import Callable
from typing import Any

import pandas as pd

from .exceptions import SymbolsSourceError
from .schema import validate_upstream_frame

__all__ = [
    "TICKFLOW_UNIVERSES",
    "TICKFLOW_REQUIRED_FIELDS",
    "NASDAQ_SYMDIR_FILES",
    "NASDAQ_REQUIRED_FIELDS",
    "fetch_tickflow",
    "normalize_tickflow",
    "fetch_nasdaq_directory",
    "normalize_nasdaq",
    "classify_us_symbols",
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


# ---------------------------------------------------------------------------
# Nasdaq Trader Symbol Directory — authoritative US stock / ETF classification
# ---------------------------------------------------------------------------

NASDAQ_SYMDIR_BASE_URL = "https://www.nasdaqtrader.com/dynamic/SymDir"

#: (file stem, symbol column)
NASDAQ_SYMDIR_FILES: tuple[tuple[str, str], ...] = (
    ("nasdaqlisted", "Symbol"),
    ("otherlisted", "ACT Symbol"),
)

NASDAQ_REQUIRED_FIELDS: tuple[str, ...] = (
    "Security Name", "ETF", "Test Issue",
)

#: Nasdaq ``otherlisted`` single-letter exchange codes -> ISO 10383 MIC.
#: Unknown codes are kept verbatim rather than guessed.
_NASDAQ_EXCHANGE_MAP = {
    "N": "XNYS",  # New York Stock Exchange
    "P": "ARCX",  # NYSE Arca
    "A": "XASE",  # NYSE American
    "Z": "BATS",  # Cboe BZX
}

#: Securities explicitly named as derivatives / preferred / depositary.
#: Word boundaries avoid false positives on company names like "Brighthouse"
#: or "Community"; plurals are covered explicitly.
_DERIVATIVE_NAME_RE = re.compile(
    r"\b(warrants?|units?|preferred|rights?|depositary|notes?|debentures?|when issued)\b",
    re.IGNORECASE,
)

_NASDAQ_MIN_ROWS = 1000  # guard against a truncated / error page silently replacing the US table
_NASDAQ_TIMEOUT = 30


def _default_nasdaq_fetcher(url: str) -> str:
    """Download one Nasdaq Symbol Directory text file."""
    try:
        with urllib.request.urlopen(url, timeout=_NASDAQ_TIMEOUT) as response:
            return response.read().decode("utf-8")
    except Exception as exc:
        raise SymbolsSourceError(
            "nasdaq directory fetch failed", url=url, extra=str(exc)
        ) from exc


def fetch_nasdaq_directory(
    fetcher: Callable[[str], str] | None = None,
) -> pd.DataFrame:
    """Fetch both Nasdaq Symbol Directory files into a raw DataFrame.

    ``fetcher`` maps a URL to the pipe-delimited text body and is injectable
    for offline tests. Each row carries ``_file`` identifying its source file.
    An empty or truncated file raises ``SymbolsSourceError`` — never silently
    degrade the US classification.
    """
    download = fetcher or _default_nasdaq_fetcher
    frames: list[pd.DataFrame] = []
    for stem, sym_col in NASDAQ_SYMDIR_FILES:
        url = f"{NASDAQ_SYMDIR_BASE_URL}/{stem}.txt"
        try:
            text = download(url)
        except SymbolsSourceError:
            raise
        except Exception as exc:
            raise SymbolsSourceError(
                "nasdaq directory fetch failed", url=url, extra=str(exc)
            ) from exc

        rows: list[dict[str, str]] = []
        reader = csv.DictReader(io.StringIO(text), delimiter="|")
        for row in reader:
            symbol = (row.get(sym_col) or "").strip()
            # Last line is "File Creation Time: ...|||||||".
            if not symbol or symbol.startswith("File Creation Time"):
                continue
            rows.append({**(row or {}), "_file": stem, "_symbol_col": sym_col})

        if len(rows) < _NASDAQ_MIN_ROWS:
            raise SymbolsSourceError(
                "nasdaq directory truncated", url=url, rows=len(rows),
                minimum=_NASDAQ_MIN_ROWS,
            )
        frame = pd.DataFrame(rows)
        required = (*NASDAQ_REQUIRED_FIELDS, sym_col, "Exchange" if stem == "otherlisted" else "Market Category")
        validate_upstream_frame(frame, required, "nasdaq")
        frames.append(frame)

    return pd.concat(frames, ignore_index=True)


def normalize_nasdaq(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalise the Nasdaq directory into the unified schema (US only).

    ``ETF=Y`` -> ``etf``; ``ETF=N`` without a derivative / preferred / depositary
    keyword in ``Security Name`` -> ``stock``. Test issues and all other
    instruments are excluded from the current two-class universe.
    """
    from .schema import SYMBOL_COLUMNS, empty_symbols_frame

    validate_upstream_frame(frame, ("_file", "Security Name", "ETF", "Test Issue"), "nasdaq")
    rows: list[dict[str, str | None]] = []
    for record in frame.to_dict("records"):
        if str(record.get("Test Issue") or "").strip().upper() != "N":
            continue
        etf_flag = str(record.get("ETF") or "").strip().upper()
        name = str(record.get("Security Name") or "").strip() or None
        if etf_flag == "Y":
            instrument_type = "etf"
        elif etf_flag == "N":
            if name and _DERIVATIVE_NAME_RE.search(name):
                continue
            instrument_type = "stock"
        else:
            continue

        stem = str(record.get("_file") or "")
        symbol_col = "Symbol" if stem == "nasdaqlisted" else "ACT Symbol"
        code = str(record.get(symbol_col) or "").strip().upper()
        if not code:
            continue
        if stem == "nasdaqlisted":
            exchange = "XNAS"
        else:
            raw_exchange = str(record.get("Exchange") or "").strip().upper()
            exchange = _NASDAQ_EXCHANGE_MAP.get(raw_exchange) or raw_exchange or None

        rows.append(
            {
                "symbol": f"{code}.US",
                "region": "us",
                "exchange": exchange,
                "code": code,
                "type": instrument_type,
                "name": name,
                "currency": "USD",
                "list_date": None,
                "delist_date": None,
                "source": "nasdaq",
            }
        )

    if not rows:
        raise SymbolsSourceError("nasdaq classification produced no US symbols")

    result = pd.DataFrame(rows)[list(SYMBOL_COLUMNS)].astype("string")
    return result.drop_duplicates(subset=["symbol"], keep="first").reset_index(drop=True)


def classify_us_symbols(base: pd.DataFrame, nasdaq: pd.DataFrame) -> pd.DataFrame:
    """Replace the US subset of ``base`` with Nasdaq-classified rows.

    tickflow's US ``type`` is discarded because it labels ETFs and derivatives
    as ``stock``. Nasdaq supplies the authoritative ``type``, ``name`` and
    ``exchange``; tickflow only contributes ``list_date`` when present. CN/HK
    rows and static constants in ``base`` are untouched.
    """
    from .schema import SYMBOL_COLUMNS

    if nasdaq.empty:
        raise SymbolsSourceError("nasdaq classification is empty")

    non_us = base[base["region"] != "us"].copy()
    us_dates = dict(
        zip(
            base.loc[base["region"] == "us", "symbol"],
            base.loc[base["region"] == "us", "list_date"],
        )
    )
    us = nasdaq.copy()
    us["list_date"] = us["symbol"].map(us_dates)
    us["source"] = "nasdaq"

    # Real tickflow data has no US list_date, so the ``us`` frame carries
    # all-NA columns while ``non_us`` does not. pandas warns when concatenating
    # frames with all-NA entries (dtype inference changes in a future version).
    # Align both sides to a common object dtype before concat, then cast back.
    left = non_us[list(SYMBOL_COLUMNS)].astype("object")
    right = us[list(SYMBOL_COLUMNS)].astype("object")
    merged = pd.concat([left, right], ignore_index=True)
    return merged[list(SYMBOL_COLUMNS)].astype("string")

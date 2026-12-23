"""Source normalization and merge: offline, with injected fake clients."""

import warnings

import numpy as np
import pandas as pd
import pytest

from darwin_symbols.exceptions import SymbolsSchemaError, SymbolsSourceError
from darwin_symbols.schema import SYMBOL_COLUMNS
from darwin_symbols.sources import (
    TICKFLOW_UNIVERSES,
    fetch_ohlcvault,
    fetch_tickflow,
    fill_from_ohlcvault,
    normalize_ohlcvault,
    normalize_tickflow,
)

from conftest import FakeTickFlow


TICKFLOW_FRAME = pd.DataFrame(
    [
        {
            "symbol": "600000.SH", "code": "600000", "exchange": "SSE",
            "region": "CN", "name": "浦发银行", "type": "stock",
            "ext": {"listing_date": "19991110"},
        },
        {
            "symbol": "AAPL.US", "code": "AAPL", "exchange": "NASDAQ",
            "region": "US", "name": "Apple", "type": "stock", "ext": {},
        },
        {
            "symbol": "510300.SH", "code": "510300", "exchange": "SSE",
            "region": "CN", "name": "沪深300ETF", "type": "etf", "ext": {},
        },
    ]
)


def test_fetch_tickflow_visits_all_universes():
    client = FakeTickFlow(TICKFLOW_FRAME)
    frame = fetch_tickflow(client)
    assert client.universes.calls == list(TICKFLOW_UNIVERSES)
    assert len(frame) == 3


def test_fetch_tickflow_rejects_schema_drift():
    client = FakeTickFlow(TICKFLOW_FRAME.drop(columns=["type"]))
    with pytest.raises(SymbolsSchemaError, match="schema drift"):
        fetch_tickflow(client)


def test_fetch_tickflow_wraps_client_error():
    class Broken:
        universes = None
        instruments = None

    with pytest.raises(SymbolsSourceError):
        fetch_tickflow(Broken())


def test_fetch_ohlcvault_merges_empty_and_all_na_markets_without_warning():
    """Empty/all-NA market payloads must not trigger pandas concat warnings."""
    base_fields = ("api", "code", "exchange", "name", "type")
    populated = pd.DataFrame(
        [
            {
                "api": "600000.SH", "code": "600000", "exchange": "SSE",
                "name": "浦发银行", "type": "stock",
                "ipo": pd.Timestamp("1999-11-10"), "out": None,
            }
        ]
    )
    empty = pd.DataFrame(
        {field: pd.Series(dtype="object") for field in base_fields}
        | {"ipo": pd.Series(dtype="float64"), "out": pd.Series(dtype="float64")}
    )
    all_na = pd.DataFrame(
        {field: [None] for field in base_fields}
        | {"ipo": [np.nan], "out": [np.nan]}
    )
    responses = {"cn": populated, "us": empty, "hk": all_na}

    class Client:
        def symbols(self, market, *, type):
            return responses[market]

    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        frame = fetch_ohlcvault(Client())

    assert len(frame) == 2  # populated + one all-NA row; the 0-row frame adds nothing
    assert frame.iloc[0]["api"] == "600000.SH"
    assert pd.isna(frame.iloc[1]["api"])
    assert "ipo" in frame.columns and "out" in frame.columns


def test_normalize_tickflow_schema_and_fields():
    frame = normalize_tickflow(TICKFLOW_FRAME)
    assert tuple(frame.columns) == SYMBOL_COLUMNS
    assert frame.iloc[0]["region"] == "cn"
    assert frame.iloc[0]["list_date"] == "19991110"
    assert frame.iloc[1]["currency"] == "USD"
    assert set(frame["type"]) == {"stock", "etf"}


def test_normalize_tickflow_skips_unknown_types():
    raw = TICKFLOW_FRAME.copy()
    raw.loc[0, "type"] = "warrant"
    frame = normalize_tickflow(raw)
    assert "600000.SH" not in set(frame["symbol"])


def test_fill_from_ohlcvault_row_and_column_fill():
    base = normalize_tickflow(TICKFLOW_FRAME)
    fill = pd.DataFrame(
        [
            {"symbol": "600000.SH", "list_date": "19991110", "delist_date": None},
            {"symbol": "OLD.US", "list_date": "20000101", "delist_date": "20200101"},
        ]
    )
    # Base had no list_date for 600000.SH in this scenario.
    base.loc[0, "list_date"] = None
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        result = fill_from_ohlcvault(base, fill)

    assert "OLD.US" in set(result["symbol"])
    assert result.loc[result["symbol"] == "OLD.US", "source"].iloc[0] == "ohlcvault"
    assert result.loc[result["symbol"] == "600000.SH", "list_date"].iloc[0] == "19991110"


def test_fill_from_ohlcvault_base_fields_win():
    base = normalize_tickflow(TICKFLOW_FRAME)
    fill = pd.DataFrame(
        [
            {"symbol": "AAPL.US", "name": "WRONG", "list_date": "19800101", "delist_date": None},
        ]
    )
    result = fill_from_ohlcvault(base, fill)
    apple = result.loc[result["symbol"] == "AAPL.US"].iloc[0]
    assert apple["name"] != "WRONG"  # base name preserved

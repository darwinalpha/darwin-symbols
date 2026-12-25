"""Source normalization and merge: offline, with injected fake clients."""

import pandas as pd
import pytest

from darwin_symbols.exceptions import SymbolsSchemaError, SymbolsSourceError
from darwin_symbols.schema import SYMBOL_COLUMNS
from darwin_symbols.sources import (
    TICKFLOW_UNIVERSES,
    fetch_tickflow,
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

"""Nasdaq Symbol Directory classification and US merge: fully offline."""

import pandas as pd
import pytest

from darwin_symbols.exceptions import SymbolsSchemaError, SymbolsSourceError
from darwin_symbols.schema import SYMBOL_COLUMNS
from darwin_symbols.sources import (
    classify_us_symbols,
    fetch_nasdaq_directory,
    normalize_nasdaq,
)

from conftest import FakeNasdaqFetcher

LISTED = [
    {"code": "SPY", "name": "State Street SPDR S&P 500 ETF Trust", "market": "G", "etf": "Y"},
    {"code": "AAPL", "name": "Apple Inc. - Common Stock", "market": "Q", "etf": "N"},
    {"code": "BRGH", "name": "Brighthouse Financial, Inc. - Common Stock", "market": "S", "etf": "N"},
    {"code": "TESTX", "name": "Example Test Issue", "market": "Q", "etf": "N", "test": "Y"},
]

OTHER = [
    {"code": "AAA", "name": "Alternative Access First Priority CLO Bond ETF", "exchange": "P", "etf": "Y"},
    {"code": "A", "name": "Agilent Technologies, Inc. Common Stock", "exchange": "N", "etf": "N"},
    {"code": "IWM", "name": "iShares Russell 2000 Index Fund", "exchange": "P", "etf": "Y"},
    {"code": "WARR", "name": "Acme Corp. Warrant", "exchange": "N", "etf": "N"},
    {"code": "UNIT", "name": "Acme Corp. Unit", "exchange": "N", "etf": "N"},
    {"code": "PREF", "name": "Acme Corp. 7% Preferred Stock", "exchange": "N", "etf": "N"},
    {"code": "RGT", "name": "Acme Corp. Right", "exchange": "N", "etf": "N"},
    {"code": "DEP", "name": "Acme Corp. Depositary Share", "exchange": "N", "etf": "N"},
    {"code": "NOTE", "name": "Acme Corp. Notes due 2030", "exchange": "N", "etf": "N"},
    {"code": "DEB", "name": "Acme Corp. Debentures due 2035", "exchange": "N", "etf": "N"},
    {"code": "FEX", "name": "Some Listed Fund", "exchange": "F", "etf": "N"},
    {"code": "BAD", "name": "Ambiguous Flag", "exchange": "N", "etf": "?"},
]


def test_fetch_nasdaq_directory_reads_both_files():
    fetcher = FakeNasdaqFetcher(LISTED, OTHER)
    raw = fetch_nasdaq_directory(fetcher)
    assert len(fetcher.calls) == 2
    assert set(raw["_file"]) == {"nasdaqlisted", "otherlisted"}
    assert "File Creation Time" not in set(raw["Symbol"].dropna())
    assert "File Creation Time" not in set(raw["ACT Symbol"].dropna())


def test_fetch_nasdaq_directory_rejects_truncated_file(monkeypatch):
    import darwin_symbols.sources as sources

    monkeypatch.setattr(sources, "_NASDAQ_MIN_ROWS", 1000)
    fetcher = FakeNasdaqFetcher(LISTED, OTHER, pad=False)
    with pytest.raises(SymbolsSourceError, match="truncated"):
        fetch_nasdaq_directory(fetcher)


def test_fetch_nasdaq_directory_rejects_schema_drift():
    fetcher = FakeNasdaqFetcher()
    # Drop the "Security Name" column while keeping >1000 rows so the
    # truncation guard passes and upstream schema validation catches the drift.
    lines = [
        "|".join([parts[0], *parts[2:]])
        for parts in (line.split("|") for line in fetcher.other_text.splitlines())
    ]
    fetcher.other_text = "\n".join(lines) + "\n"
    with pytest.raises(SymbolsSchemaError, match="schema drift"):
        fetch_nasdaq_directory(fetcher)


def test_fetch_nasdaq_directory_wraps_download_error():
    def broken(url):
        raise OSError("network down")

    with pytest.raises(SymbolsSourceError, match="fetch failed"):
        fetch_nasdaq_directory(broken)


def test_normalize_nasdaq_classifies_stock_and_etf():
    raw = fetch_nasdaq_directory(FakeNasdaqFetcher(LISTED, OTHER))
    frame = normalize_nasdaq(raw)
    assert tuple(frame.columns) == SYMBOL_COLUMNS
    assert set(frame["region"]) == {"us"}
    assert set(frame["source"]) == {"nasdaq"}
    assert set(frame["type"]) == {"stock", "etf"}

    by_symbol = frame.set_index("symbol")
    for symbol in ("SPY.US", "AAA.US", "IWM.US"):
        assert by_symbol.loc[symbol, "type"] == "etf"
    for symbol in ("AAPL.US", "BRGH.US", "A.US", "FEX.US"):
        assert by_symbol.loc[symbol, "type"] == "stock"

    for excluded in ("TESTX.US", "WARR.US", "UNIT.US", "PREF.US", "RGT.US", "DEP.US", "NOTE.US", "DEB.US", "BAD.US"):
        assert excluded not in by_symbol.index
    assert "SPY.US" in by_symbol.index  # file creation footer never becomes a symbol


def test_normalize_nasdaq_exchange_mapping():
    raw = fetch_nasdaq_directory(FakeNasdaqFetcher(LISTED, OTHER))
    by_symbol = normalize_nasdaq(raw).set_index("symbol")
    assert by_symbol.loc["AAPL.US", "exchange"] == "XNAS"
    assert by_symbol.loc["A.US", "exchange"] == "XNYS"
    assert by_symbol.loc["AAA.US", "exchange"] == "ARCX"
    assert by_symbol.loc["FEX.US", "exchange"] == "F"  # unknown code kept verbatim


def test_normalize_nasdaq_empty_result_raises():
    with pytest.raises(SymbolsSourceError, match="no US symbols"):
        normalize_nasdaq(pd.DataFrame(columns=["_file", "Security Name", "ETF", "Test Issue"]))


def test_classify_us_symbols_overrides_tickflow_and_keeps_other_regions():
    base = pd.DataFrame(
        [
            ["600000.SH", "cn", "SSE", "600000", "stock", "浦发银行", "CNY", "19991110", None, "tickflow"],
            ["00700.HK", "hk", "HKEX", "00700", "stock", "腾讯", "HKD", None, None, "tickflow"],
            ["AAPL.US", "us", "US", "AAPL", "stock", "苹果", "USD", "19801212", None, "tickflow"],
            ["SPY.US", "us", "US", "SPY", "stock", "标普 500 ETF - SPDR", "USD", None, None, "tickflow"],
            ["STALE.US", "us", "US", "STALE", "stock", "Old Delisted", "USD", None, None, "tickflow"],
        ],
        columns=SYMBOL_COLUMNS,
    ).astype("string")
    nasdaq = pd.DataFrame(
        [
            ["AAPL.US", "us", "XNAS", "AAPL", "stock", "Apple Inc. - Common Stock", "USD", None, None, "nasdaq"],
            ["SPY.US", "us", "ARCX", "SPY", "etf", "State Street SPDR S&P 500 ETF Trust", "USD", None, None, "nasdaq"],
            ["NEWETF.US", "us", "ARCX", "NEWETF", "etf", "New ETF Trust", "USD", None, None, "nasdaq"],
        ],
        columns=SYMBOL_COLUMNS,
    ).astype("string")

    result = classify_us_symbols(base, nasdaq)
    by_symbol = result.set_index("symbol")
    assert by_symbol.loc["SPY.US", "type"] == "etf"
    assert by_symbol.loc["SPY.US", "exchange"] == "ARCX"
    assert by_symbol.loc["SPY.US", "source"] == "nasdaq"
    assert by_symbol.loc["AAPL.US", "list_date"] == "19801212"  # tickflow date preserved
    assert by_symbol.loc["AAPL.US", "name"] == "Apple Inc. - Common Stock"
    assert "NEWETF.US" in by_symbol.index
    assert "STALE.US" not in by_symbol.index
    assert by_symbol.loc["600000.SH", "name"] == "浦发银行"
    assert by_symbol.loc["00700.HK", "type"] == "stock"


def test_classify_us_symbols_all_na_us_columns_no_future_warning():
    """Real tickflow US rows have no list_date; concat must not emit a warning."""
    import warnings

    base = pd.DataFrame(
        [
            ["600000.SH", "cn", "SSE", "600000", "stock", "浦发银行", "CNY", "19991110", None, "tickflow"],
            ["AAPL.US", "us", "US", "AAPL", "stock", "苹果", "USD", None, None, "tickflow"],
        ],
        columns=SYMBOL_COLUMNS,
    ).astype("string")
    nasdaq = pd.DataFrame(
        [["AAPL.US", "us", "XNAS", "AAPL", "stock", "Apple Inc.", "USD", None, None, "nasdaq"]],
        columns=SYMBOL_COLUMNS,
    ).astype("string")

    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        result = classify_us_symbols(base, nasdaq)

    assert len(result) == 2
    assert result.loc[result["symbol"] == "AAPL.US", "source"].iloc[0] == "nasdaq"
    assert result.loc[result["symbol"] == "600000.SH", "list_date"].iloc[0] == "19991110"


def test_classify_us_symbols_rejects_empty_classification():
    base = pd.DataFrame(columns=SYMBOL_COLUMNS).astype("string")
    with pytest.raises(SymbolsSourceError, match="empty"):
        classify_us_symbols(base, base)

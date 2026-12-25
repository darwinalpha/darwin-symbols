"""Schema validation: exact columns, dtypes, enums, uniqueness, drift."""

import pandas as pd
import pytest

from darwin_symbols.exceptions import SymbolsSchemaError
from darwin_symbols.schema import (
    SYMBOL_COLUMNS,
    empty_symbols_frame,
    validate_symbols_frame,
    validate_upstream_frame,
)


def test_empty_frame_has_exact_schema():
    frame = empty_symbols_frame()
    assert tuple(frame.columns) == SYMBOL_COLUMNS
    assert all(str(dtype) == "string" for dtype in frame.dtypes)


def test_valid_frame_passes():
    frame = pd.DataFrame(
        [["600000.SH", "cn", "SSE", "600000", "stock", "x", "CNY", None, None, "tickflow"]],
        columns=SYMBOL_COLUMNS,
    ).astype("string")
    validate_symbols_frame(frame)


def test_column_order_change_rejected():
    frame = empty_symbols_frame()[list(reversed(SYMBOL_COLUMNS))]
    with pytest.raises(SymbolsSchemaError, match="columns do not match"):
        validate_symbols_frame(frame)


def test_unknown_type_rejected():
    frame = pd.DataFrame(
        [["600000.SH", "cn", "SSE", "600000", "bond", "x", "CNY", None, None, "tickflow"]],
        columns=SYMBOL_COLUMNS,
    ).astype("string")
    with pytest.raises(SymbolsSchemaError, match="unknown instrument type"):
        validate_symbols_frame(frame)


def test_duplicate_symbol_rejected():
    row = ["600000.SH", "cn", "SSE", "600000", "stock", "x", "CNY", None, None, "tickflow"]
    frame = pd.DataFrame([row, row], columns=SYMBOL_COLUMNS).astype("string")
    with pytest.raises(SymbolsSchemaError, match="duplicate symbol"):
        validate_symbols_frame(frame)


def test_null_symbol_rejected():
    frame = pd.DataFrame(
        [[None, "cn", "SSE", "600000", "stock", "x", "CNY", None, None, "tickflow"]],
        columns=SYMBOL_COLUMNS,
    ).astype("string")
    with pytest.raises(SymbolsSchemaError, match="nulls"):
        validate_symbols_frame(frame)


def test_upstream_missing_column_rejected():
    frame = pd.DataFrame({"symbol": ["A"], "name": ["x"]})
    with pytest.raises(SymbolsSchemaError, match="schema drift") as exc:
        validate_upstream_frame(frame, ("symbol", "code", "type"), "tickflow")
    assert "code" in str(exc.value)


def test_upstream_renamed_column_rejected():
    frame = pd.DataFrame({"symbol": ["A"], "ticker_code": ["A"], "type": ["stock"]})
    with pytest.raises(SymbolsSchemaError, match="schema drift"):
        validate_upstream_frame(frame, ("symbol", "code", "type"), "tickflow")

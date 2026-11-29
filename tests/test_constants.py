"""Static constants: full mapping, no network, exact schema."""

import pandas as pd

from darwin_symbols import get_static_codes
from darwin_symbols.constants import (
    DOMESTIC_INDEX_ROWS,
    GLOBAL_INDEX_ROWS,
    GOLD_ROWS,
)
from darwin_symbols.schema import SYMBOL_COLUMNS


def test_row_counts_match_legacy_files():
    assert len(GLOBAL_INDEX_ROWS) == 16
    assert len(DOMESTIC_INDEX_ROWS) == 12
    assert len(GOLD_ROWS) == 4


def test_static_codes_full_schema():
    frame = get_static_codes()
    assert isinstance(frame, pd.DataFrame)
    assert tuple(frame.columns) == SYMBOL_COLUMNS
    assert len(frame) == 32


def test_static_codes_sources_all_static():
    frame = get_static_codes()
    assert set(frame["source"].unique()) == {"static"}


def test_static_codes_type_filter():
    assert len(get_static_codes(type="index")) == 28
    assert len(get_static_codes(type="commodity")) == 4
    assert get_static_codes(type="stock").empty


def test_no_sw_level3_rows():
    frame = get_static_codes()
    assert not frame["symbol"].str.contains(r"\.SI$", regex=True).any()


def test_dual_market_index_codes_preserved():
    frame = get_static_codes()
    sh = frame[frame["symbol"] == "000300.SH"]
    sz = frame[frame["symbol"] == "399300.SZ"]
    assert sh.iloc[0]["exchange"] == "SSE"
    assert sz.iloc[0]["exchange"] == "SZSE"


def test_returned_frame_is_copy():
    frame = get_static_codes()
    frame.loc[0, "name"] = "mutated"
    assert get_static_codes().iloc[0]["name"] != "mutated"

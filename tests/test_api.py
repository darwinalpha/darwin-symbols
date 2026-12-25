"""Public API and CLI: filters, copy semantics, status/update, exit codes."""

import json

import pandas as pd
import pytest

from darwin_symbols import (
    get_static_codes,
    get_symbols,
    lookup,
    snapshot_info,
    update,
)
from darwin_symbols.cli import main as cli_main
from darwin_symbols.schema import SYMBOL_COLUMNS

from conftest import FakeNasdaqFetcher, FakeTickFlow

TICKFLOW_FRAME = pd.DataFrame(
    [
        {
            "symbol": "600000.SH", "code": "600000", "exchange": "SSE",
            "region": "CN", "name": "浦发银行", "type": "stock", "ext": {},
        },
        {
            "symbol": "AAPL.US", "code": "AAPL", "exchange": "NASDAQ",
            "region": "US", "name": "Apple", "type": "stock", "ext": {},
        },
    ]
)


def _seed_cache():
    get_symbols(
        _tickflow_client=FakeTickFlow(TICKFLOW_FRAME),
        _nasdaq_fetcher=FakeNasdaqFetcher(),
    )


def test_get_symbols_filters_are_conjunctive():
    _seed_cache()
    frame = get_symbols(region="cn", type="stock")
    assert set(frame["region"]) == {"cn"}
    assert set(frame["type"]) == {"stock"}


def test_get_symbols_returns_copy():
    _seed_cache()
    frame = get_symbols()
    original = len(frame)
    frame.loc[0, "name"] = "mutated"
    assert get_symbols().iloc[0]["name"] != "mutated"
    assert len(get_symbols()) == original


def test_get_symbols_by_symbol():
    _seed_cache()
    frame = get_symbols(symbol="600000.SH")
    assert len(frame) == 1
    assert frame.iloc[0]["symbol"] == "600000.SH"


def test_lookup_found_and_missing():
    _seed_cache()
    assert lookup("600000.SH") == "600000.SH"
    assert lookup("NOTEXIST") is None


def test_snapshot_info_no_refresh():
    _seed_cache()
    info = snapshot_info()
    assert "as_of" in info
    assert "tickflow" in info["sources"]
    assert "nasdaq" in info["sources"]
    assert info["counts"]["rows"] > 0
    assert "cache_path" in info


def test_update_force():
    _seed_cache()
    manifest = update(
        force=True,
        tickflow_client=FakeTickFlow(TICKFLOW_FRAME),
        nasdaq_fetcher=FakeNasdaqFetcher(),
    )
    assert "as_of" in manifest


def test_get_static_codes_no_network():
    frame = get_static_codes(type="index")
    assert tuple(frame.columns) == SYMBOL_COLUMNS
    assert len(frame) > 0


def test_cli_status(capsys):
    _seed_cache()
    assert cli_main(["status"]) == 0
    out = capsys.readouterr().out
    assert "as_of" in json.loads(out)


def test_cli_update_force_uses_mocked_update(monkeypatch, capsys):
    monkeypatch.setattr(
        "darwin_symbols.cli.update",
        lambda force: {"as_of": "2026-01-01", "forced": force},
    )
    assert cli_main(["update", "--force"]) == 0
    assert json.loads(capsys.readouterr().out)["forced"] is True


def test_cli_error_exit_code(monkeypatch, capsys):
    from darwin_symbols.exceptions import SymbolsCacheError

    def boom(force):
        raise SymbolsCacheError("mocked failure", detail="x")

    monkeypatch.setattr("darwin_symbols.cli.update", boom)
    assert cli_main(["update"]) == 1
    assert "error" in capsys.readouterr().err.lower()

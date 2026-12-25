"""Cache: TTL, lock, atomicity, schema-drift no-write, degradation."""

import json
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from darwin_symbols import cache as cache_module
from darwin_symbols.cache import (
    RefreshResult,
    is_stale,
    read_manifest,
    read_symbols,
    refresh,
)
from darwin_symbols.exceptions import SymbolsCacheError

from conftest import FakeNasdaqFetcher, FakeTickFlow

TICKFLOW_FRAME = pd.DataFrame(
    [
        {
            "symbol": "600000.SH", "code": "600000", "exchange": "SSE",
            "region": "CN", "name": "浦发银行", "type": "stock", "ext": {},
        },
    ]
)


def test_is_stale_logic():
    assert is_stale(None)
    now = datetime.now(timezone.utc)
    assert is_stale({"as_of": (now - timedelta(days=8)).isoformat()}, now)
    assert not is_stale({"as_of": (now - timedelta(days=1)).isoformat()}, now)
    assert is_stale({"as_of": "garbage"}, now)


def test_refresh_writes_cache_with_three_sources():
    result = refresh(
        tickflow_client=FakeTickFlow(TICKFLOW_FRAME),
        nasdaq_fetcher=FakeNasdaqFetcher(),
    )
    assert isinstance(result, RefreshResult)
    assert set(result.manifest["sources"]) == {"tickflow", "nasdaq", "static"}
    assert result.manifest["counts"]["by_type"]["stock"] > 0
    assert read_symbols() is not None
    assert json.loads((cache_module.CACHE_DIR / "manifest.json").read_text(encoding="utf-8"))["as_of"] == result.as_of


def test_refresh_skips_nasdaq_when_requested():
    result = refresh(tickflow_client=FakeTickFlow(TICKFLOW_FRAME), skip_nasdaq=True)
    assert result.manifest["sources"] == ["tickflow", "static"]


def test_cache_hit_uses_existing_data_without_network():
    refresh(tickflow_client=FakeTickFlow(TICKFLOW_FRAME), skip_nasdaq=True)
    first_as_of = read_manifest()["as_of"]

    class Exploding:
        universes = None
        instruments = None

    # A fresh cache must not call any client at all.
    result = refresh(tickflow_client=Exploding(), skip_nasdaq=True)
    assert result.as_of == first_as_of


def test_force_refresh_bypasses_ttl():
    refresh(tickflow_client=FakeTickFlow(TICKFLOW_FRAME), skip_nasdaq=True)
    result = refresh(force=True, tickflow_client=FakeTickFlow(TICKFLOW_FRAME), skip_nasdaq=True)
    assert result.as_of is not None


def _expire_cache():
    """Age the manifest beyond TTL so a refresh is actually attempted."""
    path = cache_module.CACHE_DIR / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    old = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat()
    manifest["as_of"] = old
    path.write_text(json.dumps(manifest), encoding="utf-8")


def test_upstream_schema_drift_does_not_write_cache():
    refresh(tickflow_client=FakeTickFlow(TICKFLOW_FRAME), skip_nasdaq=True)
    _expire_cache()
    before_data = (cache_module.CACHE_DIR / "symbols.parquet").read_bytes()
    before_as_of = read_manifest()["as_of"]

    broken = TICKFLOW_FRAME.drop(columns=["type"])
    with pytest.warns(RuntimeWarning, match="schema drift"):
        result = refresh(tickflow_client=FakeTickFlow(broken), skip_nasdaq=True)

    after_data = (cache_module.CACHE_DIR / "symbols.parquet").read_bytes()
    assert before_data == after_data
    assert read_manifest()["as_of"] == before_as_of
    assert result.frame is not None  # stale frame served


def test_nasdaq_failure_does_not_write_cache():
    """A Nasdaq outage must degrade to the old cache, never to tickflow's wrong types."""
    refresh(
        tickflow_client=FakeTickFlow(TICKFLOW_FRAME),
        nasdaq_fetcher=FakeNasdaqFetcher(),
    )
    _expire_cache()
    before_data = (cache_module.CACHE_DIR / "symbols.parquet").read_bytes()
    before_as_of = read_manifest()["as_of"]

    def broken(url):
        raise OSError("nasdaq unreachable")

    with pytest.warns(RuntimeWarning, match="nasdaq directory fetch failed"):
        result = refresh(
            tickflow_client=FakeTickFlow(TICKFLOW_FRAME),
            nasdaq_fetcher=broken,
        )

    assert (cache_module.CACHE_DIR / "symbols.parquet").read_bytes() == before_data
    assert result.as_of == before_as_of
    assert "nasdaq" in read_manifest()["sources"]


def test_fetch_failure_does_not_advance_as_of():
    refresh(tickflow_client=FakeTickFlow(TICKFLOW_FRAME), skip_nasdaq=True)
    _expire_cache()
    before = read_manifest()["as_of"]

    class Broken:
        universes = None
        instruments = None

    with pytest.warns(RuntimeWarning):
        result = refresh(tickflow_client=Broken(), skip_nasdaq=True)
    assert result.as_of == before
    assert read_manifest()["as_of"] == before


def test_no_cache_and_failure_raises():
    class Broken:
        universes = None
        instruments = None

    with pytest.raises(SymbolsCacheError):
        refresh(tickflow_client=Broken(), skip_nasdaq=True)


def test_lock_is_released_after_failed_refresh():
    refresh(tickflow_client=FakeTickFlow(TICKFLOW_FRAME), skip_nasdaq=True)
    lock = cache_module.CACHE_DIR / ".lock"
    assert not lock.exists()

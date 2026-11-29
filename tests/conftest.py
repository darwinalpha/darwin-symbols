"""Shared test fixtures. All tests are offline; network is never touched."""

import pytest

from darwin_symbols import cache as cache_module


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Redirect every test to a private cache directory."""
    monkeypatch.setattr(cache_module, "CACHE_DIR", tmp_path / "cache")
    yield


class FakeUniverses:
    def __init__(self, payloads):
        self.payloads = payloads
        self.calls = []

    def get(self, universe):
        self.calls.append(universe)
        return self.payloads[universe]


class FakeInstruments:
    def __init__(self, frame):
        self.frame = frame
        self.calls = []

    def batch(self, symbols):
        self.calls.append(list(symbols))
        return self.frame


class FakeTickFlow:
    def __init__(self, frame):
        self.universes = FakeUniverses({name: ["X"] for name in ("CN_Equity_A", "CN_ETF", "HK_Equity", "US_Equity")})
        self.instruments = FakeInstruments(frame)


class FakeOhlcvault:
    def __init__(self, frame):
        self.frame = frame
        self.calls = []

    def symbols(self, market, type=None):
        self.calls.append((market, type))
        return self.frame

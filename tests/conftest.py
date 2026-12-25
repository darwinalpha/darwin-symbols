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


LISTED_HEADER = "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares"
OTHER_HEADER = "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol"


def nasdaq_text(rows, *, other=False, header=None):
    """Build a pipe-delimited Nasdaq Symbol Directory text body."""
    lines = [header or (OTHER_HEADER if other else LISTED_HEADER)]
    for row in rows:
        if other:
            lines.append(
                f"{row['code']}|{row['name']}|{row['exchange']}|{row['code']}|"
                f"{row['etf']}|100|{row.get('test', 'N')}|{row['code']}"
            )
        else:
            lines.append(
                f"{row['code']}|{row['name']}|{row.get('market', 'Q')}|"
                f"{row.get('test', 'N')}|N|100|{row['etf']}|N"
            )
    lines.append("File Creation Time: 1224202618:01|||||||")
    return "\n".join(lines) + "\n"


def pad_rows(count, *, other=False):
    """Synthetic rows so a fake directory passes the truncation guard."""
    rows = []
    for i in range(count):
        rows.append(
            {
                "code": f"ZZPAD{i:04d}",
                "name": "Pad Instruments Inc. - Common Stock",
                "exchange": "N",
                "etf": "N",
            }
        )
    return rows


class FakeNasdaqFetcher:
    """Injectable URL -> text callable returning minimal Nasdaq directory files."""

    def __init__(self, listed=None, other=None, *, pad=True):
        listed = list(listed or [])
        other = list(other or [])
        if pad:
            listed = pad_rows(1000) + listed
            other = pad_rows(1000, other=True) + other
        self.listed_text = nasdaq_text(listed)
        self.other_text = nasdaq_text(other, other=True)
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        if url.endswith("nasdaqlisted.txt"):
            return self.listed_text
        if url.endswith("otherlisted.txt"):
            return self.other_text
        raise AssertionError(f"unexpected URL: {url}")

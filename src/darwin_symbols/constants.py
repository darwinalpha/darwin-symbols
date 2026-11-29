"""Compiled-in reference codes — project-owned constants, not provider data.

Migrated verbatim from darwin-fetch/scripts/conf. These ship inside the library
and never touch the network or the cache.
"""

import pandas as pd

from .schema import SYMBOL_COLUMNS, empty_symbols_frame

__all__ = [
    "GLOBAL_INDEX_ROWS",
    "DOMESTIC_INDEX_ROWS",
    "GOLD_ROWS",
    "build_static_frame",
]

# (symbol, region, exchange, code, type, name, currency)
GLOBAL_INDEX_ROWS: tuple[tuple[str, ...], ...] = (
    ("100.DJIA", "us", None, "DJIA", "index", "道琼斯", None),
    ("100.HSI", "hk", None, "HSI", "index", "恒生指数", None),
    ("100.SPX", "us", None, "SPX", "index", "标普500", None),
    ("100.N225", "jp", None, "N225", "index", "日经225", None),
    ("100.FTSE", "gb", None, "FTSE", "index", "富时100", None),
    ("100.GDAXI", "de", None, "GDAXI", "index", "德国DAX", None),
    ("100.FCHI", "fr", None, "FCHI", "index", "法国CAC40", None),
    ("100.KS11", "kr", None, "KS11", "index", "韩国KOSPI", None),
    ("100.STI", "sg", None, "STI", "index", "富时新加坡海峡时报", None),
    ("100.SET", "th", None, "SET", "index", "泰国SET", None),
    ("100.AS51", "au", None, "AS51", "index", "澳大利亚标普200", None),
    ("100.SENSEX", "in", None, "SENSEX", "index", "印度孟买SENSEX", None),
    ("100.TWII", "tw", None, "TWII", "index", "台湾加权", None),
    ("100.NDX", "us", None, "NDX", "index", "纳斯达克100", None),
    ("100.RTS", "ru", None, "RTS", "index", "俄罗斯RTS", None),
    ("100.MXX", "mx", None, "MXX", "index", "墨西哥BOLSA", None),
)

# (symbol, region, exchange, code, type, name, currency)
DOMESTIC_INDEX_ROWS: tuple[tuple[str, ...], ...] = (
    ("000300.SH", "cn", "SSE", "000300", "index", "沪深300", "CNY"),
    ("000905.SH", "cn", "SSE", "000905", "index", "中证500", "CNY"),
    ("000852.SH", "cn", "SSE", "000852", "index", "中证1000", "CNY"),
    ("000001.SH", "cn", "SSE", "000001", "index", "上证指数", "CNY"),
    ("399001.SZ", "cn", "SZSE", "399001", "index", "深证成指", "CNY"),
    ("399006.SZ", "cn", "SZSE", "399006", "index", "创业板指", "CNY"),
    ("000016.SH", "cn", "SSE", "000016", "index", "上证50", "CNY"),
    ("399905.SZ", "cn", "SZSE", "399905", "index", "中证500", "CNY"),
    ("399300.SZ", "cn", "SZSE", "399300", "index", "沪深300", "CNY"),
    ("399005.SZ", "cn", "SZSE", "399005", "index", "中小100", "CNY"),
    ("000005.SH", "cn", "SSE", "000005", "index", "商业指数", "CNY"),
    ("000006.SH", "cn", "SSE", "000006", "index", "地产指数", "CNY"),
)

# (symbol, region, exchange, code, type, name, currency)
GOLD_ROWS: tuple[tuple[str, ...], ...] = (
    ("Au99.95", "cn", "SGE", "Au99.95", "commodity", "黄金9995", "CNY"),
    ("Au99.99", "cn", "SGE", "Au99.99", "commodity", "黄金9999", "CNY"),
    ("Pt99.95", "cn", "SGE", "Pt99.95", "commodity", "铂金9995", "CNY"),
    ("Au100g", "cn", "SGE", "Au100g", "commodity", "100克金条", "CNY"),
)


def build_static_frame() -> pd.DataFrame:
    """Return all compiled-in constants as a validated symbol table."""
    rows: list[dict[str, str | None]] = []
    for group in (GLOBAL_INDEX_ROWS, DOMESTIC_INDEX_ROWS, GOLD_ROWS):
        for symbol, region, exchange, code, type_, name, currency in group:
            rows.append(
                {
                    "symbol": symbol,
                    "region": region,
                    "exchange": exchange,
                    "code": code,
                    "type": type_,
                    "name": name,
                    "currency": currency,
                    "list_date": None,
                    "delist_date": None,
                    "source": "static",
                }
            )

    frame = empty_symbols_frame()
    if rows:
        frame = pd.DataFrame(rows)[list(SYMBOL_COLUMNS)].astype("string")
    return frame

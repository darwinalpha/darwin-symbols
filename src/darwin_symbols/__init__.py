"""darwin-symbols — cache-backed symbol directory for CN, US and HK markets.

This library ships no provider data. On first use it downloads symbol tables
into a local cache; see README for the data notice and legal terms.
"""

from .api import (
    get_static_codes,
    get_symbols,
    lookup,
    snapshot_info,
    update,
)
from .exceptions import (
    DarwinSymbolsError,
    SymbolsCacheError,
    SymbolsLockError,
    SymbolsSchemaError,
    SymbolsSourceError,
)

__version__ = "0.1.0"

__all__ = [
    "get_symbols",
    "lookup",
    "snapshot_info",
    "update",
    "get_static_codes",
    "DarwinSymbolsError",
    "SymbolsCacheError",
    "SymbolsLockError",
    "SymbolsSourceError",
    "SymbolsSchemaError",
    "__version__",
]

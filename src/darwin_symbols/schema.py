"""Unified symbol schema and validation.

Schema drift from upstream is a hard failure: unrecognised shapes are never
coerced or passed through, so an upstream change cannot silently corrupt the
cache.
"""

import pandas as pd

from .exceptions import SymbolsSchemaError

__all__ = [
    "SYMBOL_COLUMNS",
    "VALID_TYPES",
    "empty_symbols_frame",
    "validate_symbols_frame",
    "validate_upstream_frame",
]

# Column order is part of the public contract; tests assert it.
SYMBOL_COLUMNS: tuple[str, ...] = (
    "symbol",
    "region",
    "exchange",
    "code",
    "type",
    "name",
    "currency",
    "list_date",
    "delist_date",
    "source",
)

VALID_TYPES: frozenset[str] = frozenset({"stock", "etf", "index", "commodity"})


def empty_symbols_frame() -> pd.DataFrame:
    """Return an empty DataFrame with the exact symbol schema and dtypes."""
    frame = pd.DataFrame({column: pd.Series(dtype="string") for column in SYMBOL_COLUMNS})
    return frame[list(SYMBOL_COLUMNS)]


def validate_symbols_frame(frame: pd.DataFrame) -> None:
    """Validate a merged symbol table before any cache write.

    Raises ``SymbolsSchemaError`` if columns, dtypes, type values or symbol
    uniqueness deviate from the contract. ``frame`` is a merged product of our
    own code; a mismatch here means either a bug or upstream data that leaked
    through normalisation.
    """
    if not isinstance(frame, pd.DataFrame):
        raise SymbolsSchemaError("expected a DataFrame", got=type(frame).__name__)

    columns = tuple(frame.columns)
    if columns != SYMBOL_COLUMNS:
        raise SymbolsSchemaError(
            "symbol table columns do not match contract",
            expected=list(SYMBOL_COLUMNS),
            got=list(columns),
        )

    for column in SYMBOL_COLUMNS:
        if frame[column].dtype != "string":
            raise SymbolsSchemaError(
                "column dtype mismatch", column=column,
                expected="string", got=str(frame[column].dtype),
            )

    invalid = set(frame["type"].dropna().unique()) - VALID_TYPES
    if invalid:
        raise SymbolsSchemaError("unknown instrument type", invalid=sorted(invalid))

    if frame["symbol"].isna().any():
        raise SymbolsSchemaError("symbol column contains nulls")

    duplicated = frame["symbol"][frame["symbol"].duplicated()].unique()
    if len(duplicated) > 0:
        raise SymbolsSchemaError(
            "duplicate symbol keys", count=len(duplicated), sample=list(duplicated[:5])
        )


def validate_upstream_frame(
    frame: pd.DataFrame,
    required: tuple[str, ...],
    source: str,
) -> None:
    """Validate raw upstream data before normalisation.

    Unlike :func:`validate_symbols_frame` this checks only what the adapter
    contract promises for a given provider. Missing or renamed columns raise
    ``SymbolsSchemaError``; callers must treat that as a hard failure and leave
    the cache untouched.
    """
    if not isinstance(frame, pd.DataFrame):
        raise SymbolsSchemaError(
            "upstream did not return a DataFrame", source=source,
            got=type(frame).__name__,
        )

    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise SymbolsSchemaError(
            "upstream schema drift: missing required columns",
            source=source,
            missing=missing,
            got=list(frame.columns),
        )

"""Exception types for darwin-symbols.

All exceptions carry context so callers can log or surface the failing source
and operation without parsing exception messages.
"""

__all__ = [
    "DarwinSymbolsError",
    "SymbolsCacheError",
    "SymbolsLockError",
    "SymbolsSourceError",
    "SymbolsSchemaError",
]


class DarwinSymbolsError(Exception):
    """Base class for all darwin-symbols errors."""

    def __init__(self, message: str, **context: object) -> None:
        super().__init__(message)
        self.message = message
        self.context = context

    def __str__(self) -> str:
        if not self.context:
            return self.message
        details = ", ".join(f"{key}={value!r}" for key, value in self.context.items())
        return f"{self.message} ({details})"


class SymbolsCacheError(DarwinSymbolsError):
    """Cache is unusable and no fallback data is available."""


class SymbolsLockError(DarwinSymbolsError):
    """The cross-process cache lock could not be acquired."""


class SymbolsSourceError(DarwinSymbolsError):
    """An upstream provider failed to return usable data."""


class SymbolsSchemaError(DarwinSymbolsError):
    """Upstream data does not match the expected schema."""

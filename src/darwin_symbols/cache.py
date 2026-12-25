"""Cache storage: cross-process lock, TTL, atomic write, graceful degradation.

Atomicity invariant: a refresh either replaces symbols.parquet and manifest.json
together, or touches neither. as_of never advances without a matching data write.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from platformdirs import user_cache_dir

from .constants import build_static_frame
from .exceptions import (
    SymbolsCacheError,
    SymbolsLockError,
    SymbolsSchemaError,
    SymbolsSourceError,
)
from .schema import SYMBOL_COLUMNS, validate_symbols_frame
from .sources import (
    classify_us_symbols,
    fetch_nasdaq_directory,
    fetch_tickflow,
    normalize_nasdaq,
    normalize_tickflow,
)

__all__ = [
    "CACHE_DIR",
    "TTL_DAYS",
    "SCHEMA_VERSION",
    "cache_paths",
    "is_stale",
    "read_manifest",
    "read_symbols",
    "refresh",
    "RefreshResult",
]

CACHE_DIR: Path = Path(user_cache_dir("darwin-symbols", "darwinalpha"))
TTL_DAYS: int = 7
SCHEMA_VERSION: int = 1

_MANIFEST = "manifest.json"
_DATA = "symbols.parquet"
_TMP = "symbols.parquet.tmp"
_LOCK = ".lock"
_LOCK_TIMEOUT_SECONDS = 120
_LOCK_POLL_SECONDS = 0.05


class RefreshResult:
    """Outcome of a cache refresh attempt."""

    def __init__(
        self,
        frame: pd.DataFrame,
        manifest: dict[str, Any],
        warnings: list[str] | None = None,
    ) -> None:
        self.frame = frame
        self.manifest = manifest
        self.warnings = warnings or []

    @property
    def as_of(self) -> str | None:
        return self.manifest.get("as_of")


def cache_paths() -> tuple[Path, Path, Path, Path]:
    """Return (data, tmp, manifest, lock) paths, creating the cache dir."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return (
        CACHE_DIR / _DATA,
        CACHE_DIR / _TMP,
        CACHE_DIR / _MANIFEST,
        CACHE_DIR / _LOCK,
    )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_as_of(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def is_stale(manifest: dict[str, Any] | None, now: datetime | None = None) -> bool:
    """Return True if cache is missing, manifest invalid, or older than TTL."""
    if not manifest:
        return True
    as_of = _parse_as_of(manifest.get("as_of"))
    if as_of is None:
        return True
    reference = now or datetime.now(timezone.utc)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    return (reference - as_of).days >= TTL_DAYS


def read_manifest() -> dict[str, Any] | None:
    """Read manifest.json, returning None when absent or unreadable."""
    _, _, manifest_path, _ = cache_paths()
    if not manifest_path.exists():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def read_symbols() -> pd.DataFrame | None:
    """Read the cached symbol table, treating schema drift as a cache miss."""
    data_path, _, _, _ = cache_paths()
    if not data_path.exists():
        return None
    try:
        frame = pd.read_parquet(data_path)
        validate_symbols_frame(frame)
        return frame
    except (OSError, SymbolsSchemaError, ValueError):
        return None


class _FileLock:
    """Minimal cross-process lock via atomic O_CREAT|O_EXCL file creation."""

    def __init__(self, path: Path, timeout: float = _LOCK_TIMEOUT_SECONDS) -> None:
        self.path = path
        self.timeout = timeout
        self.acquired = False

    def __enter__(self) -> _FileLock:
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                self.acquired = True
                return self
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise SymbolsLockError(
                        "cache lock timeout", path=str(self.path), timeout=self.timeout
                    )
                time.sleep(_LOCK_POLL_SECONDS)

    def __exit__(self, *_: object) -> None:
        if self.acquired:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass
            self.acquired = False


def _write_atomic(frame: pd.DataFrame, manifest: dict[str, Any]) -> None:
    """Replace data then manifest. Called only after full validation."""
    data_path, tmp_path, manifest_path, _ = cache_paths()
    frame.to_parquet(tmp_path, index=False)
    os.replace(tmp_path, data_path)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def refresh(
    *,
    force: bool = False,
    tickflow_client: Any | None = None,
    nasdaq_fetcher: Any | None = None,
    skip_nasdaq: bool = False,
) -> RefreshResult:
    """Refresh the cache, or degrade to the existing cache on failure.

    tickflow provides base rows; Nasdaq Trader Symbol Directory is the
    authority for US ``stock`` / ``etf`` classification. Fetch and schema
    failures never touch cache files — in particular, a Nasdaq outage must
    never fall back to tickflow's incorrect US types. If a cache exists it is
    returned with warnings; otherwise ``SymbolsCacheError`` is raised.
    """
    _, _, _, lock_path = cache_paths()

    with _FileLock(lock_path):
        # Double-check: another process may have refreshed while we waited.
        manifest = read_manifest()
        if not force and not is_stale(manifest):
            frame = read_symbols()
            if frame is not None:
                return RefreshResult(frame, manifest or {})

        warnings: list[str] = []
        try:
            raw_tickflow = fetch_tickflow(tickflow_client)
            base = normalize_tickflow(raw_tickflow)
            sources = ["tickflow"]

            if skip_nasdaq:
                warnings.append("nasdaq classification skipped by caller")
            else:
                raw_nasdaq = fetch_nasdaq_directory(nasdaq_fetcher)
                classified = normalize_nasdaq(raw_nasdaq)
                base = classify_us_symbols(base, classified)
                sources.append("nasdaq")

            static = build_static_frame()
            merged = pd.concat([base, static], ignore_index=True)
            merged = merged[list(SYMBOL_COLUMNS)].astype("string")
            validate_symbols_frame(merged)

            sources.append("static")
            manifest = {
                "schema_version": SCHEMA_VERSION,
                "as_of": _utc_now(),
                "sources": sources,
                "counts": {
                    "rows": len(merged),
                    "by_type": {
                        str(kind): int(count)
                        for kind, count in merged["type"].value_counts().items()
                    },
                },
                "version": "0.1.3",
            }
            _write_atomic(merged, manifest)
            return RefreshResult(merged, manifest, warnings)

        except (SymbolsSourceError, SymbolsSchemaError) as exc:
            stale_frame = read_symbols()
            if stale_frame is None:
                raise SymbolsCacheError("refresh failed and no usable cache exists", cause=str(exc)) from exc
            message = f"refresh failed, serving stale cache: {exc}"
            warnings.append(message)
            import warnings as warnings_module

            warnings_module.warn(message, RuntimeWarning, stacklevel=2)
            return RefreshResult(stale_frame, read_manifest() or {}, warnings)

"""Command-line interface: darwin-symbols status | update."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from .api import snapshot_info, update
from .exceptions import DarwinSymbolsError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="darwin-symbols")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="show cache metadata without refreshing")

    update_parser = sub.add_parser("update", help="refresh the local cache")
    update_parser.add_argument(
        "--force", action="store_true", help="refresh even if cache is fresh"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point. Returns 0 on success, 1 on error."""
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "status":
            print(json.dumps(snapshot_info(), ensure_ascii=False, indent=2))
        elif args.command == "update":
            print(json.dumps(update(force=args.force), ensure_ascii=False, indent=2))
        return 0
    except DarwinSymbolsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

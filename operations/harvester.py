"""Retired capability: compatibility errors only; no service or I/O."""
from core.retired_features import main, reject


class TerminalHarvester:
    __init__ = reject


if __name__ == "__main__":
    raise SystemExit(main())

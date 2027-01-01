"""Retired capability: compatibility errors only; no service or I/O."""
from core.retired_features import main, reject
from ui.table_data import ScrapedTable

__all__ = [
    "CleanTextExtractor",
    "LinkExtractor",
    "ScrapedTable",
    "TableExtractor",
    "WebScraper",
    "main",
    "reject",
]


class WebScraper:
    __init__ = reject


class CleanTextExtractor:
    __init__ = reject


class TableExtractor:
    __init__ = reject


class LinkExtractor:
    __init__ = reject


if __name__ == "__main__":
    raise SystemExit(main())

"""Pure local tabular data conversion; no scraping or network behavior."""
import csv
import io
from dataclasses import dataclass, field


@dataclass
class ScrapedTable:
    """Structured representation of an extracted HTML table."""
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    caption: str = ""

    def to_csv(self) -> str:
        output = io.StringIO()
        writer = csv.writer(output)
        if self.headers:
            writer.writerow(self.headers)
        writer.writerows(self.rows)
        return output.getvalue()

    def to_dicts(self) -> list[dict[str, str]]:
        if not self.headers:
            return []
        res = []
        for row in self.rows:
            d = {}
            for i, h in enumerate(self.headers):
                d[h] = row[i] if i < len(row) else ""
            res.append(d)
        return res


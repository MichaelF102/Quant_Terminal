"""Minimal TradingView scanner client built on ``requests``.

Drop-in replacement for the subset of the ``tradingview-screener`` package
API this project uses (the package was removed from PyPI):

    q = Query().set_markets("india").select("name", "close")
    q = q.where(col("RSI") > 50, col("close") > col("SMA50"))
    count, df = q.order_by("market_cap_basic", ascending=False).limit(50).get_scanner_data()

Queries are POSTed to https://scanner.tradingview.com/<market>/scan.
"""

from __future__ import annotations

import copy
from typing import Any, Iterable

import pandas as pd
import requests

SCANNER_URL = "https://scanner.tradingview.com/{market}/scan"
HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko)",
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
}
DEFAULT_TIMEOUT = 20


class col:  # noqa: N801 - lowercase to match the original package's API
    """A scanner field. Comparisons produce filter expressions."""

    def __init__(self, name: str) -> None:
        self.name = name

    @staticmethod
    def _right(other: Any) -> Any:
        # Another column compares against that column's value server-side.
        return other.name if isinstance(other, col) else other

    def _expr(self, operation: str, right: Any) -> dict:
        return {"left": self.name, "operation": operation, "right": right}

    def __gt__(self, other: Any) -> dict:
        return self._expr("greater", self._right(other))

    def __ge__(self, other: Any) -> dict:
        return self._expr("egreater", self._right(other))

    def __lt__(self, other: Any) -> dict:
        return self._expr("less", self._right(other))

    def __le__(self, other: Any) -> dict:
        return self._expr("eless", self._right(other))

    def __eq__(self, other: Any) -> dict:  # type: ignore[override]
        return self._expr("equal", self._right(other))

    def __ne__(self, other: Any) -> dict:  # type: ignore[override]
        return self._expr("nequal", self._right(other))

    __hash__ = object.__hash__

    def isin(self, values: Iterable[Any]) -> dict:
        return self._expr("in_range", list(values))

    def not_in(self, values: Iterable[Any]) -> dict:
        return self._expr("not_in_range", list(values))

    def between(self, low: Any, high: Any) -> dict:
        return self._expr("in_range", [self._right(low), self._right(high)])

    def __repr__(self) -> str:
        return f"col({self.name!r})"


class Query:
    """Immutable-style query builder; each method returns a new Query."""

    def __init__(self) -> None:
        self.market = "america"
        self.query: dict = {
            "markets": ["america"],
            "columns": ["name", "close", "volume", "market_cap_basic"],
            "filter": [],
            "sort": None,
            "range": [0, 50],
            "options": {"lang": "en"},
        }

    def _copy(self) -> "Query":
        new = Query.__new__(Query)
        new.market = self.market
        new.query = copy.deepcopy(self.query)
        return new

    def set_markets(self, *markets: str) -> "Query":
        q = self._copy()
        q.market = markets[0] if len(markets) == 1 else "global"
        q.query["markets"] = list(markets)
        return q

    def select(self, *columns: str) -> "Query":
        q = self._copy()
        q.query["columns"] = list(columns)
        return q

    def where(self, *expressions: dict) -> "Query":
        q = self._copy()
        q.query["filter"] = q.query["filter"] + list(expressions)
        return q

    def order_by(self, column: str, ascending: bool = True) -> "Query":
        q = self._copy()
        q.query["sort"] = {"sortBy": column, "sortOrder": "asc" if ascending else "desc"}
        return q

    def offset(self, n: int) -> "Query":
        q = self._copy()
        q.query["range"][0] = int(n)
        return q

    def limit(self, n: int) -> "Query":
        q = self._copy()
        q.query["range"][1] = q.query["range"][0] + int(n)
        return q

    def get_scanner_data_raw(self, timeout: float = DEFAULT_TIMEOUT) -> dict:
        payload = {k: v for k, v in self.query.items() if v is not None}
        resp = requests.post(
            SCANNER_URL.format(market=self.market),
            json=payload,
            headers=HEADERS,
            timeout=timeout,
        )
        if not resp.ok:
            raise requests.HTTPError(
                f"TradingView scanner HTTP {resp.status_code}: {resp.text[:300]}",
                response=resp,
            )
        return resp.json()

    def get_scanner_data(self, timeout: float = DEFAULT_TIMEOUT) -> tuple[int, pd.DataFrame]:
        """Return (total matching count, DataFrame with 'ticker' + selected columns)."""
        data = self.get_scanner_data_raw(timeout=timeout)
        columns = self.query["columns"]
        rows = [[item.get("s")] + list(item.get("d") or []) for item in data.get("data") or []]
        df = pd.DataFrame(rows, columns=["ticker", *columns])
        return int(data.get("totalCount") or 0), df

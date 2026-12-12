from bisect import bisect_left
from datetime import datetime, timedelta
from typing import Any

from .models import (
    PERIOD_LABELS,
    VALID_PERIODS,
    Period,
    ThemeGroup,
    ThemeTree,
    TickerQuote,
)
from .provider import YFinanceProvider
from .quote_cache import QuoteCache
from .repository import (
    ThemeRepository,
    TickerRepository,
    normalize_ticker,
    split_theme_path,
    validate_theme_path,
)

__all__ = ["PERIOD_LABELS", "VALID_PERIODS", "Core", "Period"]

TRADING_DAYS: dict[str, int] = {"5d": 5, "1mo": 21, "1y": 252}

PERIOD_YEARS: dict[str, int] = {
    "1y": 1,
    "2y": 2,
    "5y": 5,
    "10y": 10,
    "15y": 15,
    "20y": 20,
    "25y": 25,
}

COVERAGE_TOLERANCE: timedelta = timedelta(days=14)


class Core:
    def __init__(
        self,
        period: Period = "1y",
        repository: TickerRepository | None = None,
        provider: YFinanceProvider | None = None,
        theme_repository: ThemeRepository | None = None,
        quote_cache: QuoteCache | None = None,
        cache_ttl: float = 60.0,
        use_cache: bool = True,
    ):
        """``cache_ttl`` bounds how long a quote is reused while its market
        may be trading (both in memory and on disk). ``use_cache=False``
        forces a fetch but still refreshes the disk cache with the result.
        """
        self._validate_period(period)
        self._period: Period = period
        self._repository = repository or TickerRepository()
        self._provider = provider or YFinanceProvider(cache_ttl=int(cache_ttl))
        self._quote_cache = quote_cache or QuoteCache(ttl=cache_ttl)
        self._use_cache = use_cache
        self._tickers: list[str] = self._repository.load()
        self._theme_repository = theme_repository or ThemeRepository()
        # Persisted themes, kept as-is. Members that are not currently
        # tracked are hidden from views but never deleted on load: startup
        # must not write user data (an unexpected ticker list once wiped
        # every theme this way).
        self._themes: dict[str, list[str]] = self._theme_repository.load()

    @property
    def period(self) -> Period:
        return self._period

    @period.setter
    def period(self, value: Period) -> None:
        self._validate_period(value)
        self._period = value

    @property
    def tickers_list(self) -> list[str]:
        return list(self._tickers)

    @tickers_list.setter
    def tickers_list(self, value: list[str]) -> None:
        self.set_ticker_list(value)

    @property
    def themes(self) -> dict[str, list[str]]:
        """Themes restricted to tracked tickers (empty themes omitted)."""
        return self._visible_themes()

    def set_theme(
        self, path: str | list[str], tickers: list[str]
    ) -> dict[str, list[str]]:
        segments = validate_theme_path(path)
        members = [self._validate_ticker(t) for t in tickers if str(t).strip()]
        members = list(dict.fromkeys(members))
        if not members:
            return self.delete_theme(segments)
        self._themes = self._theme_repository.set_theme(segments, members)
        self._track_theme_members(members)
        return self.themes

    def append_to_theme(
        self, path: str | list[str], tickers: list[str]
    ) -> dict[str, list[str]]:
        segments = validate_theme_path(path)
        members = [self._validate_ticker(t) for t in tickers if str(t).strip()]
        members = list(dict.fromkeys(members))
        if not members:
            return self.themes
        self._themes = self._theme_repository.append_to_theme(segments, members)
        self._track_theme_members(members)
        return self.themes

    def _track_theme_members(self, members: list[str]) -> None:
        # Theme members become tracked tickers so they are fetched.
        missing = [t for t in members if t not in self._tickers]
        if missing:
            self._tickers = self._repository.save([*self._tickers, *missing])

    def delete_theme(self, path: str | list[str]) -> dict[str, list[str]]:
        segments = validate_theme_path(path)
        self._themes = self._theme_repository.delete_theme(segments)
        return self.themes

    def clear_themes(self) -> dict[str, list[str]]:
        self._themes = self._theme_repository.clear()
        return self.themes

    def get_grouped_quotes(self) -> list[ThemeGroup]:
        quotes = self.get_quotes()
        return self.group_quotes(quotes)

    def _theme_nodes(self) -> dict[str, dict]:
        """Build an ordered tree from the flat ``TECH/FAANG`` keyed mapping."""
        roots: dict[str, dict] = {}
        for key, members in getattr(self, "_themes", {}).items():
            segments = split_theme_path(key)
            if not segments:
                continue
            cursor = roots
            node: dict | None = None
            for segment in segments:
                node = cursor.setdefault(
                    segment, {"members": [], "children": {}}
                )
                cursor = node["children"]
            if node is not None:
                node["members"] = list(members)
        return roots

    def _themed_symbols(self) -> set[str]:
        themes = getattr(self, "_themes", {})
        return {m for members in themes.values() for m in members}

    def get_grouped_symbols(self) -> list[ThemeTree]:
        """Theme grouping for loading placeholders (no fetch needed)."""
        groups = self._symbol_tree(self._theme_nodes())
        ungrouped = [t for t in self._tickers if t not in self._themed_symbols()]
        if ungrouped:
            groups.append(ThemeTree(name=None, symbols=ungrouped))
        return groups

    def _symbol_tree(self, roots: dict[str, dict]) -> list[ThemeTree]:
        groups: list[ThemeTree] = []
        for name, node in roots.items():
            tracked = [m for m in node["members"] if m in self._tickers]
            children = self._symbol_tree(node["children"])
            if tracked or children:
                groups.append(
                    ThemeTree(name=name, symbols=tracked, children=children)
                )
        return groups

    def group_quotes(self, quotes: list[TickerQuote]) -> list[ThemeGroup]:
        by_symbol = {q.symbol: q for q in quotes}
        groups = self._quote_tree(self._theme_nodes(), by_symbol)
        themed_symbols = self._themed_symbols()
        ungrouped = [q for q in quotes if q.symbol not in themed_symbols]
        if ungrouped:
            # Preserve ticker-list order for ungrouped members.
            order = {t: i for i, t in enumerate(self._tickers)}
            ungrouped.sort(key=lambda q: order.get(q.symbol, len(order)))
            groups.append(ThemeGroup(theme=None, quotes=ungrouped))
        return groups

    def _quote_tree(
        self, roots: dict[str, dict], by_symbol: dict[str, TickerQuote]
    ) -> list[ThemeGroup]:
        groups: list[ThemeGroup] = []
        for name, node in roots.items():
            members = [by_symbol[m] for m in node["members"] if m in by_symbol]
            children = self._quote_tree(node["children"], by_symbol)
            if members or children:
                groups.append(
                    ThemeGroup(theme=name, quotes=members, children=children)
                )
        return groups

    def get_quotes(self) -> list[TickerQuote]:
        if not self._tickers:
            return []
        quotes = {
            symbol: quote
            for symbol in self._tickers
            if (quote := self._cached_quote(symbol)) is not None
        }
        missing = [t for t in self._tickers if t not in quotes]
        if missing:
            now = datetime.now()
            histories = self._provider.fetch(missing, self._period)
            for symbol in missing:
                hist = histories.get(symbol)
                quote = self._build_quote(symbol, hist, self._period, now)
                self._remember(quote, hist)
                quotes[symbol] = quote
            self._quote_cache.save()
        return [quotes[symbol] for symbol in self._tickers]

    def _cached_quote(self, symbol: str) -> TickerQuote | None:
        if not self._use_cache:
            return None
        return self._quote_cache.get(symbol, self._period)

    def _remember(self, quote: TickerQuote, hist: object) -> None:
        if quote.error is None:
            self._quote_cache.put(
                quote, self._period, hist, self._provider.timezone(quote.symbol)
            )

    def get_ticker_list(self) -> list[TickerQuote]:
        return self.get_quotes()

    def set_ticker_list(self, tickers: list[str]) -> list[str]:
        self._tickers = self._repository.save(tickers)
        return list(self._tickers)

    def append_item_to_ticker_list(self, ticker: str) -> list[str]:
        symbol = self._validate_ticker(ticker)
        if symbol not in self._tickers:
            self._tickers = self._repository.save([*self._tickers, symbol])
        return list(self._tickers)

    def remove_item_from_ticker_list(self, ticker: str) -> list[str]:
        symbol = normalize_ticker(ticker)
        if symbol in self._tickers:
            remaining = [t for t in self._tickers if t != symbol]
            self._tickers = self._repository.save(remaining)
            theme_repo = getattr(self, "_theme_repository", None)
            if theme_repo is not None:
                theme_repo.remove_ticker(symbol)
                self._themes = theme_repo.load()
            elif hasattr(self, "_themes"):
                for name in list(self._themes.keys()):
                    if symbol in self._themes[name]:
                        self._themes[name] = [
                            t for t in self._themes[name] if t != symbol
                        ]
                        if not self._themes[name]:
                            del self._themes[name]
        return list(self._tickers)

    def _visible_themes(self) -> dict[str, list[str]]:
        """Read-only view: drop untracked members. Never persists."""
        tracked = set(self._tickers)
        visible: dict[str, list[str]] = {}
        for name, members in getattr(self, "_themes", {}).items():
            remaining = [t for t in members if t in tracked]
            if remaining:
                visible[name] = remaining
        return visible

    def get_quote(self, ticker: str) -> TickerQuote:
        """Fetch a one-shot quote for a single ticker without touching the saved list."""
        symbol = self._validate_ticker(ticker)
        cached = self._cached_quote(symbol)
        if cached is not None:
            return cached
        hist = self._provider.fetch_one(symbol, self._period)
        quote = self._build_quote(symbol, hist, self._period, datetime.now())
        self._remember(quote, hist)
        self._quote_cache.save()
        return quote

    def _fetch_single_ticker(self, ticker: str) -> TickerQuote:
        return self.get_quote(ticker)

    def _get_percentage_change(
        self, hist: object, offset: int, current_price: float
    ) -> float:
        ref = self._row_average(hist, offset)
        return self._pct_change(current_price, ref)

    def _build_quote(
        self, symbol: str, hist: object, period: str, now: datetime
    ) -> TickerQuote:
        if hist is None:
            return TickerQuote(symbol=symbol, average=float("nan"), error="no data")
        try:
            length = len(hist)  # type: ignore[arg-type]
        except TypeError:
            return TickerQuote(symbol=symbol, average=float("nan"), error="no data")
        if length == 0:
            return TickerQuote(symbol=symbol, average=float("nan"), error="no data")
        last_idx = self._last_valid_index(hist, length - 1)
        if last_idx < 0:
            return TickerQuote(symbol=symbol, average=float("nan"), error="no data")
        try:
            current = self._row_average(hist, last_idx)
        except (KeyError, IndexError, ValueError):
            return TickerQuote(symbol=symbol, average=float("nan"), error="no data")
        changes: dict[str, float] = {}
        for label in PERIOD_LABELS[period]:
            try:
                ref_idx = self._reference_index(
                    hist, label, period, last_idx, now, length
                )
                ref = self._row_average(hist, ref_idx)
                changes[label] = self._pct_change(current, ref)
            except (KeyError, IndexError, ValueError, ZeroDivisionError):
                continue
        coverage_start, truncated = self._coverage(hist, period, now)
        return TickerQuote(
            symbol=symbol,
            average=current,
            changes=changes,
            coverage_start=coverage_start,
            window_truncated=truncated,
        )

    def _coverage(
        self, hist: object, period: str, now: datetime
    ) -> tuple[datetime | None, bool]:
        index = getattr(hist, "index", None)
        if index is None or len(index) == 0:
            return None, False
        start = self._as_naive_datetime(index[0])
        if start is None:
            return None, False
        expected = self._window_expected_start(period, now)
        truncated = expected is not None and start > expected + COVERAGE_TOLERANCE
        return start, truncated

    def _window_expected_start(
        self, period: str, now: datetime
    ) -> datetime | None:
        if period == "max":
            return None
        if period == "ytd":
            return datetime(now.year, 1, 1)
        if period == "5d":
            return now - timedelta(days=7)
        if period == "1mo":
            return now - timedelta(days=31)
        years = PERIOD_YEARS.get(period)
        if years is not None:
            return self._years_ago(now, years)
        return None

    @staticmethod
    def _years_ago(now: datetime, years: int) -> datetime:
        try:
            return now.replace(year=now.year - years)
        except ValueError:
            return now.replace(year=now.year - years, day=28)

    @staticmethod
    def _as_naive_datetime(value: object) -> datetime | None:
        ts = value
        if hasattr(ts, "to_pydatetime"):
            ts = ts.to_pydatetime()  # type: ignore[union-attr]
        if isinstance(ts, datetime):
            return ts.replace(tzinfo=None) if ts.tzinfo is not None else ts
        return None

    def _last_valid_index(self, hist: object, start: int) -> int:
        for idx in range(start, -1, -1):
            try:
                self._row_average(hist, idx)
                return idx
            except (KeyError, IndexError, ValueError):
                continue
        return -1

    def _reference_index(
        self,
        hist: object,
        label: str,
        period: str,
        last_idx: int,
        now: datetime,
        length: int,
    ) -> int:
        if label == period:
            return 0
        if label == "ytd":
            return self._ytd_start_index(hist, last_idx, now)
        lookback = TRADING_DAYS.get(label)
        if lookback is not None:
            return max(0, last_idx - lookback)
        years = PERIOD_YEARS.get(label)
        if years is not None:
            return self._dated_reference_index(hist, years, last_idx, now)
        return 0

    def _dated_reference_index(
        self, hist: object, years: int, last_idx: int, now: datetime
    ) -> int:
        expected = self._years_ago(now, years)
        index = getattr(hist, "index", None)
        if index is None:
            return 0
        # The index is sorted ascending, so binary search finds the first row
        # on/after ``expected`` in O(log n) element reads. A linear scan here
        # dominated runtime for long windows (~16k rows per ticker on "max").
        try:
            pos = bisect_left(
                range(last_idx + 1),
                expected,
                key=lambda i: self._as_naive_datetime(index[i]),
            )
        except TypeError:  # non-datetime entries: fall back to a scan
            for i in range(last_idx + 1):
                when = self._as_naive_datetime(index[i])
                if when is not None and when >= expected:
                    return i
            return 0
        return pos if pos <= last_idx else 0

    def _ytd_start_index(self, hist: object, last_idx: int, now: datetime) -> int:
        def year_of(i: int) -> int:
            ts = index[i]
            return ts.year if hasattr(ts, "year") else int(str(ts)[:4])

        try:
            index = hist.index  # type: ignore[union-attr]
            pos = bisect_left(range(last_idx + 1), now.year, key=year_of)
            if pos <= last_idx:
                return pos
        except (IndexError, AttributeError, ValueError, TypeError):
            pass
        return 0

    def _row_average(self, hist: Any, idx: int) -> float:
        import math

        high: Any = self._cell(hist, idx, "high", fallback_pos=1)
        low: Any = self._cell(hist, idx, "low", fallback_pos=2)
        if high is None or low is None:
            raise ValueError("missing price")
        high_f = float(high)  # type: ignore[arg-type]
        low_f = float(low)  # type: ignore[arg-type]
        if math.isnan(high_f) or math.isnan(low_f):
            raise ValueError("missing price")
        return (high_f + low_f) / 2

    def _cell(self, hist: Any, idx: int, name: str, fallback_pos: int) -> Any:
        frame = hist
        cols = getattr(frame, "columns", None)
        if cols is not None:
            names = (
                list(cols)
                if not hasattr(cols, "nlevels") or cols.nlevels == 1
                else None
            )
            if names is None:
                try:
                    flat = frame.copy()  # type: ignore[union-attr]
                    flat.columns = cols.get_level_values(-1)
                    frame = flat
                    names = list(flat.columns)
                except (AttributeError, ValueError):
                    names = []
            lowered = {str(c).lower(): c for c in names}
            if name in lowered:
                return frame[lowered[name]].iloc[idx]  # type: ignore[index]
        iloc = getattr(frame, "iloc", None)
        if iloc is not None:
            return iloc[idx].iloc[fallback_pos]
        raise KeyError(name)

    @staticmethod
    def _pct_change(current: float, reference: float) -> float:
        if reference == 0:
            raise ZeroDivisionError("zero reference price")
        return round(((current - reference) / reference) * 100, 2)

    @staticmethod
    def _validate_period(period: str) -> None:
        if period not in VALID_PERIODS:
            raise ValueError(
                f"invalid period {period!r}, expected one of {VALID_PERIODS}"
            )

    @staticmethod
    def _validate_ticker(ticker: str) -> str:
        symbol = normalize_ticker(ticker)
        if not symbol or len(symbol) > 12:
            raise ValueError(f"invalid ticker {ticker!r}")
        if not all(c.isalnum() or c in ".-" for c in symbol):
            raise ValueError(f"invalid ticker {ticker!r}")
        return symbol

    def _get_ticker_list_dir(self) -> object:
        return self._repository.path

    def _get_ticker_list(self) -> list[str]:
        self._tickers = self._repository.load()
        return list(self._tickers)

    def _set_ticker_list(self, tickers: list[str]) -> list[str]:
        return self.set_ticker_list(tickers)

"""Persistent cache of computed quotes, so repeat runs can skip the network.

Only the handful of numbers the table needs are stored (not price history),
which means a cache hit never imports ``yfinance``/``pandas`` -- that import
alone is roughly half of a cold run's wall time.

A cached quote is served when either:

* it is younger than ``ttl`` seconds (protects the API from rapid re-runs), or
* its exchange has been closed since it was fetched and still is (evenings and
  weekends in the exchange's own timezone), so the data cannot have changed.

24/7 assets (crypto trades on weekends and reports in UTC) are never treated
as closed. Exchange holidays count as "open", which only costs a refetch.
"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from platformdirs import user_cache_dir

from .models import TickerQuote
from .repository import data_dir_override, write_atomic

APP_NAME = "Stock Stalker"
# v2: per-column truncation and calendar-based lookbacks/YTD base.
CACHE_VERSION = 2

# Local exchange hours treated as "possibly trading". Wide on purpose: no
# major exchange's regular session (plus data delay) runs outside 04:00-18:00
# local, so anything fetched after 18:00 is the settled daily bar.
SESSION_OPEN_HOUR = 4
SESSION_SETTLED_HOUR = 18

# Entries older than this are dropped on save to keep the file small.
MAX_ENTRY_AGE = timedelta(days=7)


def default_cache_path() -> Path:
    override = data_dir_override()
    if override is not None:
        return override / "cache" / "quotes.json"
    return Path(user_cache_dir(APP_NAME, appauthor=False)) / "quotes.json"


def next_session_open(local: datetime) -> date | None:
    """Date of the next session open if ``local`` is in a closed window.

    Two instants in the same closed window (e.g. Friday 19:00 and Sunday
    noon) return the same date, which is how freshness is decided. Returns
    None while the market may be trading.
    """
    weekday = local.weekday()
    hour = local.hour
    if weekday < 5 and SESSION_OPEN_HOUR <= hour < SESSION_SETTLED_HOUR:
        return None
    day = local.date()
    if weekday < 5 and hour < SESSION_OPEN_HOUR:
        return day  # early morning: opens later today
    day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def market_profile(
    hist: Any, tz_name: str | None, symbol: str = ""
) -> tuple[str | None, bool]:
    """(exchange timezone name, trades_24_7) for a ticker.

    ``tz_name`` comes from the provider: batched downloads drop timezone info
    from the index. Weekend bars in the history mark a 24/7 asset.
    """
    index = getattr(hist, "index", None)
    if tz_name is None:
        tz = getattr(index, "tz", None)
        tz_name = str(tz) if tz is not None else None
    always_open = tz_name is None or tz_name.upper() in {"UTC", "GMT", "ETC/UTC"}
    # Futures (ES=F) and FX (EURUSD=X) trade nearly around the clock on
    # weekdays, so evenings are not a closed window for them.
    always_open = always_open or "=" in symbol
    if not always_open and index is not None:
        dayofweek = getattr(index, "dayofweek", None)
        if dayofweek is not None:
            always_open = bool((dayofweek >= 5).any())
    return tz_name, always_open


class QuoteCache:
    def __init__(self, path: Path | None = None, ttl: float = 60.0):
        self.path = path or default_cache_path()
        self.ttl = ttl
        self._entries: dict[str, dict[str, Any]] | None = None
        self._dirty = False

    @staticmethod
    def _key(symbol: str, period: str) -> str:
        return f"{period}|{symbol}"

    def _load(self) -> dict[str, dict[str, Any]]:
        if self._entries is None:
            self._entries = {}
            try:
                payload = json.loads(self.path.read_text(encoding="utf-8"))
                if (
                    isinstance(payload, dict)
                    and payload.get("version") == CACHE_VERSION
                    and isinstance(payload.get("entries"), dict)
                ):
                    self._entries = payload["entries"]
            except (OSError, ValueError, UnicodeDecodeError):
                pass  # missing or corrupt cache == empty cache
        return self._entries

    def get(
        self, symbol: str, period: str, now: datetime | None = None
    ) -> TickerQuote | None:
        entry = self._load().get(self._key(symbol, period))
        if not isinstance(entry, dict):
            return None
        try:
            fetched = datetime.fromisoformat(entry["fetched_at"])
            now = now or datetime.now(timezone.utc)
            if not self._is_fresh(fetched, now, entry):
                return None
            coverage = entry.get("coverage_start")
            return TickerQuote(
                symbol=symbol,
                average=float(entry["average"]),
                changes={str(k): float(v) for k, v in entry["changes"].items()},
                coverage_start=(
                    datetime.fromisoformat(coverage) if coverage else None
                ),
                window_truncated=bool(entry.get("window_truncated", False)),
                truncated_labels=tuple(
                    str(x) for x in entry.get("truncated_labels", [])
                ),
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            return None

    def _is_fresh(
        self, fetched: datetime, now: datetime, entry: dict[str, Any]
    ) -> bool:
        age = (now - fetched).total_seconds()
        if age < 0:
            return False  # clock went backwards: don't trust the entry
        if age < self.ttl:
            return True
        tz_name = entry.get("tz")
        if entry.get("always_open") or not tz_name:
            return False
        try:
            from zoneinfo import ZoneInfo

            tz = ZoneInfo(tz_name)
        except (KeyError, ValueError, OSError):
            # ZoneInfoNotFoundError (a KeyError) covers unknown zones and a
            # missing tz database (no tzdata on Windows): be safe, refetch.
            return False
        window = next_session_open(fetched.astimezone(tz))
        return window is not None and window == next_session_open(
            now.astimezone(tz)
        )

    def put(
        self,
        quote: TickerQuote,
        period: str,
        hist: Any,
        tz_name: str | None = None,
        now: datetime | None = None,
    ) -> None:
        if quote.error is not None:
            return  # never cache failures; retry them next run
        tz_name, always_open = market_profile(hist, tz_name, quote.symbol)
        now = now or datetime.now(timezone.utc)
        self._load()[self._key(quote.symbol, period)] = {
            "fetched_at": now.isoformat(),
            "average": quote.average,
            "changes": dict(quote.changes),
            "coverage_start": (
                quote.coverage_start.isoformat() if quote.coverage_start else None
            ),
            "window_truncated": quote.window_truncated,
            "truncated_labels": list(quote.truncated_labels),
            "tz": tz_name,
            "always_open": always_open,
        }
        self._dirty = True

    def save(self, now: datetime | None = None) -> None:
        if not self._dirty or self._entries is None:
            return
        now = now or datetime.now(timezone.utc)
        kept: dict[str, dict[str, Any]] = {}
        for key, entry in self._entries.items():
            try:
                fetched = datetime.fromisoformat(entry["fetched_at"])
            except (KeyError, TypeError, ValueError):
                continue
            if now - fetched <= MAX_ENTRY_AGE:
                kept[key] = entry
        self._entries = kept
        payload = {"version": CACHE_VERSION, "entries": kept}
        try:
            write_atomic(self.path, json.dumps(payload), backup=False)
            self._dirty = False
        except OSError:
            pass  # caching is best-effort; never fail the run over it

    def clear(self) -> None:
        self._entries = {}
        self._dirty = False
        try:
            self.path.unlink()
        except OSError:
            pass

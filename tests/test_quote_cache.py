from datetime import date, datetime, timedelta, timezone

from test_core import FakeHist, make_core

from stock_stalker.models import TickerQuote
from stock_stalker.quote_cache import QuoteCache, next_session_open

NY = "America/New_York"
UTC = timezone.utc


def _quote(symbol="AAPL", avg=110.0):
    return TickerQuote(
        symbol=symbol,
        average=avg,
        changes={"5d": 1.5, "1y": -2.25},
        coverage_start=datetime(2025, 12, 11),
    )


def _ny(y, m, d, h, mi=0):
    """A New York wall-clock time expressed in UTC (EST, UTC-5, in December)."""
    return datetime(y, m, d, h, mi, tzinfo=UTC) + timedelta(hours=5)


def test_next_session_open_windows():
    fri_evening = datetime(2026, 12, 11, 19)  # Friday
    assert next_session_open(datetime(2026, 12, 11, 10)) is None  # trading
    assert next_session_open(fri_evening) == date(2026, 12, 14)  # Monday
    assert next_session_open(datetime(2026, 12, 13, 12)) == date(2026, 12, 14)
    assert next_session_open(datetime(2026, 12, 14, 3)) == date(2026, 12, 14)
    assert next_session_open(datetime(2026, 12, 14, 4)) is None


def test_roundtrip_within_ttl(tmp_path):
    path = tmp_path / "q.json"
    cache = QuoteCache(path=path, ttl=60)
    t0 = _ny(2026, 12, 10, 11)
    cache.put(_quote(), "1y", hist=None, tz_name=NY, now=t0)
    cache.save(now=t0)
    fresh = QuoteCache(path=path, ttl=60)  # new process reads from disk
    hit = fresh.get("AAPL", "1y", now=t0 + timedelta(seconds=30))
    assert hit == _quote()
    assert fresh.get("AAPL", "5d", now=t0) is None  # keyed by period


def test_expires_while_market_open(tmp_path):
    cache = QuoteCache(path=tmp_path / "q.json", ttl=60)
    t0 = _ny(2026, 12, 10, 11)
    cache.put(_quote(), "1y", hist=None, tz_name=NY, now=t0)
    assert cache.get("AAPL", "1y", now=t0 + timedelta(seconds=61)) is None


def test_fresh_across_closed_weekend(tmp_path):
    cache = QuoteCache(path=tmp_path / "q.json", ttl=60)
    fetched = _ny(2026, 12, 11, 19)  # Friday after close
    cache.put(_quote(), "1y", hist=None, tz_name=NY, now=fetched)
    assert cache.get("AAPL", "1y", now=_ny(2026, 12, 13, 15)) is not None
    assert cache.get("AAPL", "1y", now=_ny(2026, 12, 14, 9, 30)) is None


def test_fetched_during_session_not_reused_after_close(tmp_path):
    cache = QuoteCache(path=tmp_path / "q.json", ttl=60)
    cache.put(_quote(), "1y", hist=None, tz_name=NY, now=_ny(2026, 12, 11, 15))
    # Bar was still forming at 15:00, so it must be refetched in the evening.
    assert cache.get("AAPL", "1y", now=_ny(2026, 12, 11, 20)) is None


def test_crypto_never_frozen(tmp_path):
    cache = QuoteCache(path=tmp_path / "q.json", ttl=60)
    fetched = _ny(2026, 12, 11, 19)
    cache.put(_quote("BTC-USD"), "1y", hist=None, tz_name="UTC", now=fetched)
    assert cache.get("BTC-USD", "1y", now=_ny(2026, 12, 12, 10)) is None


def test_weekend_bars_mark_always_open(tmp_path):
    import pandas as pd

    hist = pd.DataFrame(
        {"High": [1.0, 1.0], "Low": [1.0, 1.0]},
        index=pd.to_datetime(["2026-12-05", "2026-12-06"]),  # Sat, Sun
    )
    cache = QuoteCache(path=tmp_path / "q.json", ttl=60)
    fetched = _ny(2026, 12, 11, 19)
    cache.put(_quote("XYZ"), "1y", hist=hist, tz_name=NY, now=fetched)
    assert cache.get("XYZ", "1y", now=_ny(2026, 12, 12, 10)) is None


def test_errors_not_cached_and_corrupt_file_ignored(tmp_path):
    path = tmp_path / "q.json"
    path.write_text("{not json", encoding="utf-8")
    cache = QuoteCache(path=path, ttl=60)
    assert cache.get("AAPL", "1y") is None
    cache.put(TickerQuote("AAPL", float("nan"), error="no data"), "1y", None)
    cache.save()
    assert path.read_text(encoding="utf-8") == "{not json"  # nothing to write


def test_old_entries_pruned_on_save(tmp_path):
    path = tmp_path / "q.json"
    cache = QuoteCache(path=path, ttl=60)
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    cache.put(_quote("OLD"), "1y", None, NY, now=t0)
    cache.put(_quote("NEW"), "1y", None, NY, now=t0 + timedelta(days=9))
    cache.save(now=t0 + timedelta(days=9))
    assert "OLD" not in path.read_text(encoding="utf-8")


def test_core_serves_cache_and_fetches_only_missing(tmp_path):
    frames = {
        "AAPL": FakeHist([100.0] * 30, [100.0] * 30),
        "MSFT": FakeHist([50.0] * 30, [50.0] * 30),
    }
    core, _, provider = make_core(tmp_path, period="1mo", frames=frames)
    core.set_ticker_list(["AAPL"])
    calls = []
    provider.fetch = lambda tickers, period: calls.append(list(tickers)) or {
        t: frames[t] for t in tickers
    }
    first = core.get_quotes()
    core.set_ticker_list(["AAPL", "MSFT"])
    second = core.get_quotes()
    assert calls == [["AAPL"], ["MSFT"]]  # AAPL came from cache
    assert second[0] == first[0] and second[1].average == 50.0


def test_use_cache_false_forces_fetch(tmp_path):
    from stock_stalker.core import Core
    from stock_stalker.repository import TickerRepository

    frames = {"AAPL": FakeHist([100.0] * 30, [100.0] * 30)}
    core, repo, provider = make_core(tmp_path, period="1mo", frames=frames)
    core.set_ticker_list(["AAPL"])
    core.get_quotes()
    forced = Core(
        period="1mo", repository=TickerRepository(path=repo.path),
        provider=provider, use_cache=False,
    )
    forced.get_quotes()
    assert provider.fetch_calls == 2


def test_watch_ttl_stays_below_interval():
    from stock_stalker.main import _cache_ttl

    assert _cache_ttl(False, 60) == 60
    for interval in (1, 30, 60, 300):
        assert _cache_ttl(True, interval) < interval
    assert _cache_ttl(True, 300) == 60


def test_refresh_flag_disables_cache(monkeypatch):
    from stock_stalker import main as main_module

    seen = {}

    def _fake_init(self, period="1y", cache_ttl=60.0, use_cache=True, **kw):
        seen.update(cache_ttl=cache_ttl, use_cache=use_cache)
        self._period, self._tickers, self._themes = period, [], {}

    monkeypatch.setattr(main_module.Core, "__init__", _fake_init)
    monkeypatch.setattr(main_module.CLI, "display_live", lambda *a, **k: None)
    main_module.main(["--refresh"])
    assert seen == {"cache_ttl": 60.0, "use_cache": False}

"""Market edge cases: year boundaries, 24/7 assets, IPOs, halts, odd symbols."""

import io
from datetime import datetime

import pandas as pd
import pytest
from rich.console import Console
from test_core import make_core

from stock_stalker.cli import CLI, format_price, no_data_hint
from stock_stalker.models import TickerQuote
from stock_stalker.provider import YFinanceProvider
from stock_stalker.quote_cache import QuoteCache
from stock_stalker.repository import is_valid_ticker


def frame(dates, values):
    values = [float(v) for v in values]
    return pd.DataFrame(
        {"High": values, "Low": values}, index=pd.DatetimeIndex(dates)
    )


def quote(tmp_path, hist, period, now):
    core, _, _ = make_core(tmp_path, period=period)
    return core._build_quote("X", hist, period, now)


# --- YTD -------------------------------------------------------------------

def test_ytd_before_first_session_of_year_is_zero(tmp_path):
    """Jan 2 before the year's first bar used to show the whole window."""
    dates = pd.bdate_range("2025-01-02", "2025-12-31")
    q = quote(tmp_path, frame(dates, range(1, len(dates) + 1)), "1y",
              datetime(2026, 1, 2, 8))
    assert q.changes["ytd"] == 0.0
    assert "ytd" not in q.truncated_labels


def test_ytd_measured_from_previous_year_close(tmp_path):
    dates = list(pd.bdate_range("2025-06-02", "2025-12-31")) + [
        pd.Timestamp("2026-01-02"), pd.Timestamp("2026-01-05")]
    values = [100.0] * (len(dates) - 3) + [50.0, 55.0, 55.0]
    q = quote(tmp_path, frame(dates, values), "1y", datetime(2026, 1, 5, 18))
    assert q.changes["ytd"] == pytest.approx(10.0)  # 50 -> 55, first day counted


def test_ytd_for_ticker_listed_this_year_is_marked(tmp_path):
    dates = pd.bdate_range("2026-03-02", "2026-12-11")
    q = quote(tmp_path, frame(dates, range(1, len(dates) + 1)), "1y",
              datetime(2026, 12, 12))
    assert "ytd" in q.truncated_labels


def test_ytd_period_window_reaches_into_december():
    kwargs = YFinanceProvider._window_kwargs("ytd")
    assert kwargs == {"start": f"{datetime.now().year - 1}-12-01"}


# --- calendar lookbacks (24/7 assets) ---------------------------------------

def test_crypto_1y_is_a_calendar_year_not_252_rows(tmp_path):
    dates = pd.date_range("2024-12-12", "2026-12-12", freq="D")  # every day
    values = list(range(1, len(dates) + 1))
    q = quote(tmp_path, frame(dates, values), "2y", datetime(2026, 12, 12, 12))
    ref = values[dates.get_loc(pd.Timestamp("2025-12-12"))]  # same date last year
    assert q.changes["1y"] == pytest.approx(round((values[-1] - ref) / ref * 100, 2))


def test_1mo_is_a_calendar_month(tmp_path):
    dates = pd.date_range("2026-01-01", "2026-03-31", freq="D")
    values = list(range(1, len(dates) + 1))
    q = quote(tmp_path, frame(dates, values), "1y", datetime(2026, 3, 31, 12))
    ref = values[dates.get_loc(pd.Timestamp("2026-02-28"))]  # Mar 31 -> Feb 28
    assert q.changes["1mo"] == pytest.approx(round((values[-1] - ref) / ref * 100, 2))


# --- IPOs and halts ----------------------------------------------------------

def test_ipo_today_shows_na_not_zero(tmp_path):
    q = quote(tmp_path, frame(["2026-12-11"], [10.0]), "1y", datetime(2026, 12, 11, 18))
    assert q.changes == {}  # every column would compare the bar to itself


def test_recent_ipo_marks_every_limited_column(tmp_path):
    dates = pd.bdate_range("2026-11-19", "2026-12-11")  # 17 sessions
    q = quote(tmp_path, frame(dates, range(100, 100 + len(dates))), "1y",
              datetime(2026, 12, 12))
    assert "5d" in q.changes and "5d" not in q.truncated_labels
    assert set(q.truncated_labels) == {"1mo", "ytd", "1y"}
    assert q.window_truncated


def test_halted_stock_month_change_is_zero(tmp_path):
    dates = pd.bdate_range("2025-01-02", "2026-09-30")  # nothing since October
    q = quote(tmp_path, frame(dates, range(1, len(dates) + 1)), "2y",
              datetime(2026, 12, 12))
    assert q.changes["1mo"] == 0.0


# --- symbols -----------------------------------------------------------------

@pytest.mark.parametrize("symbol", [
    "AAPL", "BRK-B", "VOD.L", "MEGACPO.MX", "BTC-USD", "^GSPC", "ES=F", "EURUSD=X",
    "TLEVISACPO.MX", "LIVEPOLC-1.MX", "PE&OLES.MX", "SPXW261218C05000000",
])
def test_valid_symbols(symbol):
    assert is_valid_ticker(symbol)


@pytest.mark.parametrize("symbol", [
    "", "^", "=F", "^^X", "A^B", "-A", ".A", "AB$", "A B", "&A", "A" * 33,
])
def test_invalid_symbols(symbol):
    assert not is_valid_ticker(symbol)


def test_peek_invalid_symbol_is_a_clean_error(capsys):
    from stock_stalker.main import main

    with pytest.raises(SystemExit) as exc:
        main(["--peek", "AB$"])
    assert exc.value.code == 2
    assert "invalid ticker" in capsys.readouterr().err


def test_newlist_rejects_invalid_symbols_without_saving(capsys):
    from stock_stalker.main import main
    from stock_stalker.repository import TickerRepository

    before = TickerRepository().load()
    with pytest.raises(SystemExit):
        main(["--newlist", "AAPL", "BAD$"])
    assert TickerRepository().load() == before


def test_no_data_hints():
    assert "BRK-B" in no_data_hint("BRK.B")
    assert "delisted, renamed" in no_data_hint("SQ")
    assert "delisted, renamed" in no_data_hint("VOD.LON")


def test_futures_never_frozen_in_cache(tmp_path):
    from datetime import timedelta, timezone

    cache = QuoteCache(path=tmp_path / "q.json", ttl=60)
    fri_evening_ny = datetime(2026, 12, 12, 0, tzinfo=timezone.utc)  # Fri 19:00 ET
    cache.put(TickerQuote("ES=F", 6000.0), "1y", None, "America/New_York",
              now=fri_evening_ny)
    assert cache.get("ES=F", "1y", now=fri_evening_ny + timedelta(hours=2)) is None


# --- rendering -----------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    (1234.5, "1234.50"), (1.0, "1.00"), (0.5, "0.500"), (0.0123, "0.0123"),
    (0.0000123, "0.0000123"), (0.0, "0.00"),
])
def test_format_price(value, expected):
    assert format_price(value) == expected


def test_cli_marks_each_limited_column_and_lists_them():
    stream = io.StringIO()
    cli = CLI(period="1y", console=Console(file=stream, width=140))
    cli.display_stock_data([TickerQuote(
        "ANT", 119.28, changes={"5d": -0.5, "1mo": 14.79, "ytd": 14.79, "1y": 14.79},
        coverage_start=datetime(2026, 11, 19), window_truncated=True,
        truncated_labels=("1mo", "ytd", "1y"),
    )])
    out = stream.getvalue()
    assert out.count("14.79%*") == 3 and "-0.50%*" not in out
    assert "ANT: 1mo, ytd, 1y windows limited to available history since 2026-11-19" in out


def test_cache_roundtrips_truncated_labels(tmp_path):
    cache = QuoteCache(path=tmp_path / "q.json", ttl=60)
    q = TickerQuote("ANT", 1.0, changes={"1y": 2.0}, window_truncated=True,
                    truncated_labels=("1mo", "1y"))
    cache.put(q, "1y", None, "America/New_York")
    cache.save()
    assert QuoteCache(path=tmp_path / "q.json", ttl=60).get("ANT", "1y") == q


@pytest.mark.parametrize("raw, expected", [
    (["NVDA"], ["NVDA"]),
    (["NVDA", "GOOG", "AAPL"], ["NVDA", "GOOG", "AAPL"]),
    (["NVDA,GOOG", "aapl"], ["NVDA", "GOOG", "AAPL"]),
    (["NVDA,", "nvda", "GOOG"], ["NVDA", "GOOG"]),
])
def test_parse_peek(raw, expected):
    from stock_stalker.main import _parse_peek

    assert _parse_peek(raw) == expected


def test_peek_multiple_with_one_invalid_is_a_clean_error(capsys):
    from stock_stalker.main import main

    with pytest.raises(SystemExit) as exc:
        main(["--peek", "NVDA", "AB$", "GOOG"])
    assert exc.value.code == 2
    assert "invalid ticker" in capsys.readouterr().err


def test_peek_only_commas_is_a_clean_error(capsys):
    from stock_stalker.main import main

    with pytest.raises(SystemExit) as exc:
        main(["--peek", ","])
    assert exc.value.code == 2
    assert "at least one ticker" in capsys.readouterr().err

"""Regression tests: user data must survive startup, list edits and crashes."""

import json

from test_core import FakeProvider

from stock_stalker import quote_cache, repository
from stock_stalker.core import Core
from stock_stalker.repository import (
    ThemeRepository,
    TickerRepository,
    backup_path,
    write_atomic,
)


def _seed(tmp_path, tickers, themes):
    tickers_repo = TickerRepository(path=tmp_path / "stocks.csv")
    tickers_repo.save(tickers)
    theme_repo = ThemeRepository(path=tmp_path / "themes.json")
    theme_repo.save(themes)
    return tickers_repo, theme_repo


def _core(tickers_repo, theme_repo):
    return Core(
        period="1y",
        repository=tickers_repo,
        theme_repository=theme_repo,
        provider=FakeProvider({}),
    )


def test_startup_never_rewrites_themes(tmp_path):
    """The original incident: a Core whose ticker list lacks the themed
    tickers used to prune and save, wiping themes.json."""
    tickers_repo, theme_repo = _seed(
        tmp_path, ["AAPL"], {"TECH": ["MSFT", "ARM"], "TECH/FAANG": ["GOOG"]}
    )
    before = theme_repo.path.read_bytes()
    core = _core(tickers_repo, theme_repo)
    assert theme_repo.path.read_bytes() == before
    assert core.themes == {}  # untracked members are hidden, not deleted


def test_replacing_list_keeps_dormant_theme_members(tmp_path):
    tickers_repo, theme_repo = _seed(
        tmp_path, ["MSFT", "GOOG"], {"TECH": ["MSFT", "GOOG"]}
    )
    core = _core(tickers_repo, theme_repo)
    core.set_ticker_list(["MSFT"])
    assert core.themes == {"TECH": ["MSFT"]}
    assert theme_repo.load() == {"TECH": ["MSFT", "GOOG"]}
    core.set_ticker_list(["MSFT", "GOOG"])  # re-tracking restores the grouping
    assert core.themes == {"TECH": ["MSFT", "GOOG"]}


def test_explicit_remove_still_persists(tmp_path):
    tickers_repo, theme_repo = _seed(
        tmp_path, ["MSFT", "GOOG"], {"TECH": ["MSFT", "GOOG"]}
    )
    core = _core(tickers_repo, theme_repo)
    core.remove_item_from_ticker_list("GOOG")
    assert theme_repo.load() == {"TECH": ["MSFT"]}


def test_save_keeps_previous_version_as_backup(tmp_path):
    _, theme_repo = _seed(tmp_path, ["MSFT"], {"TECH": ["MSFT"]})
    first = theme_repo.path.read_bytes()
    theme_repo.clear()
    bak = backup_path(theme_repo.path)
    assert bak.read_bytes() == first
    assert json.loads(bak.read_text(encoding="utf-8"))["themes"] == {"TECH": ["MSFT"]}


def test_backup_not_clobbered_by_identical_or_empty_saves(tmp_path):
    target = tmp_path / "f.txt"
    write_atomic(target, "v1")
    write_atomic(target, "v2")
    write_atomic(target, "v2")  # unchanged content: keep the v1 backup
    assert backup_path(target).read_text(encoding="utf-8") == "v1"


def test_atomic_write_leaves_no_temp_files_on_failure(tmp_path, monkeypatch):
    target = tmp_path / "f.txt"
    write_atomic(target, "good")

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(repository.os, "replace", boom)
    try:
        write_atomic(target, "bad")
    except OSError:
        pass
    assert target.read_text(encoding="utf-8") == "good"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["f.txt", "f.txt.bak"]


def test_data_dir_env_override(tmp_path, monkeypatch):
    # conftest stubs the default_* functions; restore the real ones here.
    monkeypatch.undo()
    monkeypatch.setenv(repository.DATA_DIR_ENV, str(tmp_path / "dev"))
    assert repository.default_csv_path() == tmp_path / "dev" / "my_stock_list.csv"
    assert repository.default_themes_path() == tmp_path / "dev" / "themes.json"
    assert quote_cache.default_cache_path() == tmp_path / "dev" / "cache" / "quotes.json"

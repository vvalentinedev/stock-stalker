import pytest


@pytest.fixture(autouse=True)
def _isolated_user_files(tmp_path, monkeypatch):
    """Point every default storage path at tmp_path and keep tests offline.

    Core falls back to TickerRepository()/ThemeRepository()/QuoteCache() when a
    test does not inject one. Those defaults resolve to the real user-data
    dir, and Core prunes and re-saves themes on startup, so an un-isolated
    test silently overwrites the user's real themes.json.
    """
    from stock_stalker import quote_cache, repository
    from stock_stalker.provider import YFinanceProvider

    monkeypatch.setattr(
        repository, "default_csv_path", lambda: tmp_path / "default-stocks.csv"
    )
    monkeypatch.setattr(
        repository, "default_themes_path", lambda: tmp_path / "default-themes.json"
    )
    monkeypatch.setattr(
        quote_cache, "default_cache_path", lambda: tmp_path / "quotes-cache.json"
    )
    monkeypatch.setattr(YFinanceProvider, "timezone", staticmethod(lambda t: None))

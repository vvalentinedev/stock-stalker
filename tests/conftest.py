import pytest


@pytest.fixture(autouse=True)
def _isolated_quote_cache(tmp_path, monkeypatch):
    """Keep tests off the real on-disk quote cache and off the network."""
    from stock_stalker import quote_cache
    from stock_stalker.provider import YFinanceProvider

    monkeypatch.setattr(
        quote_cache, "default_cache_path", lambda: tmp_path / "quotes-cache.json"
    )
    monkeypatch.setattr(YFinanceProvider, "timezone", staticmethod(lambda t: None))

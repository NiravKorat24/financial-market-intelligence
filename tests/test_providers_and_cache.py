"""
Offline tests for the Yahoo provider's error handling and the disk cache
(Phase 6: these were the least-tested parts of the data layer).

The Yahoo provider is tested with a fake stand-in for the yfinance module, so
we can make "Yahoo" fail on purpose and check the retries and messages.
"""

import os
import time
from types import SimpleNamespace

import pandas as pd
import pytest

from data.cache import DiskCache
from data.exceptions import DataProviderError, InvalidTickerError
from data.providers import YFinanceProvider


def ohlcv(days: int = 3) -> pd.DataFrame:
    idx = pd.bdate_range("2026-01-05", periods=days)
    return pd.DataFrame({"Open": 10.0, "High": 11.0, "Low": 9.0, "Close": 10.5,
                         "Adj Close": 10.5, "Volume": 1000}, index=idx)


def provider_with(answers, monkeypatch):
    """
    A YFinanceProvider whose yfinance returns or raises each item of `answers`
    in turn. Also records the backoff waits instead of sleeping.
    """
    provider = YFinanceProvider(max_retries=3, backoff_seconds=1)
    real_exceptions = provider._yf.exceptions
    queue = list(answers)

    def history(**kwargs):
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    provider._yf = SimpleNamespace(Ticker=lambda symbol: SimpleNamespace(history=history),
                                   exceptions=real_exceptions)
    waits = []
    monkeypatch.setattr("data.providers.time.sleep", waits.append)
    return provider, waits


def test_returns_data_on_first_try(monkeypatch):
    provider, waits = provider_with([ohlcv()], monkeypatch)
    assert len(provider.fetch("TCS.NS", "1y", "1d")) == 3
    assert waits == []


def test_retries_network_errors_with_exponential_backoff(monkeypatch):
    provider, waits = provider_with(
        [ConnectionError("timeout"), ConnectionError("timeout"), ohlcv()], monkeypatch)
    assert len(provider.fetch("TCS.NS", "1y", "1d")) == 3
    assert waits == [1, 2]                     # 1s, then 2s: doubling each time


def test_gives_up_after_max_retries(monkeypatch):
    provider, waits = provider_with([ConnectionError("down")] * 3, monkeypatch)
    with pytest.raises(DataProviderError, match="after 3 attempts"):
        provider.fetch("TCS.NS", "1y", "1d")
    assert waits == [1, 2]                     # no wait after the last attempt


def test_404_means_bad_ticker_and_is_not_retried(monkeypatch):
    provider, waits = provider_with([RuntimeError("HTTP Error 404: Not Found")], monkeypatch)
    with pytest.raises(InvalidTickerError, match=".NS"):
        provider.fetch("NOPE.NS", "1y", "1d")
    assert waits == []


def test_empty_answer_means_bad_ticker(monkeypatch):
    provider, _ = provider_with([pd.DataFrame()], monkeypatch)
    with pytest.raises(InvalidTickerError, match="delisted"):
        provider.fetch("OLD.NS", "1y", "1d")


# --------------------------------------------------------------------------- #
# Disk cache
# --------------------------------------------------------------------------- #
def test_cache_round_trip_and_safe_file_names(tmp_path):
    cache = DiskCache(tmp_path)
    cache.set("^NSEI", "1y", "1d", ohlcv())
    assert (tmp_path / "IDX_NSEI__1y__1d.parquet").exists()
    pd.testing.assert_frame_equal(cache.get("^NSEI", "1y", "1d", ttl_seconds=60), ohlcv(),
                                  check_freq=False)


def test_cache_miss_when_file_is_too_old(tmp_path):
    cache = DiskCache(tmp_path)
    cache.set("TCS.NS", "1y", "1d", ohlcv())
    path = tmp_path / "TCS.NS__1y__1d.parquet"
    two_hours_ago = time.time() - 7200
    os.utime(path, (two_hours_ago, two_hours_ago))
    assert cache.get("TCS.NS", "1y", "1d", ttl_seconds=3600) is None


def test_cache_miss_when_saved_before_last_close(tmp_path):
    cache = DiskCache(tmp_path)
    cache.set("TCS.NS", "1y", "1d", ohlcv())
    later = time.time() + 60
    assert cache.get("TCS.NS", "1y", "1d", ttl_seconds=3600, saved_after=later) is None


def test_corrupt_cache_file_is_ignored(tmp_path):
    cache = DiskCache(tmp_path)
    (tmp_path / "TCS.NS__1y__1d.parquet").write_text("not parquet")
    assert cache.get("TCS.NS", "1y", "1d", ttl_seconds=3600) is None


def test_cache_write_failure_is_not_fatal(tmp_path):
    cache = DiskCache(tmp_path)
    cache.set("TCS.NS", "1y", "1d", "not a dataframe")    # logged, not raised
    assert cache.get("TCS.NS", "1y", "1d", ttl_seconds=3600) is None


def test_cache_clear_removes_every_file(tmp_path):
    cache = DiskCache(tmp_path)
    for ticker in ("A.NS", "B.NS"):
        cache.set(ticker, "1y", "1d", ohlcv())
    assert cache.clear() == 2
    assert list(tmp_path.iterdir()) == []

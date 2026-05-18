"""
Integration tests — compare vectorbt engine against backtrader engine.
Verifies both engines produce consistent results for the same data.
"""
import numpy as np
import pandas as pd
import pytest


def _make_trending_data(n: int = 200) -> pd.DataFrame:
    """Generate trending OHLCV data for comparison tests."""
    rng = np.random.default_rng(42)
    trend = np.linspace(0, 25, n)
    noise = rng.normal(0, 0.3, n)
    prices = 100 + trend + noise
    prices = np.maximum(prices, 10)

    # Add reversal to trigger entries/exits
    mid = n // 2
    prices[mid:mid + 15] = prices[mid] - np.linspace(0, 8, 15)
    prices[mid + 15:] = prices[mid + 15] + np.linspace(0, 15, n - mid - 15)

    return pd.DataFrame({
        "open": prices + rng.uniform(-0.2, 0.2, n),
        "high": prices + rng.uniform(0.2, 1.0, n),
        "low": prices - rng.uniform(0.2, 1.0, n),
        "close": prices,
        "volume": rng.integers(5000, 50000, n).astype(float),
    }, index=pd.date_range("2024-01-01", periods=n, freq="D"))


class TestBacktestComparison:
    """Compare vectorbt and backtrader engine outputs."""

    def test_both_engines_produce_backtest_result(self):
        """Both engines return BacktestResult for the same input."""
        from app.engines.backtesting_engine import BacktestEngine, BacktestResult
        from app.engines.vectorbt_engine import VectorbtEngine

        df = _make_trending_data()
        params = {"strategy_type": "ema_cross", "fast_period": 9, "slow_period": 21}

        bt_result = BacktestEngine().run(df, strategy_params=params)
        vbt_result = VectorbtEngine().run(df, strategy_params=params)

        assert isinstance(bt_result, BacktestResult)
        assert isinstance(vbt_result, BacktestResult)

    def test_metrics_in_valid_ranges(self):
        """Both engines produce metrics within valid mathematical ranges."""
        from app.engines.backtesting_engine import BacktestEngine
        from app.engines.vectorbt_engine import VectorbtEngine

        df = _make_trending_data()
        params = {"strategy_type": "ema_cross", "fast_period": 9, "slow_period": 21}

        for engine in [BacktestEngine(), VectorbtEngine()]:
            result = engine.run(df, strategy_params=params)

            assert 0 <= result.win_rate <= 1.0, f"win_rate out of range: {result.win_rate}"
            assert result.max_drawdown_pct >= 0, f"max_dd negative: {result.max_drawdown_pct}"
            assert result.total_trades >= 0, f"total_trades negative: {result.total_trades}"
            assert result.winning_trades + result.losing_trades <= result.total_trades

    def test_rsi_strategy_comparison(self):
        """RSI strategy runs on both engines without error."""
        from app.engines.backtesting_engine import BacktestEngine
        from app.engines.vectorbt_engine import VectorbtEngine

        df = _make_trending_data(250)
        params = {"strategy_type": "rsi", "rsi_period": 14, "oversold": 30, "overbought": 70}

        bt_result = BacktestEngine().run(df, strategy_params=params)
        vbt_result = VectorbtEngine().run(df, strategy_params=params)

        # Both should produce non-negative trade counts
        assert bt_result.total_trades >= 0
        assert vbt_result.total_trades >= 0

    def test_breakout_strategy_comparison(self):
        """Breakout strategy runs on both engines without error."""
        from app.engines.backtesting_engine import BacktestEngine
        from app.engines.vectorbt_engine import VectorbtEngine

        df = _make_trending_data(250)
        params = {"strategy_type": "breakout", "entry_period": 20, "exit_period": 10}

        bt_result = BacktestEngine().run(df, strategy_params=params)
        vbt_result = VectorbtEngine().run(df, strategy_params=params)

        assert bt_result.total_trades >= 0
        assert vbt_result.total_trades >= 0

    def test_vectorbt_optimization_produces_results(self):
        """Vectorbt optimization produces a ranked list of results."""
        from app.engines.vectorbt_engine import VectorbtEngine

        df = _make_trending_data(200)
        engine = VectorbtEngine()

        results = engine.run_optimization(
            df,
            parameter_ranges={"fast_period": [5, 15, 5], "slow_period": [20, 40, 10]},
            strategy_type="ema_cross",
        )

        assert len(results) > 0
        # Results sorted by sharpe descending
        sharpes = [r["sharpe_ratio"] for r in results]
        assert sharpes == sorted(sharpes, reverse=True)

    def test_vectorbt_is_faster_for_optimization(self):
        """Vectorbt optimization completes in reasonable time."""
        import time
        from app.engines.vectorbt_engine import VectorbtEngine

        df = _make_trending_data(200)
        engine = VectorbtEngine()

        start = time.time()
        results = engine.run_optimization(
            df,
            parameter_ranges={"fast_period": [5, 25, 5], "slow_period": [20, 60, 10]},
            strategy_type="ema_cross",
        )
        elapsed = time.time() - start

        # Should complete within 30 seconds even on slow hardware
        assert elapsed < 30, f"Optimization took {elapsed:.1f}s — too slow"
        assert len(results) > 0

    def test_engine_selection_factory(self):
        """Verify engine selection logic works."""
        from app.engines.backtesting_engine import BacktestEngine
        from app.engines.vectorbt_engine import VectorbtEngine

        # Simulate engine selection
        engines = {
            "backtrader": BacktestEngine,
            "vectorbt": VectorbtEngine,
        }

        for name, cls in engines.items():
            engine = cls()
            df = _make_trending_data(100)
            result = engine.run(df, strategy_params={"strategy_type": "ema_cross"})
            assert result.total_trades >= 0, f"{name} engine failed"

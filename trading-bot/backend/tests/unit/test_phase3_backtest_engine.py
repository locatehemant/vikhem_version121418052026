"""
Phase 3 tests — new strategy types in backtesting_engine.py

Covers:
  - MomentumStrategy (ADX + volume breakout)
  - MACDStrategy (MACD crossover with histogram)
  - OptionsSellingStrategy (ATR-based IV simulation)
  - Strategy registry includes all new types
  - BacktestEngine.run() with all new strategy types
  - Param alias translation
"""
from __future__ import annotations

import math
import numpy as np
import pandas as pd
import pytest


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_ohlcv(n: int = 300) -> pd.DataFrame:
    """Synthetic OHLCV with oscillating price — triggers crossover signals."""
    rng = np.random.default_rng(42)
    dates = pd.date_range("2020-01-01", periods=n, freq="D")
    t = np.arange(n)
    close = 110.0 + 20.0 * np.sin(2 * np.pi * t / 60) + rng.normal(0, 0.5, n)
    close = np.clip(close, 80.0, 160.0)
    df = pd.DataFrame(
        {
            "open": close * 0.998 + rng.normal(0, 0.1, n),
            "high": close * 1.005 + rng.uniform(0.1, 0.5, n),
            "low": close * 0.993 - rng.uniform(0.1, 0.5, n),
            "close": close,
            "volume": (10_000 + rng.integers(-2000, 2000, n)).astype(float),
        },
        index=dates,
    )
    return df


def _make_momentum_data(n: int = 300) -> pd.DataFrame:
    """Data with strong directional moves and high volume spikes."""
    rng = np.random.default_rng(99)
    dates = pd.date_range("2020-01-01", periods=n, freq="D")
    prices = [100.0]
    volumes = []
    for i in range(1, n):
        cycle = i % 100
        if cycle < 50:
            # Strong uptrend
            prices.append(prices[-1] * (1 + rng.uniform(0.002, 0.015)))
            volumes.append(rng.integers(15000, 30000))
        else:
            # Consolidation
            prices.append(prices[-1] * (1 + rng.uniform(-0.005, 0.005)))
            volumes.append(rng.integers(3000, 8000))
    volumes.insert(0, 10000)
    close = np.array(prices)
    df = pd.DataFrame(
        {
            "open": close * 0.999,
            "high": close * 1.006,
            "low": close * 0.994,
            "close": close,
            "volume": np.array(volumes, dtype=float),
        },
        index=dates,
    )
    return df


def _make_macd_data(n: int = 300) -> pd.DataFrame:
    """Oscillating data to trigger MACD crossovers."""
    dates = pd.date_range("2020-01-01", periods=n, freq="D")
    t = np.arange(n)
    # Dual-frequency oscillation to create clear MACD crossings
    close = 100.0 + 15.0 * np.sin(2 * np.pi * t / 40) + 5.0 * np.sin(2 * np.pi * t / 120)
    close = np.maximum(close, 60.0)
    df = pd.DataFrame(
        {
            "open": close * 0.999,
            "high": close * 1.004,
            "low": close * 0.996,
            "close": close,
            "volume": np.full(n, 8000, dtype=float),
        },
        index=dates,
    )
    return df


def _make_volatile_data(n: int = 300) -> pd.DataFrame:
    """Data with alternating high and low volatility regimes for options selling."""
    rng = np.random.default_rng(77)
    dates = pd.date_range("2020-01-01", periods=n, freq="D")
    prices = [100.0]
    for i in range(1, n):
        cycle = i % 80
        if cycle < 30:
            # High volatility
            change = rng.uniform(-0.025, 0.025)
        elif cycle < 40:
            # Volatility declining (entry zone)
            change = rng.uniform(-0.012, 0.012)
        else:
            # Low volatility
            change = rng.uniform(-0.005, 0.005)
        prices.append(prices[-1] * (1 + change))
    close = np.array(prices)
    df = pd.DataFrame(
        {
            "open": close * 0.998,
            "high": close * (1 + rng.uniform(0.002, 0.015, n)),
            "low": close * (1 - rng.uniform(0.002, 0.015, n)),
            "close": close,
            "volume": np.full(n, 10000, dtype=float),
        },
        index=dates,
    )
    return df


# ── Registry Tests ────────────────────────────────────────────────────────────

class TestStrategyRegistryPhase3:
    """New strategy types are registered correctly."""

    def test_momentum_in_registry(self):
        from app.engines.backtesting_engine import _STRATEGY_REGISTRY
        assert "momentum" in _STRATEGY_REGISTRY

    def test_macd_in_registry(self):
        from app.engines.backtesting_engine import _STRATEGY_REGISTRY
        assert "macd" in _STRATEGY_REGISTRY

    def test_options_selling_in_registry(self):
        from app.engines.backtesting_engine import _STRATEGY_REGISTRY
        assert "options_selling" in _STRATEGY_REGISTRY

    def test_registry_has_all_nine_entries(self):
        from app.engines.backtesting_engine import _STRATEGY_REGISTRY
        expected = {
            "ema_cross", "ema_crossover", "rsi", "rsi_mean_reversion",
            "breakout", "donchian_breakout", "momentum", "macd", "options_selling",
        }
        assert expected.issubset(set(_STRATEGY_REGISTRY.keys()))

    def test_resolve_momentum(self):
        from app.engines.backtesting_engine import _resolve_strategy, MomentumStrategy
        assert _resolve_strategy("momentum") is MomentumStrategy

    def test_resolve_macd(self):
        from app.engines.backtesting_engine import _resolve_strategy, MACDStrategy
        assert _resolve_strategy("macd") is MACDStrategy

    def test_resolve_options_selling(self):
        from app.engines.backtesting_engine import _resolve_strategy, OptionsSellingStrategy
        assert _resolve_strategy("options_selling") is OptionsSellingStrategy


# ── MomentumStrategy Tests ────────────────────────────────────────────────────

class TestMomentumStrategy:
    """Backtrader MomentumStrategy (ADX + volume breakout)."""

    def test_import(self):
        from app.engines.backtesting_engine import MomentumStrategy
        assert MomentumStrategy is not None

    def test_runs_via_cerebro(self):
        import backtrader as bt
        from app.engines.backtesting_engine import MomentumStrategy

        cerebro = bt.Cerebro()
        df = _make_momentum_data(300)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(MomentumStrategy)
        results = cerebro.run()
        assert results is not None

    def test_runs_via_engine(self):
        from app.engines.backtesting_engine import BacktestEngine, BacktestResult

        df = _make_momentum_data(300)
        result = BacktestEngine().run(df, strategy_params={"strategy_type": "momentum"})
        assert isinstance(result, BacktestResult)
        assert result.total_trades >= 0
        assert 0.0 <= result.win_rate <= 1.0

    def test_custom_params(self):
        from app.engines.backtesting_engine import BacktestEngine

        df = _make_momentum_data(300)
        result = BacktestEngine().run(
            df,
            strategy_params={
                "strategy_type": "momentum",
                "adx_period": 10,
                "adx_threshold": 20.0,
                "lookback_period": 15,
                "volume_factor": 1.2,
                "stop_loss_pct": 0.03,
                "rr_ratio": 2.5,
            },
        )
        assert result is not None
        assert result.max_drawdown_pct >= 0.0

    def test_trade_durations_tracked(self):
        import backtrader as bt
        from app.engines.backtesting_engine import MomentumStrategy

        cerebro = bt.Cerebro()
        df = _make_momentum_data(300)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(MomentumStrategy)
        results = cerebro.run()
        strat = results[0]
        assert hasattr(strat, "_trade_durations")

    def test_metrics_are_numeric(self):
        from app.engines.backtesting_engine import BacktestEngine

        df = _make_momentum_data(300)
        r = BacktestEngine().run(df, strategy_params={"strategy_type": "momentum"})
        assert isinstance(r.sharpe_ratio, float)
        assert isinstance(r.profit_factor, float)
        assert isinstance(r.total_return_pct, float)
        assert isinstance(r.expectancy, float)


# ── MACDStrategy Tests ────────────────────────────────────────────────────────

class TestMACDStrategy:
    """Backtrader MACDStrategy (MACD crossover with signal line + histogram)."""

    def test_import(self):
        from app.engines.backtesting_engine import MACDStrategy
        assert MACDStrategy is not None

    def test_runs_via_cerebro(self):
        import backtrader as bt
        from app.engines.backtesting_engine import MACDStrategy

        cerebro = bt.Cerebro()
        df = _make_macd_data(300)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(MACDStrategy)
        results = cerebro.run()
        assert results is not None

    def test_runs_via_engine(self):
        from app.engines.backtesting_engine import BacktestEngine, BacktestResult

        df = _make_macd_data(300)
        result = BacktestEngine().run(df, strategy_params={"strategy_type": "macd"})
        assert isinstance(result, BacktestResult)
        assert result.total_trades >= 0

    def test_generates_trades(self):
        """MACD with oscillating data should generate at least some trades."""
        from app.engines.backtesting_engine import BacktestEngine

        df = _make_macd_data(300)
        result = BacktestEngine().run(df, strategy_params={"strategy_type": "macd"})
        assert result.total_trades > 0

    def test_custom_params(self):
        from app.engines.backtesting_engine import BacktestEngine

        df = _make_macd_data(300)
        result = BacktestEngine().run(
            df,
            strategy_params={
                "strategy_type": "macd",
                "macd_fast": 8,
                "macd_slow": 21,
                "macd_signal": 7,
                "stop_loss_pct": 0.02,
                "rr_ratio": 3.0,
            },
        )
        assert result is not None

    def test_trade_durations_tracked(self):
        import backtrader as bt
        from app.engines.backtesting_engine import MACDStrategy

        cerebro = bt.Cerebro()
        df = _make_macd_data(300)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(MACDStrategy)
        results = cerebro.run()
        strat = results[0]
        assert hasattr(strat, "_trade_durations")

    def test_win_rate_in_range(self):
        from app.engines.backtesting_engine import BacktestEngine

        df = _make_macd_data(300)
        result = BacktestEngine().run(df, strategy_params={"strategy_type": "macd"})
        assert 0.0 <= result.win_rate <= 1.0


# ── OptionsSellingStrategy Tests ──────────────────────────────────────────────

class TestOptionsSellingStrategy:
    """Backtrader OptionsSellingStrategy (ATR-based IV proxy simulation)."""

    def test_import(self):
        from app.engines.backtesting_engine import OptionsSellingStrategy
        assert OptionsSellingStrategy is not None

    def test_runs_via_cerebro(self):
        import backtrader as bt
        from app.engines.backtesting_engine import OptionsSellingStrategy

        cerebro = bt.Cerebro()
        df = _make_volatile_data(300)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(OptionsSellingStrategy)
        results = cerebro.run()
        assert results is not None

    def test_runs_via_engine(self):
        from app.engines.backtesting_engine import BacktestEngine, BacktestResult

        df = _make_volatile_data(300)
        result = BacktestEngine().run(
            df, strategy_params={"strategy_type": "options_selling"}
        )
        assert isinstance(result, BacktestResult)
        assert result.total_trades >= 0

    def test_custom_params(self):
        from app.engines.backtesting_engine import BacktestEngine

        df = _make_volatile_data(300)
        result = BacktestEngine().run(
            df,
            strategy_params={
                "strategy_type": "options_selling",
                "atr_period": 10,
                "atr_lookback": 40,
                "atr_entry_percentile": 60.0,
                "max_move_pct": 0.04,
                "hold_bars": 7,
                "stop_loss_pct": 0.03,
            },
        )
        assert result is not None

    def test_metrics_non_negative(self):
        from app.engines.backtesting_engine import BacktestEngine

        df = _make_volatile_data(300)
        r = BacktestEngine().run(
            df, strategy_params={"strategy_type": "options_selling"}
        )
        assert r.max_drawdown_pct >= 0.0
        assert r.avg_trade_duration_bars >= 0.0


# ── Param Alias Translation ──────────────────────────────────────────────────

class TestParamAliases:
    """BacktestEngine translates template param names to strategy param names."""

    def test_ema_fast_period_alias(self):
        from app.engines.backtesting_engine import BacktestEngine

        df = _make_ohlcv(300)
        result = BacktestEngine().run(
            df,
            strategy_params={
                "strategy_type": "ema_cross",
                "ema_fast_period": 7,
                "ema_slow_period": 18,
            },
        )
        assert result is not None

    def test_rsi_param_aliases(self):
        from app.engines.backtesting_engine import BacktestEngine

        df = _make_ohlcv(300)
        result = BacktestEngine().run(
            df,
            strategy_params={
                "strategy_type": "rsi",
                "rsi_overbought": 75,
                "rsi_oversold": 25,
            },
        )
        assert result is not None

    def test_donchian_length_alias(self):
        from app.engines.backtesting_engine import BacktestEngine

        df = _make_ohlcv(300)
        result = BacktestEngine().run(
            df,
            strategy_params={
                "strategy_type": "breakout",
                "donchian_length": 25,
            },
        )
        assert result is not None


# ── All 8 Strategy Types Backtestable ─────────────────────────────────────────

class TestAllStrategyTypesBacktestable:
    """Verify every registered strategy type runs without error."""

    @pytest.mark.parametrize(
        "strategy_type",
        ["ema_cross", "rsi", "breakout", "momentum", "macd", "options_selling"],
    )
    def test_all_types_run(self, strategy_type: str):
        from app.engines.backtesting_engine import BacktestEngine, BacktestResult

        df = _make_ohlcv(300)
        result = BacktestEngine().run(
            df, strategy_params={"strategy_type": strategy_type}
        )
        assert isinstance(result, BacktestResult)
        assert result.total_trades >= 0
        assert 0.0 <= result.win_rate <= 1.0
        assert result.max_drawdown_pct >= 0.0

    @pytest.mark.parametrize(
        "strategy_type",
        ["ema_crossover", "rsi_mean_reversion", "donchian_breakout"],
    )
    def test_alias_types_run(self, strategy_type: str):
        from app.engines.backtesting_engine import BacktestEngine, BacktestResult

        df = _make_ohlcv(300)
        result = BacktestEngine().run(
            df, strategy_params={"strategy_type": strategy_type}
        )
        assert isinstance(result, BacktestResult)

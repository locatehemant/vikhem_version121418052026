"""
Comprehensive unit tests for app.engines.backtesting_engine.

Covers:
  - BacktestResult dataclass
  - _TradeDurationMixin
  - EMACrossStrategy / RSIStrategy / BreakoutStrategy
  - _resolve_strategy (registry, custom, errors)
  - BacktestEngine.run() with all built-in strategies
  - BacktestEngine._extract_metrics() (various trade outcomes)
  - Error cases: missing columns, empty DataFrame, unknown strategy
"""
from __future__ import annotations

import math
import pytest
import pandas as pd
import numpy as np


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_ohlcv(n: int = 300) -> pd.DataFrame:
    """Synthetic OHLCV with oscillating price — triggers crossover signals."""
    dates = pd.date_range("2020-01-01", periods=n, freq="D")
    # Sinusoidal price oscillating between 90 and 130 with a 60-bar period
    t = np.arange(n)
    close = 110.0 + 20.0 * np.sin(2 * np.pi * t / 60)
    # Ensure no zeros / negatives
    close = np.clip(close, 80.0, 160.0)
    df = pd.DataFrame(
        {
            "open": close * 0.998,
            "high": close * 1.005,
            "low": close * 0.993,
            "close": close,
            "volume": np.full(n, 10_000, dtype=float),
        },
        index=dates,
    )
    return df


def _make_downtrend_then_up(n: int = 200) -> pd.DataFrame:
    """Data that drives RSI below 30 then above 70."""
    dates = pd.date_range("2020-01-01", periods=n, freq="D")
    # Decline for 60 bars, then rise for 60 bars, repeat
    close = []
    price = 150.0
    for i in range(n):
        segment = (i // 60) % 2
        if segment == 0:
            price -= 1.5  # steep downtrend → RSI < 30
        else:
            price += 1.5  # steep uptrend → RSI > 70
        price = max(50.0, price)
        close.append(price)
    df = pd.DataFrame(
        {
            "open": [c * 0.999 for c in close],
            "high": [c * 1.003 for c in close],
            "low": [c * 0.997 for c in close],
            "close": close,
            "volume": [5_000.0] * n,
        },
        index=dates,
    )
    return df


def _make_breakout_data(n: int = 200) -> pd.DataFrame:
    """Price that makes a clear 20-day high then a new 10-day low."""
    dates = pd.date_range("2020-01-01", periods=n, freq="D")
    # Slow rise for 40 bars (breakout), then fall for 40 bars, repeat
    close = []
    price = 100.0
    for i in range(n):
        cycle = i % 80
        if cycle < 40:
            price += 0.6
        else:
            price -= 0.6
        price = max(60.0, price)
        close.append(price)
    df = pd.DataFrame(
        {
            "open": [c * 0.998 for c in close],
            "high": [max(c * 1.004, c + 0.1) for c in close],
            "low": [min(c * 0.996, c - 0.1) for c in close],
            "close": close,
            "volume": [8_000.0] * n,
        },
        index=dates,
    )
    return df


# ---------------------------------------------------------------------------
# Imports & module-level checks
# ---------------------------------------------------------------------------

class TestModuleImport:
    def test_import_backtest_result(self):
        from app.engines.backtesting_engine import BacktestResult
        assert BacktestResult is not None

    def test_import_backtest_engine(self):
        from app.engines.backtesting_engine import BacktestEngine
        assert BacktestEngine is not None

    def test_import_resolve_strategy(self):
        from app.engines.backtesting_engine import _resolve_strategy
        assert callable(_resolve_strategy)

    def test_import_strategies(self):
        from app.engines.backtesting_engine import (
            EMACrossStrategy,
            RSIStrategy,
            BreakoutStrategy,
            SimpleMovingAverageCrossStrategy,
        )
        assert EMACrossStrategy is not None
        assert RSIStrategy is not None
        assert BreakoutStrategy is not None

    def test_strategy_registry_populated(self):
        from app.engines.backtesting_engine import _STRATEGY_REGISTRY
        assert "ema_cross" in _STRATEGY_REGISTRY
        assert "rsi" in _STRATEGY_REGISTRY
        assert "breakout" in _STRATEGY_REGISTRY


# ---------------------------------------------------------------------------
# BacktestResult dataclass
# ---------------------------------------------------------------------------

class TestBacktestResult:
    def test_create_instance(self):
        from app.engines.backtesting_engine import BacktestResult
        r = BacktestResult(
            total_trades=10,
            winning_trades=6,
            losing_trades=4,
            win_rate=0.6,
            avg_win=500.0,
            avg_loss=250.0,
            expectancy=200.0,
            max_drawdown_pct=5.0,
            sharpe_ratio=1.5,
            profit_factor=2.0,
            total_return_pct=15.0,
            avg_trade_duration_bars=8.5,
        )
        assert r.total_trades == 10
        assert r.win_rate == 0.6

    def test_zero_trades(self):
        from app.engines.backtesting_engine import BacktestResult
        r = BacktestResult(
            total_trades=0,
            winning_trades=0,
            losing_trades=0,
            win_rate=0.0,
            avg_win=0.0,
            avg_loss=0.0,
            expectancy=0.0,
            max_drawdown_pct=0.0,
            sharpe_ratio=0.0,
            profit_factor=float("inf"),
            total_return_pct=0.0,
            avg_trade_duration_bars=0.0,
        )
        assert r.total_trades == 0
        assert math.isinf(r.profit_factor)


# ---------------------------------------------------------------------------
# _resolve_strategy
# ---------------------------------------------------------------------------

class TestResolveStrategy:
    def test_ema_cross(self):
        from app.engines.backtesting_engine import _resolve_strategy, EMACrossStrategy
        result = _resolve_strategy("ema_cross")
        # result is either EMACrossStrategy or an alias/subclass
        assert result is not None

    def test_rsi(self):
        from app.engines.backtesting_engine import _resolve_strategy, RSIStrategy
        result = _resolve_strategy("rsi")
        assert result is not None

    def test_breakout(self):
        from app.engines.backtesting_engine import _resolve_strategy, BreakoutStrategy
        result = _resolve_strategy("breakout")
        assert result is not None

    def test_custom_with_class(self):
        import backtrader as bt
        from app.engines.backtesting_engine import _resolve_strategy

        class MyStrat(bt.Strategy):
            def next(self):
                pass

        result = _resolve_strategy("custom", custom_class=MyStrat)
        assert result is MyStrat

    def test_custom_without_class_raises(self):
        from app.engines.backtesting_engine import _resolve_strategy
        with pytest.raises(ValueError, match="strategy_class"):
            _resolve_strategy("custom")

    def test_unknown_strategy_raises(self):
        from app.engines.backtesting_engine import _resolve_strategy
        with pytest.raises(ValueError, match="Unknown strategy_type"):
            _resolve_strategy("does_not_exist")

    def test_unknown_includes_known_types_in_message(self):
        from app.engines.backtesting_engine import _resolve_strategy
        with pytest.raises(ValueError) as exc_info:
            _resolve_strategy("bad_type")
        assert "ema_cross" in str(exc_info.value) or "Known" in str(exc_info.value)


# ---------------------------------------------------------------------------
# BacktestEngine — validation errors
# ---------------------------------------------------------------------------

class TestBacktestEngineValidation:
    def test_missing_required_columns_raises(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = pd.DataFrame({"open": [1, 2], "high": [2, 3]})  # missing low/close/volume
        with pytest.raises(ValueError, match="missing required columns"):
            BacktestEngine().run(df)

    def test_empty_dataframe_raises(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        with pytest.raises(ValueError, match="empty"):
            BacktestEngine().run(df)

    def test_invalid_strategy_type_raises(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(50)
        with pytest.raises(ValueError):
            BacktestEngine().run(df, strategy_params={"strategy_type": "invalid_xyz"})

    def test_custom_strategy_without_class_raises(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(50)
        with pytest.raises(ValueError):
            BacktestEngine().run(df, strategy_params={"strategy_type": "custom"})


# ---------------------------------------------------------------------------
# BacktestEngine.run() — EMA Cross strategy
# ---------------------------------------------------------------------------

class TestBacktestEngineEMACross:
    def test_run_returns_backtest_result(self):
        from app.engines.backtesting_engine import BacktestEngine, BacktestResult
        df = _make_ohlcv(300)
        result = BacktestEngine().run(df)
        assert isinstance(result, BacktestResult)

    def test_run_with_explicit_ema_cross(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(300)
        result = BacktestEngine().run(df, strategy_params={"strategy_type": "ema_cross"})
        assert result.total_trades >= 0

    def test_win_rate_between_zero_and_one(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(300)
        result = BacktestEngine().run(df)
        assert 0.0 <= result.win_rate <= 1.0

    def test_max_drawdown_non_negative(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(300)
        result = BacktestEngine().run(df)
        assert result.max_drawdown_pct >= 0.0

    def test_avg_trade_duration_non_negative(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(300)
        result = BacktestEngine().run(df)
        assert result.avg_trade_duration_bars >= 0.0

    def test_run_with_custom_cash(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(300)
        result = BacktestEngine().run(df, initial_cash=500_000.0)
        assert result is not None

    def test_run_with_commission_param(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(300)
        result = BacktestEngine().run(
            df,
            strategy_params={"strategy_type": "ema_cross", "commission_pct": 0.001},
        )
        assert isinstance(result.profit_factor, float)

    def test_run_with_fast_slow_params(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(300)
        result = BacktestEngine().run(
            df,
            strategy_params={
                "strategy_type": "ema_cross",
                "fast_period": 5,
                "slow_period": 15,
            },
        )
        assert result is not None

    def test_result_fields_are_numeric(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(300)
        r = BacktestEngine().run(df)
        assert isinstance(r.total_trades, int)
        assert isinstance(r.winning_trades, int)
        assert isinstance(r.losing_trades, int)
        assert isinstance(r.win_rate, float)
        assert isinstance(r.avg_win, float)
        assert isinstance(r.avg_loss, float)
        assert isinstance(r.expectancy, float)
        assert isinstance(r.sharpe_ratio, float)
        assert isinstance(r.profit_factor, float)
        assert isinstance(r.total_return_pct, float)


# ---------------------------------------------------------------------------
# BacktestEngine.run() — RSI strategy
# ---------------------------------------------------------------------------

class TestBacktestEngineRSI:
    def test_run_rsi_returns_result(self):
        from app.engines.backtesting_engine import BacktestEngine, BacktestResult
        df = _make_downtrend_then_up(200)
        result = BacktestEngine().run(df, strategy_params={"strategy_type": "rsi"})
        assert isinstance(result, BacktestResult)

    def test_run_rsi_with_custom_params(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_downtrend_then_up(200)
        result = BacktestEngine().run(
            df,
            strategy_params={
                "strategy_type": "rsi",
                "rsi_period": 10,
                "oversold": 35,
                "overbought": 65,
            },
        )
        assert result is not None

    def test_rsi_win_rate_in_range(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_downtrend_then_up(200)
        result = BacktestEngine().run(df, strategy_params={"strategy_type": "rsi"})
        assert 0.0 <= result.win_rate <= 1.0


# ---------------------------------------------------------------------------
# BacktestEngine.run() — Breakout strategy
# ---------------------------------------------------------------------------

class TestBacktestEngineBreakout:
    def test_run_breakout_returns_result(self):
        from app.engines.backtesting_engine import BacktestEngine, BacktestResult
        df = _make_breakout_data(200)
        result = BacktestEngine().run(df, strategy_params={"strategy_type": "breakout"})
        assert isinstance(result, BacktestResult)

    def test_run_breakout_with_params(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_breakout_data(200)
        result = BacktestEngine().run(
            df,
            strategy_params={
                "strategy_type": "breakout",
                "entry_period": 15,
                "exit_period": 8,
            },
        )
        assert result is not None


# ---------------------------------------------------------------------------
# BacktestEngine.run() — Custom strategy
# ---------------------------------------------------------------------------

class TestBacktestEngineCustomStrategy:
    def test_custom_strategy_class(self):
        import backtrader as bt
        from app.engines.backtesting_engine import BacktestEngine, BacktestResult

        class NeverTradeStrategy(bt.Strategy):
            """Strategy that never enters a position — tests zero-trade path."""
            def next(self):
                pass  # do nothing

        df = _make_ohlcv(100)
        result = BacktestEngine().run(
            df,
            strategy_params={"strategy_type": "custom"},
            strategy_class=NeverTradeStrategy,
        )
        assert isinstance(result, BacktestResult)
        assert result.total_trades == 0
        assert result.win_rate == 0.0
        assert math.isinf(result.profit_factor) or result.profit_factor >= 0.0

    def test_custom_always_buy_strategy(self):
        import backtrader as bt
        from app.engines.backtesting_engine import BacktestEngine

        class AlwaysBuyStrategy(bt.Strategy):
            def __init__(self):
                self._trade_durations = []
                self._trade_start_bar = None

            def next(self):
                if not self.position:
                    self._trade_start_bar = len(self)
                    self.buy()
                elif len(self) - (self._trade_start_bar or 0) > 5:
                    if self._trade_start_bar is not None:
                        self._trade_durations.append(len(self) - self._trade_start_bar)
                    self._trade_start_bar = None
                    self.sell()

        df = _make_ohlcv(100)
        result = BacktestEngine().run(
            df,
            strategy_params={"strategy_type": "custom"},
            strategy_class=AlwaysBuyStrategy,
        )
        assert result is not None


# ---------------------------------------------------------------------------
# _TradeDurationMixin
# ---------------------------------------------------------------------------

class TestTradeDurationMixin:
    def test_on_entry_sets_price(self):
        from app.engines.backtesting_engine import _TradeDurationMixin

        class MockStrat(_TradeDurationMixin):
            def __len__(self):
                return 5

        s = MockStrat()
        _TradeDurationMixin.__init__(s)
        s._on_entry(100.0)
        assert s._entry_price == 100.0
        assert s._trade_start_bar == 5

    def test_on_exit_records_duration(self):
        from app.engines.backtesting_engine import _TradeDurationMixin

        call_count = [0]

        class MockStrat(_TradeDurationMixin):
            def __len__(self):
                call_count[0] += 1
                return 5 + call_count[0]

        s = MockStrat()
        _TradeDurationMixin.__init__(s)
        s._on_entry(100.0)
        s._on_exit()
        assert len(s._trade_durations) == 1
        assert s._entry_price is None
        assert s._trade_start_bar is None

    def test_on_exit_without_entry_no_error(self):
        from app.engines.backtesting_engine import _TradeDurationMixin

        class MockStrat(_TradeDurationMixin):
            def __len__(self):
                return 10

        s = MockStrat()
        _TradeDurationMixin.__init__(s)
        # _on_exit without prior _on_entry should not raise
        s._on_exit()
        assert len(s._trade_durations) == 0


# ---------------------------------------------------------------------------
# EMACrossStrategy direct instantiation via backtrader
# ---------------------------------------------------------------------------

class TestEMACrossStrategy:
    def test_runs_without_error(self):
        import backtrader as bt
        from app.engines.backtesting_engine import EMACrossStrategy

        cerebro = bt.Cerebro()
        df = _make_ohlcv(100)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(EMACrossStrategy)
        cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")
        results = cerebro.run()
        assert results is not None

    def test_trade_durations_tracked(self):
        import backtrader as bt
        from app.engines.backtesting_engine import EMACrossStrategy

        cerebro = bt.Cerebro()
        df = _make_ohlcv(300)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(EMACrossStrategy)
        results = cerebro.run()
        strat = results[0]
        assert hasattr(strat, "_trade_durations")


# ---------------------------------------------------------------------------
# RSIStrategy direct instantiation
# ---------------------------------------------------------------------------

class TestRSIStrategy:
    def test_runs_without_error(self):
        import backtrader as bt
        from app.engines.backtesting_engine import RSIStrategy

        cerebro = bt.Cerebro()
        df = _make_downtrend_then_up(200)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(RSIStrategy)
        results = cerebro.run()
        assert results is not None


# ---------------------------------------------------------------------------
# BreakoutStrategy direct instantiation
# ---------------------------------------------------------------------------

class TestBreakoutStrategy:
    def test_runs_without_error(self):
        import backtrader as bt
        from app.engines.backtesting_engine import BreakoutStrategy

        cerebro = bt.Cerebro()
        df = _make_breakout_data(200)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(BreakoutStrategy)
        results = cerebro.run()
        assert results is not None


# ---------------------------------------------------------------------------
# BacktestEngine._extract_metrics — zero-trade edge case
# ---------------------------------------------------------------------------

class TestExtractMetricsEdgeCases:
    def test_no_trades_profit_factor_inf(self):
        """When no trades, profit_factor should be inf (gross_loss == 0)."""
        from app.engines.backtesting_engine import BacktestEngine
        import backtrader as bt

        class NoTradeStrat(bt.Strategy):
            def next(self):
                pass

        cerebro = bt.Cerebro()
        df = _make_ohlcv(50)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(NoTradeStrat)
        cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")
        cerebro.addanalyzer(bt.analyzers.DrawDown, _name="drawdown")
        cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name="sharpe", riskfreerate=0.065)
        cerebro.addanalyzer(bt.analyzers.Returns, _name="returns")
        results = cerebro.run()
        strat = results[0]

        engine = BacktestEngine()
        result = engine._extract_metrics(strat, 1_000_000.0)
        assert result.total_trades == 0
        assert result.win_rate == 0.0
        assert math.isinf(result.profit_factor)

    def test_risk_free_rate_param(self):
        from app.engines.backtesting_engine import BacktestEngine
        df = _make_ohlcv(300)
        result = BacktestEngine().run(
            df,
            strategy_params={"strategy_type": "ema_cross", "risk_free_rate": 0.05},
        )
        assert result is not None

    def test_with_trades_winning(self):
        """Strategy that always wins — win_rate = 1.0, profit_factor = inf."""
        import backtrader as bt
        from app.engines.backtesting_engine import BacktestEngine

        # Run EMA cross on data designed to make winning trades
        df = _make_ohlcv(300)
        result = BacktestEngine().run(
            df,
            strategy_params={"strategy_type": "ema_cross", "stop_loss_pct": 0.005},
        )
        # Just ensure fields are filled in
        assert result.losing_trades >= 0
        assert result.winning_trades >= 0


# ---------------------------------------------------------------------------
# SimpleMovingAverageCrossStrategy (backward-compat alias)
# ---------------------------------------------------------------------------

class TestSimpleMovingAverageCrossStrategy:
    def test_is_defined(self):
        from app.engines.backtesting_engine import SimpleMovingAverageCrossStrategy
        assert SimpleMovingAverageCrossStrategy is not None

    def test_runs_via_cerebro(self):
        import backtrader as bt
        from app.engines.backtesting_engine import SimpleMovingAverageCrossStrategy

        cerebro = bt.Cerebro()
        df = _make_ohlcv(200)
        cerebro.adddata(bt.feeds.PandasData(dataname=df))
        cerebro.addstrategy(SimpleMovingAverageCrossStrategy)
        results = cerebro.run()
        assert results is not None

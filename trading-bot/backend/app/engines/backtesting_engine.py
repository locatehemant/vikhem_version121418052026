"""
Backtesting engine wrapper around backtrader.

Runs historical OHLCV replay for a strategy config and returns performance metrics:
  win_rate, expectancy, max_drawdown, sharpe_ratio, profit_factor,
  avg_trade_duration, total_trades, total_return_pct

Strategy selection is driven by the `strategy_type` key in `strategy_params`:
  - "ema_cross"  : EMA crossover (default, configurable fast/slow periods)
  - "rsi"        : RSI mean-reversion (overbought/oversold)
  - "breakout"   : Donchian channel breakout
  - "momentum"   : ADX + volume-based momentum breakout
  - "macd"       : MACD crossover with signal line + histogram
  - "options_selling" : Short straddle/strangle simulation with defined risk
  - "custom"     : Caller injects a bt.Strategy subclass via strategy_class kwarg
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Type

import backtrader as bt
import pandas as pd


@dataclass
class BacktestResult:
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    avg_win: float
    avg_loss: float
    expectancy: float        # avg profit per trade
    max_drawdown_pct: float
    sharpe_ratio: float
    profit_factor: float
    total_return_pct: float
    avg_trade_duration_bars: float
    equity_curve: list = field(default_factory=list)
    trade_log: list = field(default_factory=list)


# ── Base strategy mixin ───────────────────────────────────────────────────────

class _TradeDurationMixin:
    """Mixin that tracks trade durations for all strategy types."""

    def __init__(self) -> None:
        self._entry_price: float | None = None
        self._trade_start_bar: int | None = None
        self._trade_durations: list[int] = []

    def _on_entry(self, price: float) -> None:
        self._entry_price = price
        self._trade_start_bar = len(self)  # type: ignore[arg-type]

    def _on_exit(self) -> None:
        if self._trade_start_bar is not None:
            self._trade_durations.append(len(self) - self._trade_start_bar)  # type: ignore
        self._entry_price = None
        self._trade_start_bar = None


# ── Built-in strategy: EMA Cross ─────────────────────────────────────────────

class EMACrossStrategy(_TradeDurationMixin, bt.Strategy):
    """
    EMA crossover strategy with configurable periods, stop-loss, and R:R.
    Entry: fast EMA crosses above slow EMA (bullish cross).
    Exit:  fast EMA crosses below slow EMA OR SL hit OR target hit.
    """
    params = (
        ("fast_period", 9),
        ("slow_period", 21),
        ("stop_loss_pct", 0.01),
        ("rr_ratio", 2.0),
    )

    def __init__(self) -> None:
        _TradeDurationMixin.__init__(self)
        self.ema_fast = bt.ind.EMA(period=self.params.fast_period)
        self.ema_slow = bt.ind.EMA(period=self.params.slow_period)
        self.crossover = bt.ind.CrossOver(self.ema_fast, self.ema_slow)

    def next(self) -> None:
        if not self.position:
            if self.crossover > 0:
                price = self.data.close[0]
                self._on_entry(price)
                self.buy()
        else:
            price = self.data.close[0]
            if self._entry_price:
                sl = self._entry_price * (1 - self.params.stop_loss_pct)
                target = self._entry_price + self.params.rr_ratio * (self._entry_price - sl)
                if price <= sl or price >= target or self.crossover < 0:
                    self._on_exit()
                    self.sell()


# ── Built-in strategy: RSI Mean Reversion ────────────────────────────────────

class RSIStrategy(_TradeDurationMixin, bt.Strategy):
    """
    RSI mean-reversion: buy oversold, sell overbought.
    Entry: RSI crosses below oversold threshold.
    Exit:  RSI crosses above overbought threshold OR SL hit.
    """
    params = (
        ("rsi_period", 14),
        ("oversold", 30),
        ("overbought", 70),
        ("stop_loss_pct", 0.015),
    )

    def __init__(self) -> None:
        _TradeDurationMixin.__init__(self)
        self.rsi = bt.ind.RSI(period=self.params.rsi_period)

    def next(self) -> None:
        if not self.position:
            if self.rsi[0] < self.params.oversold:
                price = self.data.close[0]
                self._on_entry(price)
                self.buy()
        else:
            price = self.data.close[0]
            if self._entry_price:
                sl = self._entry_price * (1 - self.params.stop_loss_pct)
                if price <= sl or self.rsi[0] > self.params.overbought:
                    self._on_exit()
                    self.sell()


# ── Built-in strategy: Donchian Breakout ─────────────────────────────────────

class BreakoutStrategy(_TradeDurationMixin, bt.Strategy):
    """
    Donchian channel breakout: buy when price breaks above N-day high.
    Exit: price breaks below M-day low OR SL hit.
    """
    params = (
        ("entry_period", 20),
        ("exit_period", 10),
        ("stop_loss_pct", 0.02),
    )

    def __init__(self) -> None:
        _TradeDurationMixin.__init__(self)
        self.highest = bt.ind.Highest(self.data.high, period=self.params.entry_period)
        self.lowest = bt.ind.Lowest(self.data.low, period=self.params.exit_period)

    def next(self) -> None:
        if not self.position:
            if self.data.close[0] >= self.highest[-1]:
                price = self.data.close[0]
                self._on_entry(price)
                self.buy()
        else:
            price = self.data.close[0]
            if self._entry_price:
                sl = self._entry_price * (1 - self.params.stop_loss_pct)
                if price <= sl or price <= self.lowest[0]:
                    self._on_exit()
                    self.sell()


# ── Built-in strategy: Momentum (ADX + Volume) ──────────────────────────────

class MomentumStrategy(_TradeDurationMixin, bt.Strategy):
    """
    ADX + volume-based momentum breakout strategy.
    Entry: ADX > threshold (strong trend) AND close breaks above N-period high
           with volume above average.
    Exit:  ADX drops below threshold OR SL hit OR target hit.
    """
    params = (
        ("adx_period", 14),
        ("adx_threshold", 25.0),
        ("lookback_period", 20),
        ("volume_factor", 1.5),
        ("stop_loss_pct", 0.02),
        ("rr_ratio", 2.0),
    )

    def __init__(self) -> None:
        _TradeDurationMixin.__init__(self)
        self.adx = bt.ind.ADX(period=self.params.adx_period)
        self.highest = bt.ind.Highest(self.data.high, period=self.params.lookback_period)
        self.vol_avg = bt.ind.SMA(self.data.volume, period=self.params.lookback_period)

    def next(self) -> None:
        if not self.position:
            if (
                self.adx[0] > self.params.adx_threshold
                and self.data.close[0] >= self.highest[-1]
                and self.data.volume[0] > self.vol_avg[0] * self.params.volume_factor
            ):
                self._on_entry(self.data.close[0])
                self.buy()
        else:
            price = self.data.close[0]
            if self._entry_price:
                sl = self._entry_price * (1 - self.params.stop_loss_pct)
                target = self._entry_price + self.params.rr_ratio * (self._entry_price - sl)
                if price <= sl or price >= target or self.adx[0] < self.params.adx_threshold:
                    self._on_exit()
                    self.sell()


# ── Built-in strategy: MACD Crossover ────────────────────────────────────────

class MACDStrategy(_TradeDurationMixin, bt.Strategy):
    """
    MACD crossover strategy with signal line and histogram confirmation.
    Entry: MACD line crosses above signal line AND histogram is positive.
    Exit:  MACD line crosses below signal line OR SL hit OR target hit.
    """
    params = (
        ("macd_fast", 12),
        ("macd_slow", 26),
        ("macd_signal", 9),
        ("stop_loss_pct", 0.015),
        ("rr_ratio", 2.0),
    )

    def __init__(self) -> None:
        _TradeDurationMixin.__init__(self)
        self.macd = bt.ind.MACD(
            period_me1=self.params.macd_fast,
            period_me2=self.params.macd_slow,
            period_signal=self.params.macd_signal,
        )
        self.mcross = bt.ind.CrossOver(self.macd.macd, self.macd.signal)

    def next(self) -> None:
        if not self.position:
            # Entry: MACD crosses above signal with positive histogram
            if self.mcross > 0 and (self.macd.macd[0] - self.macd.signal[0]) > 0:
                self._on_entry(self.data.close[0])
                self.buy()
        else:
            price = self.data.close[0]
            if self._entry_price:
                sl = self._entry_price * (1 - self.params.stop_loss_pct)
                target = self._entry_price + self.params.rr_ratio * (self._entry_price - sl)
                if price <= sl or price >= target or self.mcross < 0:
                    self._on_exit()
                    self.sell()


# ── Built-in strategy: Options Selling Simulation ────────────────────────────

class OptionsSellingStrategy(_TradeDurationMixin, bt.Strategy):
    """
    Simulates short straddle/strangle with defined risk using the underlying.
    Uses ATR to estimate premium decay; enters when volatility is high (ATR
    contracting from peak), exits when underlying moves beyond risk threshold.
    Entry: ATR percentile above entry threshold (high IV environment) AND
           current ATR is declining (IV crush expected).
    Exit:  Underlying moves beyond max_move_pct from entry OR time-based
           (hold_bars elapsed) OR SL hit.
    """
    params = (
        ("atr_period", 14),
        ("atr_lookback", 50),
        ("atr_entry_percentile", 70.0),
        ("max_move_pct", 0.03),
        ("hold_bars", 5),
        ("stop_loss_pct", 0.025),
    )

    def __init__(self) -> None:
        _TradeDurationMixin.__init__(self)
        self.atr = bt.ind.ATR(period=self.params.atr_period)
        self._bars_held = 0

    def next(self) -> None:
        if not self.position:
            # Compute ATR percentile over lookback window
            if len(self.data) < self.params.atr_lookback:
                return
            atr_vals = [self.atr[-i] for i in range(min(self.params.atr_lookback, len(self.atr)))]
            if not atr_vals:
                return
            current_atr = self.atr[0]
            pct_rank = sum(1 for v in atr_vals if v <= current_atr) / len(atr_vals) * 100

            # Enter when ATR is high (premium-rich) and declining (IV crush expected)
            if pct_rank >= self.params.atr_entry_percentile and self.atr[0] < self.atr[-1]:
                self._on_entry(self.data.close[0])
                self.buy()
                self._bars_held = 0
        else:
            self._bars_held += 1
            price = self.data.close[0]
            if self._entry_price:
                move_pct = abs(price - self._entry_price) / self._entry_price
                sl = self._entry_price * (1 - self.params.stop_loss_pct)
                if (
                    move_pct >= self.params.max_move_pct
                    or self._bars_held >= self.params.hold_bars
                    or price <= sl
                ):
                    self._on_exit()
                    self.sell()


# ── Strategy registry / factory ──────────────────────────────────────────────

_STRATEGY_REGISTRY: dict[str, Type[bt.Strategy]] = {
    "ema_cross": EMACrossStrategy,
    "ema_crossover": EMACrossStrategy,
    "rsi": RSIStrategy,
    "rsi_mean_reversion": RSIStrategy,
    "breakout": BreakoutStrategy,
    "donchian_breakout": BreakoutStrategy,
    "momentum": MomentumStrategy,
    "macd": MACDStrategy,
    "options_selling": OptionsSellingStrategy,
}

# Keep SimpleMovingAverageCrossStrategy as an alias for backward compatibility
SimpleMovingAverageCrossStrategy = EMACrossStrategy


def _resolve_strategy(
    strategy_type: str,
    custom_class: Type[bt.Strategy] | None = None,
) -> Type[bt.Strategy]:
    """
    Return the backtrader Strategy class for the given strategy_type string.
    Raises ValueError for unknown types so callers get a clear error.
    """
    if strategy_type == "custom":
        if custom_class is None:
            raise ValueError(
                "strategy_type='custom' requires passing strategy_class to BacktestEngine.run()"
            )
        return custom_class
    strat_class = _STRATEGY_REGISTRY.get(strategy_type)
    if strat_class is None:
        known = ", ".join(_STRATEGY_REGISTRY.keys())
        raise ValueError(
            f"Unknown strategy_type '{strategy_type}'. Known types: {known}, custom"
        )
    return strat_class


# ── BacktestEngine ────────────────────────────────────────────────────────────

class BacktestEngine:
    """
    Wraps backtrader for OHLCV replay.

    Accepts a pandas DataFrame with columns:
      datetime, open, high, low, close, volume

    strategy_params supports:
      - strategy_type  : "ema_cross" | "rsi" | "breakout" | "custom" (default: "ema_cross")
      - commission_pct : broker commission fraction (default: 0.0005 = 0.05%)
      - risk_free_rate : annual risk-free rate for Sharpe (default: 0.065 = 6.5%)
      - All other keys are forwarded to the chosen strategy as params
    """

    def run(
        self,
        ohlcv_df: pd.DataFrame,
        strategy_params: dict[str, Any] | None = None,
        initial_cash: float = 1_000_000.0,
        strategy_class: Type[bt.Strategy] | None = None,
    ) -> BacktestResult:
        # Validate required columns
        required = {"open", "high", "low", "close", "volume"}
        missing = required - set(ohlcv_df.columns)
        if missing:
            raise ValueError(f"ohlcv_df is missing required columns: {missing}")
        if ohlcv_df.empty:
            raise ValueError("ohlcv_df is empty — cannot run backtest")

        params = dict(strategy_params or {})
        strategy_type = params.pop("strategy_type", "ema_cross")
        commission_pct = float(params.pop("commission_pct", 0.0005))
        risk_free_rate = float(params.pop("risk_free_rate", 0.065))

        # Translate template param names to strategy param names
        _param_aliases = {
            "ema_fast_period": "fast_period",
            "ema_slow_period": "slow_period",
            "rsi_overbought": "overbought",
            "rsi_oversold": "oversold",
            "donchian_length": "entry_period",
        }
        params = {_param_aliases.get(k, k): v for k, v in params.items()}

        strat_cls = _resolve_strategy(strategy_type, strategy_class)

        cerebro = bt.Cerebro()
        cerebro.broker.setcash(initial_cash)
        cerebro.broker.setcommission(commission=commission_pct)

        data = bt.feeds.PandasData(dataname=ohlcv_df)
        cerebro.adddata(data)

        cerebro.addstrategy(strat_cls, **params)

        cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")
        cerebro.addanalyzer(bt.analyzers.DrawDown, _name="drawdown")
        cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name="sharpe",
                            riskfreerate=risk_free_rate)
        cerebro.addanalyzer(bt.analyzers.Returns, _name="returns")

        results = cerebro.run()
        strat = results[0]

        return self._extract_metrics(strat, initial_cash)

    def _extract_metrics(self, strat: bt.Strategy, initial_cash: float) -> BacktestResult:
        ta = strat.analyzers.trades.get_analysis()
        dd = strat.analyzers.drawdown.get_analysis()
        sharpe = strat.analyzers.sharpe.get_analysis()
        returns = strat.analyzers.returns.get_analysis()

        total = ta.get("total", {}).get("closed", 0)
        won = ta.get("won", {}).get("total", 0)
        lost = ta.get("lost", {}).get("total", 0)
        avg_win = ta.get("won", {}).get("pnl", {}).get("average", 0.0) or 0.0
        avg_loss = abs(ta.get("lost", {}).get("pnl", {}).get("average", 0.0) or 0.0)

        win_rate = (won / total) if total > 0 else 0.0
        expectancy = (win_rate * avg_win) - ((1 - win_rate) * avg_loss)

        gross_profit = ta.get("won", {}).get("pnl", {}).get("total", 0.0) or 0.0
        gross_loss = abs(ta.get("lost", {}).get("pnl", {}).get("total", 0.0) or 0.0)
        profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else float("inf")

        max_dd_pct = dd.get("max", {}).get("drawdown", 0.0) or 0.0
        sharpe_val = sharpe.get("sharperatio") or 0.0
        total_return = returns.get("rtot", 0.0) or 0.0

        avg_duration = 0.0
        if hasattr(strat, "_trade_durations") and strat._trade_durations:
            avg_duration = sum(strat._trade_durations) / len(strat._trade_durations)

        return BacktestResult(
            total_trades=total,
            winning_trades=won,
            losing_trades=lost,
            win_rate=round(win_rate, 4),
            avg_win=round(avg_win, 2),
            avg_loss=round(avg_loss, 2),
            expectancy=round(expectancy, 2),
            max_drawdown_pct=round(max_dd_pct, 4),
            sharpe_ratio=round(float(sharpe_val), 4) if sharpe_val else 0.0,
            profit_factor=round(profit_factor, 4),
            total_return_pct=round(float(total_return) * 100, 4),
            avg_trade_duration_bars=round(avg_duration, 1),
        )

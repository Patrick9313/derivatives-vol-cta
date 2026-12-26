"""
GUI-EXACT 回测引擎 — 完全模拟 backtest_gui.py 代码路径
========================================================
核心原则:
  1. 所有参数从 DefaultConfig 继承 + 子类 override
  2. VolatilityStrategy 和 BacktestEngine 的参数完全匹配 GUI _strat() / _eng()
  3. 时间处理完全一致 (BJ timezone)
"""
import sys, os, importlib.util, inspect
from datetime import datetime, timezone, timedelta
import numpy as np

sys.path.insert(0, "src")

BJ = timezone(timedelta(hours=8))

from core.backtest import DataRepository, BacktestEngine, VolatilityStrategy, DefaultConfig


class GuiExactRunner:
    """完全模拟 backtest_gui.py 的回测执行"""

    def __init__(self, cfg):
        self.cfg = cfg

    def build_strat(self):
        """和 GUI _strat() 完全一致"""
        c = self.cfg
        return VolatilityStrategy(
            long_mult=c.LONG_MULT, short_mult=c.SHORT_MULT,
            direction=c.DIRECTION,
            use_rsi=c.USE_RSI, rsi_min=c.RSI_MIN, rsi_max=c.RSI_MAX,
            rsi_window=c.RSI_WINDOW, rsi_use_4h=c.RSI_USE_4H,
            use_short_rsi=c.USE_SHORT_RSI,
            short_rsi_min=c.SHORT_RSI_MIN, short_rsi_max=c.SHORT_RSI_MAX,
            short_adx_threshold=c.SHORT_ADX_THRESHOLD,
            r_min=c.R_MIN, r_max=c.R_MAX,
            use_adx=c.USE_ADX, adx_threshold=c.ADX_THRESHOLD,
            adx_window=c.ADX_WINDOW, adx_min_threshold=c.ADX_MIN_THRESHOLD,
            adx_max=getattr(c, "ADX_MAX", 999.0),
            use_ma=c.USE_MA, ma_short=c.MA_SHORT, ma_long=c.MA_LONG,
            ma_regime=getattr(c, "MA_REGIME", 0),
            ma_filter_only_in_trend=getattr(c, "MA_FILTER_ONLY_IN_TREND", False),
            short_use_trend_filter=c.SHORT_USE_TREND_FILTER,
            short_require_di_bear=c.SHORT_REQUIRE_DI_BEAR,
            short_max_rebound=c.SHORT_MAX_REBOUND,
            short_min_rebound=c.SHORT_MIN_REBOUND,
            short_rebound_window=c.SHORT_REBOUND_WINDOW,
            crash_short_enable=c.CRASH_SHORT_ENABLE,
            crash_short_di_margin=c.CRASH_SHORT_DI_MARGIN,
            crash_min_drawdown=c.CRASH_MIN_DRAWDOWN,
            crash_max_rebound_close=c.CRASH_MAX_REBOUND_CLOSE,
            crash_short_rsi_min=c.CRASH_SHORT_RSI_MIN,
            crash_short_rsi_max=c.CRASH_SHORT_RSI_MAX,
            crash_short_mult=c.CRASH_SHORT_MULT,
            crash_short_r_max=c.CRASH_SHORT_R_MAX,
            crash_short_cooldown_days=c.CRASH_SHORT_COOLDOWN_DAYS,
            strong_short_enable=c.STRONG_SHORT_ENABLE,
            strong_short_mult=c.STRONG_SHORT_MULT,
            strong_short_adx_thresh=c.STRONG_SHORT_ADX_THRESH,
            early_short_enable=c.EARLY_SHORT_ENABLE,
            early_short_adx_min=c.EARLY_SHORT_ADX_MIN,
            early_short_di_margin=c.EARLY_SHORT_DI_MARGIN,
            early_short_min_drawdown=c.EARLY_SHORT_MIN_DRAWDOWN,
            early_short_min_rebound=c.EARLY_SHORT_MIN_REBOUND,
            early_short_max_rebound=c.EARLY_SHORT_MAX_REBOUND,
            early_short_rebound_window=c.EARLY_SHORT_REBOUND_WINDOW,
            early_short_drawdown_window=c.EARLY_SHORT_DRAWDOWN_WINDOW,
            early_short_rsi_min=c.EARLY_SHORT_RSI_MIN,
            early_short_rsi_max=c.EARLY_SHORT_RSI_MAX,
            early_short_mult=c.EARLY_SHORT_MULT,
            early_short_r_max=c.EARLY_SHORT_R_MAX,
            early_short_cooldown_days=c.EARLY_SHORT_COOLDOWN_DAYS,
            extreme_chase_enable=c.EXTREME_CHASE_ENABLE,
            extreme_chase_adx_min=c.EXTREME_CHASE_ADX_MIN,
            extreme_chase_di_margin=c.EXTREME_CHASE_DI_MARGIN,
            extreme_chase_min_drawdown=c.EXTREME_CHASE_MIN_DRAWDOWN,
            extreme_chase_mult=c.EXTREME_CHASE_MULT,
            extreme_chase_max_rebound=c.EXTREME_CHASE_MAX_REBOUND,
            extreme_chase_rebound_win=c.EXTREME_CHASE_REBOUND_WIN,
            extreme_chase_max_bounce=c.EXTREME_CHASE_MAX_BOUNCE,
            extreme_chase_rsi_min=c.EXTREME_CHASE_RSI_MIN,
            extreme_chase_rsi_max=c.EXTREME_CHASE_RSI_MAX,
            extreme_chase_r_max=c.EXTREME_CHASE_R_MAX,
            extreme_chase_sl_mult=c.EXTREME_CHASE_SL_MULT,
            extreme_chase_cooldown_days=c.EXTREME_CHASE_COOLDOWN_DAYS,
            extreme_chase_rt_max_rebound=c.EXTREME_CHASE_RT_MAX_REBOUND,
            use_fr_filter=c.USE_FR_FILTER,
            short_fr_min_thresh=c.SHORT_FR_MIN_THRESH,
            long_fr_max_thresh=getattr(c, "LONG_FR_MAX_THRESH", 0.0),
            breakeven_cooldown_hours=c.BREAKEVEN_COOLDOWN_HOURS,
            ndi_max_for_long=getattr(c, "NDI_MAX_FOR_LONG", 999.0),
            pdi_max_for_short=getattr(c, "PDI_MAX_FOR_SHORT", 999.0),
            ma_slope_max=getattr(c, "MA_SLOPE_MAX", 999.0),
            rsi_extreme_skip_long=getattr(c, "RSI_EXTREME_SKIP_LONG", 999.0),
            rsi_extreme_skip_short=getattr(c, "RSI_EXTREME_SKIP_SHORT", 0.0),
            range_ratio_max=getattr(c, "RANGE_RATIO_MAX", 999.0),
            trend_align_window=getattr(c, "TREND_ALIGN_WINDOW", 336),
            crash_extreme_fear_drop=getattr(c, "CRASH_EXTREME_FEAR_DROP", 999.0),
            breakout_mode=c.BREAKOUT_MODE,
            use_pct_r=getattr(c, "USE_PCT_R", False),
            pct_r_value=getattr(c, "PCT_R_VALUE", 0.02),
            auto_breakout_bear=getattr(c, "AUTO_BREAKOUT_BEAR", False),
            short_breakout_mult=getattr(c, "SHORT_BREAKOUT_MULT", 0.30),
            bear_short_mult=getattr(c, "BEAR_SHORT_MULT", 0.0),
            bear_r_min=getattr(c, "BEAR_R_MIN", 0.0),
            bear_tp_mult=getattr(c, "BEAR_TP_MULT", 0.0),
            bear_adx_threshold=getattr(c, "BEAR_ADX_THRESHOLD", 0.0),
            bear_position_scale=getattr(c, "BEAR_POSITION_SCALE", 1.0),
            use_lsr_filter=c.USE_LSR_FILTER,
            lsr_long_skip_below=getattr(c, "LSR_LONG_SKIP_BELOW", 0.0),
            lsr_short_skip_above=getattr(c, "LSR_SHORT_SKIP_ABOVE", 0.0),
            lsr_delta_hours=getattr(c, "LSR_DELTA_HOURS", 0),
            lsr_delta_long_skip_below=getattr(c, "LSR_DELTA_LONG_SKIP_BELOW", 0.0),
            lsr_delta_short_skip_above=getattr(c, "LSR_DELTA_SHORT_SKIP_ABOVE", 0.0),
        )

    def build_eng(self):
        """和 GUI _eng() 完全一致"""
        c = self.cfg
        return BacktestEngine(
            initial_capital=c.INITIAL_CAPITAL,
            leverage=c.LEVERAGE, position_pct=c.POSITION_PCT,
            sl_amount=c.SL_AMOUNT, sl_mult=c.SL_MULT, tp_mult=c.TP_MULT,
            trail_enable=c.TRAIL_ENABLE, trail_dist_r=c.TRAIL_DIST_R,
            breakeven_enable=c.BREAKEVEN_ENABLE,
            breakeven_trigger_r=c.BREAKEVEN_TRIGGER_R,
            breakeven_offset=c.BREAKEVEN_OFFSET,
            breakeven_cooldown_hours=c.BREAKEVEN_COOLDOWN_HOURS,
            atr_sl_enable=c.ATR_SL_ENABLE, atr_sl_mult=c.ATR_SL_MULT,
            atr_period=c.ATR_PERIOD,
            partial_close_enable=c.PARTIAL_CLOSE_ENABLE,
            partial_close_trigger_r=c.PARTIAL_CLOSE_TRIGGER_R,
            partial_close_pct=c.PARTIAL_CLOSE_PCT,
            dd_dynamic_position_enable=c.DD_DYNAMIC_POSITION_ENABLE,
            dd_dynamic_position_thresh=c.DD_DYNAMIC_POSITION_THRESH,
            dd_dynamic_position_min_scale=c.DD_DYNAMIC_POSITION_MIN_SCALE,
            ma_short=c.MA_SHORT, ma_long=c.MA_LONG,
            consecutive_sl_limit=c.CONSECUTIVE_SL_LIMIT,
            consecutive_sl_cooldown_hours=getattr(c, "CONSECUTIVE_SL_COOLDOWN_HOURS", 0),
            dd_circuit_break_enable=getattr(c, "DD_CIRCUIT_BREAK_ENABLE", False),
            dd_circuit_break_thresh=getattr(c, "DD_CIRCUIT_BREAK_THRESH", 0.25),
            dd_circuit_break_cooldown_hours=getattr(c, "DD_CIRCUIT_BREAK_COOLDOWN_HOURS", 24),
            entry_interval=getattr(c, "ENTRY_INTERVAL", 14400),
            sl_price_cap_pct=getattr(c, "SL_PRICE_CAP_PCT", 1.0),
        )

    def run(self, symbol, start_date, end_date):
        """start_date/end_date 格式: '2023-09-11'"""
        s_ts = int(datetime.strptime(start_date, "%Y-%m-%d").replace(hour=0, minute=0, second=0, tzinfo=BJ).timestamp())
        e_ts = int(datetime.strptime(end_date, "%Y-%m-%d").replace(hour=23, minute=59, second=0, tzinfo=BJ).timestamp())

        DataRepository.reset()
        repo = DataRepository(symbol=symbol)
        repo.load(s_ts, e_ts)

        strat = self.build_strat()
        eng = self.build_eng()
        strat.repo = repo
        m = eng.run(repo, strat, quiet=True)

        return m, eng


def run_dual(cfg, symbol, train_start, train_end, val_start, val_end):
    """跑训练集 + 验证集, 返回两个 metrics dict"""
    runner = GuiExactRunner(cfg)
    m_t, eng_t = runner.run(symbol, train_start, train_end)
    m_v, eng_v = runner.run(symbol, val_start, val_end)
    return m_t, eng_t, m_v, eng_v


def print_results(label, m, eng):
    """打印完整结果"""
    ec = m.get("equity_curve", [])
    fe = ec[-1][1] if ec and isinstance(ec[-1], tuple) else 0
    print(f"  {label}:")
    print(f"    Ret      = {m.get('total_return',0)*100:+.2f}%")
    print(f"    Max DD   = {m.get('max_drawdown',0)*100:.2f}%")
    print(f"    Trades   = {m.get('total_trades',0)}")
    print(f"    Win Rate = {m.get('win_rate',0)*100:.1f}%")
    print(f"    Sharpe   = {m.get('sharpe',0):.3f}")
    print(f"    Final Eq = {fe:.0f}")
    trades = getattr(eng, "trades", [])
    if trades:
        wins = sum(1 for t in trades if t.pnl >= 0)
        losses = sum(1 for t in trades if t.pnl < 0)
        avg_win = np.mean([t.pnl for t in trades if t.pnl >= 0]) if wins > 0 else 0
        avg_loss = np.mean([t.pnl for t in trades if t.pnl < 0]) if losses > 0 else 0
        print(f"    Wins={wins} Losses={losses} AvgWin={avg_win:.0f} AvgLoss={avg_loss:.0f}")
    return m


# ==================== 验证 GER40 DefaultConfig ====================
if __name__ == "__main__":
    # 1) DefaultConfig
    print("=" * 70)
    print("  TEST 1: DefaultConfig (GUI 默认参数) on GER40")
    print("=" * 70)

    dc = DefaultConfig()
    print(f"  LEV={dc.LEVERAGE} PP={dc.POSITION_PCT} R_MIN={dc.R_MIN} R_MAX={dc.R_MAX}")
    print(f"  BREAKOUT={dc.BREAKOUT_MODE} DIR={dc.DIRECTION}")
    print(f"  LM={dc.LONG_MULT} SM={dc.SHORT_MULT}")
    print(f"  SL={dc.SL_MULT} TP={dc.TP_MULT} TRAIL={dc.TRAIL_ENABLE} BE={dc.BREAKEVEN_ENABLE}")
    print(f"  USE_ADX={dc.USE_ADX} USE_RSI={dc.USE_RSI} USE_MA={dc.USE_MA}")
    print(f"  ENTRY={getattr(dc, 'ENTRY_INTERVAL', 14400)}")

    m_t, eng_t, m_v, eng_v = run_dual(
        dc, "GER40_USD",
        "2023-09-11", "2026-01-31",
        "2026-02-01", "2026-09-09"
    )
    print_results("Train", m_t, eng_t)
    print()
    print_results("Val", m_v, eng_v)

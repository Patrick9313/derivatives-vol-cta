"""
XAUUSD 黄金日内短线策略 - 引擎B (美盘假突破反转)
=================================================
基于微观结构统计edge:
  - 美盘突破欧盘区间后反转率 82.7% (均值反转$8.27)

策略逻辑:
  1. 记录欧盘时段(15:00-21:00)的高低点
  2. 美盘时段(21:00-24:00)检测突破
  3. 突破高点 -> 做空(反转), 止损在 euro_high + SL*ATR, 止盈在 entry - TP*ATR
  4. 突破低点 -> 做多(反转), 止损在 euro_low - SL*ATR, 止盈在 entry + TP*ATR

最佳参数 (V4优化):
  bSL=1.5, bTP=0.5, bBRK=0.05
  lev=200, pos=1.0% -> 全期4995%, DD=15.3%, Sharpe=1.91, N=436, WR=91.5%
"""
import math
from datetime import datetime, timedelta
from collections import defaultdict
import numpy as np

from core.backtest import DataRepository, Trade, BJ_TZ


DEFAULT_PARAMS = {
    'b_euro_start': 15,
    'b_euro_end': 21,
    'b_us_start': 21,
    'b_us_end': 24,
    'b_exit_hour': 24,
    'b_min_brk_atr': 0.05,
    'b_sl_atr': 1.5,
    'b_tp_atr': 0.5,
    'use_ma_filter': False,
    'max_position': 1,
    'position_pct': 0.01,
    'leverage': 200,
    'spread_per_side': 0.35,
    'initial_capital': 100000.0,
}


class EngineSim:
    """模拟 BacktestEngine 接口，供 GUI 使用"""

    def __init__(self, trades, equity_curve, initial_capital):
        self.trades = trades
        self.equity_curve = equity_curve
        self.initial_capital = initial_capital


def _get_15m(daily_15m, dk, hour, minute=0):
    slot = hour * 4 + minute // 15
    return daily_15m.get(dk, {}).get(slot)


def _get_15m_range(daily_15m, dk, start_hour, end_hour):
    bars = []
    for h in range(start_hour, end_hour):
        for m in [0, 15, 30, 45]:
            b = _get_15m(daily_15m, dk, h, m)
            if b:
                bars.append(b)
    return bars


def _calc_metrics(trades, equity_curve, initial_capital):
    if not trades:
        return {
            "策略名称": "XAU_ShortTerm_B", "初始资金": initial_capital,
            "最终资金": initial_capital, "总收益率": "0.00%",
            "交易笔数": 0, "盈利笔数": 0, "亏损笔数": 0, "胜率": "0.00%",
            "止损平仓": 0, "止盈平仓": 0, "收盘平仓": 0,
            "毛盈亏": 0.0, "总手续费": 0.0, "  交易盈亏": 0.0, "  资金费率": 0.0,
            "总盈亏": 0.0, "平均盈利": 0.0, "平均亏损": 0.0, "盈亏比": 0.0,
            "最大回撤": "0.00%", "夏普比率": 0.0,
            "final_capital": initial_capital, "sharpe": 0.0,
            "max_drawdown": 0.0, "total_trades": 0, "long_trades": 0,
            "short_trades": 0, "win_rate": 0.0, "total_return": 0.0,
        }

    wins = [t for t in trades if t.is_win]
    losses = [t for t in trades if not t.is_win]
    total_pnl = sum(t.pnl for t in trades)
    total_fee = sum(t.fee for t in trades)
    win_count = len(wins)
    loss_count = len(losses)
    total_trades = len(trades)
    win_rate = win_count / total_trades if total_trades > 0 else 0

    avg_win = sum(t.pnl for t in wins) / win_count if win_count > 0 else 0
    avg_loss = abs(sum(t.pnl for t in losses)) / loss_count if loss_count > 0 else 0
    pl_ratio = avg_win / avg_loss if avg_loss > 0 else float("inf")

    # 最大回撤
    max_dd = 0.0
    if equity_curve:
        pk = equity_curve[0][1]
        for _, v in equity_curve:
            pk = max(pk, v)
            dd = (pk - v) / pk if pk > 0 else 0
            max_dd = max(max_dd, dd)

    # 夏普比率 (日收益率年化 sqrt(252))
    sharpe = 0.0
    if len(equity_curve) >= 2:
        daily_equity = {}
        for ts, eq in equity_curve:
            dt = datetime.fromtimestamp(ts, tz=BJ_TZ).date()
            daily_equity[dt] = eq
        dates = sorted(daily_equity.keys())
        if len(dates) >= 2:
            daily_returns = []
            for i in range(1, len(dates)):
                prev = daily_equity[dates[i - 1]]
                curr = daily_equity[dates[i]]
                if prev > 0:
                    daily_returns.append((curr - prev) / prev)
            if daily_returns:
                avg_r = sum(daily_returns) / len(daily_returns)
                std_r = math.sqrt(
                    sum((r - avg_r) ** 2 for r in daily_returns) / len(daily_returns)
                )
                sharpe = (avg_r / std_r) * math.sqrt(252) if std_r > 0 else 0

    final_capital = equity_curve[-1][1] if equity_curve else initial_capital
    total_return = (final_capital - initial_capital) / initial_capital

    sl_count = sum(1 for t in trades if t.reason == "止损")
    tp_count = sum(1 for t in trades if t.reason == "止盈")
    timeout_count = sum(1 for t in trades if t.reason == "超时")
    n_long = sum(1 for t in trades if t.direction == 1)
    n_short = sum(1 for t in trades if t.direction == -1)

    return {
        "策略名称": "XAU_ShortTerm_B",
        "初始资金": initial_capital,
        "最终资金": round(final_capital, 2),
        "总收益率": f"{total_return * 100:.2f}%",
        "交易笔数": total_trades,
        "盈利笔数": win_count,
        "亏损笔数": loss_count,
        "胜率": f"{win_rate * 100:.2f}%",
        "止损平仓": sl_count,
        "止盈平仓": tp_count,
        "收盘平仓": timeout_count,
        "毛盈亏": round(total_pnl + total_fee, 2),
        "总手续费": round(total_fee, 2),
        "  交易盈亏": round(total_pnl, 2),
        "  资金费率": 0,
        "总盈亏": round(total_pnl, 2),
        "平均盈利": round(avg_win, 2),
        "平均亏损": round(avg_loss, 2),
        "盈亏比": round(pl_ratio, 2),
        "最大回撤": f"{max_dd * 100:.2f}%",
        "夏普比率": round(sharpe, 2),
        "final_capital": final_capital,
        "sharpe": sharpe,
        "max_drawdown": max_dd,
        "total_trades": total_trades,
        "long_trades": n_long,
        "short_trades": n_short,
        "win_rate": win_rate,
        "total_return": total_return,
    }


def run_xau_short_term(start_ts, end_ts, params=None):
    """
    执行黄金短线策略回测
    返回 (metrics_dict, engine_sim, price_curve)
    """
    p = dict(DEFAULT_PARAMS)
    if params:
        p.update(params)

    initial_capital = p['initial_capital']

    # 加载数据
    DataRepository.reset()
    repo = DataRepository('XAU_USD')
    repo.load(start_ts, end_ts)
    bins_15m = repo.bins[15]
    bins_1d = repo.bins[1440]

    # 预计算日线 ATR14
    daily_closes = [b.close for b in bins_1d]
    daily_highs = [b.high for b in bins_1d]
    daily_lows = [b.low for b in bins_1d]

    atr14_by_date = {}
    for i in range(len(bins_1d)):
        dk = datetime.fromtimestamp(bins_1d[i].timestamp, tz=BJ_TZ).strftime('%Y-%m-%d')
        if i >= 14:
            trs = [max(daily_highs[j] - daily_lows[j],
                       abs(daily_highs[j] - daily_closes[j - 1]),
                       abs(daily_lows[j] - daily_closes[j - 1]))
                   for j in range(i - 14, i)]
            atr14_by_date[dk] = float(np.mean(trs))

    # 按 (日期, 15min 槽位) 索引
    daily_15m = defaultdict(dict)
    for b in bins_15m:
        dt = datetime.fromtimestamp(b.timestamp, tz=BJ_TZ)
        dk = dt.strftime('%Y-%m-%d')
        slot = dt.hour * 4 + dt.minute // 15
        daily_15m[dk][slot] = b
    all_dates = sorted(daily_15m.keys())

    capital = initial_capital
    trades = []
    equity_curve = []
    peak = capital
    max_dd = 0.0
    open_positions = []

    b_sl = p['b_sl_atr']
    b_tp = p['b_tp_atr']
    b_brk = p['b_min_brk_atr']
    b_exit_hour = p['b_exit_hour']
    spread = p['spread_per_side']
    pos_pct = p['position_pct']
    leverage = p['leverage']
    max_pos = p['max_position']
    euro_start = p['b_euro_start']
    euro_end = p['b_euro_end']
    us_start = p['b_us_start']
    us_end = p['b_us_end']

    for dk in all_dates:
        d15 = daily_15m.get(dk, {})
        if len(d15) < 40:
            continue
        atr = atr14_by_date.get(dk, 15.0)
        if atr < 1.0:
            continue

        open_positions.clear()

        # 欧盘区间
        euro_high = euro_low = None
        eb = _get_15m_range(daily_15m, dk, euro_start, euro_end)
        if len(eb) >= 8:
            euro_high = max(b.high for b in eb)
            euro_low = min(b.low for b in eb)
        if euro_high is None:
            # 没有欧盘数据, 跳过
            last_bar_day = _get_15m(daily_15m, dk, 23, 45) or \
                           _get_15m(daily_15m, dk, 23, 30) or \
                           _get_15m(daily_15m, dk, 23, 0)
            if last_bar_day:
                equity_curve.append((last_bar_day.timestamp, capital))
            continue

        brk_thresh = b_brk * atr
        b_entered = False
        last_bar = None

        # 逐 15min K线遍历美盘时段
        for h in range(us_start, us_end):
            for m in [0, 15, 30, 45]:
                bar = _get_15m(daily_15m, dk, h, m)
                if not bar:
                    continue
                last_bar = bar

                # 检查已有仓位止损止盈超时
                still_open = []
                for pos in open_positions:
                    hit_sl = False
                    hit_tp = False
                    exit_price = None
                    reason = ""
                    exit_ts = bar.timestamp

                    if pos['direction'] == 1:
                        if bar.low <= pos['sl']:
                            exit_price = pos['sl']
                            hit_sl = True
                            reason = "止损"
                        elif bar.high >= pos['tp']:
                            exit_price = pos['tp']
                            hit_tp = True
                            reason = "止盈"
                    else:
                        if bar.high >= pos['sl']:
                            exit_price = pos['sl']
                            hit_sl = True
                            reason = "止损"
                        elif bar.low <= pos['tp']:
                            exit_price = pos['tp']
                            hit_tp = True
                            reason = "止盈"

                    if not hit_sl and not hit_tp:
                        bar_dt = datetime.fromtimestamp(bar.timestamp, tz=BJ_TZ)
                        # exit_hour=24 时, 23:45 视为超时
                        is_timeout = bar_dt.hour >= b_exit_hour or (
                            b_exit_hour >= 24 and bar_dt.hour == 23 and bar_dt.minute >= 45
                        )
                        if is_timeout:
                            exit_price = bar.close
                            reason = "超时"
                        else:
                            still_open.append(pos)

                    if exit_price is not None:
                        price_diff = (exit_price - pos['entry']) * pos['direction']
                        size = pos['size']
                        pnl = price_diff * size
                        fee = spread * 2 * size
                        net_pnl = pnl - fee
                        capital += net_pnl

                        t = Trade(
                            entry_time=pos['entry_time'],
                            exit_time=exit_ts,
                            entry_price=pos['entry'],
                            exit_price=exit_price,
                            direction=pos['direction'],
                            size=size,
                            pnl=net_pnl,
                            fee=fee,
                            entry_funding=0.0,
                            exit_funding=0.0,
                            funding_pnl=0.0,
                            reason=reason,
                        )
                        trades.append(t)
                        peak = max(peak, capital)
                        dd = (peak - capital) / peak if peak > 0 else 0
                        max_dd = max(max_dd, dd)

                open_positions.clear()
                open_positions.extend(still_open)

                # 引擎B: 突破即入场
                if euro_high and not b_entered and len(open_positions) < max_pos:
                    b_up = bar.high > euro_high + brk_thresh
                    b_dn = bar.low < euro_low - brk_thresh
                    if b_up and not b_dn:
                        ep = bar.close
                        sl = euro_high + b_sl * atr
                        tp = ep - b_tp * atr
                        pos_val = capital * pos_pct * leverage
                        sz = pos_val / ep
                        open_positions.append({
                            'entry': ep, 'direction': -1,
                            'sl': sl, 'tp': tp,
                            'size': sz, 'entry_time': bar.timestamp,
                        })
                        b_entered = True
                    elif b_dn and not b_up:
                        ep = bar.close
                        sl = euro_low - b_sl * atr
                        tp = ep + b_tp * atr
                        pos_val = capital * pos_pct * leverage
                        sz = pos_val / ep
                        open_positions.append({
                            'entry': ep, 'direction': 1,
                            'sl': sl, 'tp': tp,
                            'size': sz, 'entry_time': bar.timestamp,
                        })
                        b_entered = True

        # 日终: 未平仓仓位用当日最后一根K线收盘价平仓
        if open_positions and last_bar:
            for pos in open_positions:
                exit_price = last_bar.close
                price_diff = (exit_price - pos['entry']) * pos['direction']
                size = pos['size']
                pnl = price_diff * size
                fee = spread * 2 * size
                net_pnl = pnl - fee
                capital += net_pnl
                t = Trade(
                    entry_time=pos['entry_time'],
                    exit_time=last_bar.timestamp,
                    entry_price=pos['entry'],
                    exit_price=exit_price,
                    direction=pos['direction'],
                    size=size,
                    pnl=net_pnl,
                    fee=fee,
                    entry_funding=0.0,
                    exit_funding=0.0,
                    funding_pnl=0.0,
                    reason="收盘",
                )
                trades.append(t)
                peak = max(peak, capital)
                dd = (peak - capital) / peak if peak > 0 else 0
                max_dd = max(max_dd, dd)
            open_positions.clear()

        # 记录每日权益
        if last_bar:
            equity_curve.append((last_bar.timestamp, capital))

    metrics = _calc_metrics(trades, equity_curve, initial_capital)

    # 价格曲线 (日线收盘价)
    price_curve = [(b.timestamp, b.close) for b in bins_1d
                   if start_ts <= b.timestamp <= end_ts + 86400]

    engine_sim = EngineSim(trades, equity_curve, initial_capital)
    return metrics, engine_sim, price_curve

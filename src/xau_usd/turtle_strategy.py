"""
XAUUSD 黄金 CTA 趋势跟随策略 (实盘参考版)
==========================================
设计原则:
  - 机构CTA经典框架 (Donchian通道突破)
  - 不加仓 (Unit金字塔加仓只在回测里造奇迹，实盘不现实)
  - 固定本金开仓 (盈利不滚入开仓，避免"复利幻觉")
  - 低倍数杠杆 (30~100x) + 紧止损 (1.5~2.5ATR)

优选参数 (现实标准: 训练Ret≥100% DD≤30% 验证>0% DD≤30%):
  入20日突破 / 持120天 / SL=1.5ATR / 杠杆30~100x / 总仓位2x本金
  训练 2016-23: Ret=+106% DD=12.2% N=28 WR=25%
  验证 2024-26: Ret=+110% DD=10.9% N=16 WR=25%
  本质: 25%的超级大赢 (赚$22k~$39k/笔) 覆盖 75%的小止损 ($-2k~$-4k/笔)
"""
import math
from datetime import datetime, timezone, timedelta
from collections import defaultdict
import numpy as np

from core.backtest import DataRepository, Trade, BJ_TZ

# 默认参数: 实盘参考保守版 (固定本金 + 不加仓)
DEFAULT_PARAMS = {
    'dc_entry_n': 20,      # 20日高点突破
    'hold_days': 120,      # 持有120天
    'sl_atr': 1.5,         # 1.5ATR止损
    'tp_atr': 0.0,         # 0 = 持有到期不止盈
    'max_unit': 1,         # 不加仓 (实盘参考)
    'use_ma_filter': True, # MA50>MA200 只做多
    'leverage': 50,        # 50倍 (推荐30~100)
    'total_pos_mult': 2.0, # 总仓位 = 本金的2倍 (不管杠杆多少，这个才是风险)
    'fixed_capital': True, # True=固定本金开仓(推荐); False=盈利再投入
    'spread_per_side': 0.35,
    'initial_capital': 100000.0,
}


class EngineSim:
    def __init__(self, trades, equity_curve, initial_capital):
        self.trades = trades
        self.equity_curve = equity_curve
        self.initial_capital = initial_capital


def _ts2dt(t):
    return datetime.fromtimestamp(t).replace(tzinfo=BJ_TZ)


def _calc_metrics(trades, equity_curve, initial_capital):
    if not trades:
        empty = {
            "策略名称": "XAU_CTA_Trend", "初始资金": initial_capital,
            "最终资金": initial_capital, "总收益率": "0.00%", "交易笔数": 0,
            "盈利笔数": 0, "亏损笔数": 0, "胜率": "0.00%",
            "止损平仓": 0, "止盈平仓": 0, "收盘平仓": 0,
            "毛盈亏": 0.0, "总手续费": 0.0, "  交易盈亏": 0.0, "  资金费率": 0.0,
            "总盈亏": 0.0, "平均盈利": 0.0, "平均亏损": 0.0, "盈亏比": 0.0,
            "最大回撤": "0.00%", "夏普比率": 0.0,
            "final_capital": initial_capital, "sharpe": 0.0,
            "max_drawdown": 0.0, "total_trades": 0, "long_trades": 0,
            "short_trades": 0, "win_rate": 0.0, "total_return": 0.0,
        }
        return empty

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

    max_dd = 0.0
    if equity_curve:
        pk = equity_curve[0][1]
        for _, v in equity_curve:
            pk = max(pk, v)
            dd = (pk - v) / pk if pk > 0 else 0
            max_dd = max(max_dd, dd)

    sharpe = 0.0
    if len(equity_curve) >= 2:
        daily_eq = {}
        for ts, eq in equity_curve:
            daily_eq[_ts2dt(ts).date()] = eq
        dates = sorted(daily_eq.keys())
        if len(dates) >= 2:
            dr = []
            for i in range(1, len(dates)):
                prev = daily_eq[dates[i-1]]
                curr = daily_eq[dates[i]]
                if prev > 0:
                    dr.append((curr - prev) / prev)
            if dr:
                avg_r = sum(dr) / len(dr)
                std_r = math.sqrt(sum((r - avg_r)**2 for r in dr) / len(dr))
                sharpe = (avg_r / std_r) * math.sqrt(252) if std_r > 0 else 0

    final_capital = equity_curve[-1][1] if equity_curve else initial_capital
    total_return = (final_capital - initial_capital) / initial_capital

    sl_count = sum(1 for t in trades if t.reason == "止损")
    tp_count = sum(1 for t in trades if t.reason == "止盈")
    timeout_count = sum(1 for t in trades if t.reason in ("到期", "收盘"))
    n_long = sum(1 for t in trades if t.direction == 1)
    n_short = sum(1 for t in trades if t.direction == -1)

    return {
        "策略名称": "XAU_CTA_Trend",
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


def run_xau_turtle(start_ts, end_ts, params=None):
    p = dict(DEFAULT_PARAMS)
    if params:
        p.update(params)

    initial_capital = p['initial_capital']
    # 推导每笔下单仓位占比: total_pos_mult / leverage
    # 例: 总仓位 = 2x本金, 杠杆50x → ppu = 2 / 50 = 4%
    ppu = p['total_pos_mult'] / p['leverage']
    lev = p['leverage']
    max_unit = max(1, int(p.get('max_unit', 1)))
    # 加仓步长 (仅当max_unit>1时有效)
    unit_add_step = p.get('unit_add_step', 0.5) if max_unit > 1 else 999.0

    DataRepository.reset()
    repo = DataRepository('XAU_USD')
    repo.load(start_ts, end_ts)
    bins_1d = repo.bins[1440]
    N = len(bins_1d)

    ts_arr = np.array([b.timestamp for b in bins_1d])
    opens = np.array([b.open for b in bins_1d])
    highs = np.array([b.high for b in bins_1d])
    lows = np.array([b.low for b in bins_1d])
    closes = np.array([b.close for b in bins_1d])

    ma50 = np.full(N, np.nan)
    ma200 = np.full(N, np.nan)
    for i in range(N):
        if i >= 50:
            ma50[i] = float(np.mean(closes[i - 50:i]))
        if i >= 200:
            ma200[i] = float(np.mean(closes[i - 200:i]))

    tr_arr = np.zeros(N)
    for i in range(1, N):
        tr_arr[i] = max(highs[i] - lows[i],
                        abs(highs[i] - closes[i - 1]),
                        abs(lows[i] - closes[i - 1]))
    atr_arr = np.full(N, np.nan)
    for i in range(14, N):
        atr_arr[i] = float(np.mean(tr_arr[i - 14:i]))

    start_i = 0
    end_i = N
    for i in range(N):
        if ts_arr[i] >= start_ts:
            start_i = i
            break
    for i in range(start_i, N):
        if ts_arr[i] > end_ts + 86400:
            end_i = i
            break
    start_i = max(start_i, 200)

    capital = initial_capital
    trades = []
    equity_curve = []
    peak = capital

    units = []
    group_stop = 0.0
    group_tp = 0.0 if p['tp_atr'] > 0 else 0.0

    dc_en = p['dc_entry_n']
    hold_days = p['hold_days']
    sl_a = p['sl_atr']
    tp_a = p['tp_atr']
    use_ma = p['use_ma_filter']
    spread = p['spread_per_side']
    fixed_cap = bool(p.get('fixed_capital', True))

    for i in range(max(start_i, dc_en), end_i):
        if np.isnan(atr_arr[i]) or atr_arr[i] < 1:
            continue
        bull = (use_ma and not np.isnan(ma50[i]) and not np.isnan(ma200[i])
                and ma50[i] > ma200[i]) or not use_ma

        # 仓位计算基准 (实盘推荐: 固定初始本金，不滚入)
        cap_base = initial_capital if fixed_cap else capital

        if units:
            # 止盈
            if tp_a > 0 and group_tp > 0 and highs[i] >= group_tp:
                sz = sum(u['size'] for u in units)
                ep = sum(u['entry_p'] * u['size'] for u in units) / sz
                diff = (group_tp - ep)
                fee = spread * 2 * sz
                pnl = diff * sz - fee
                capital += pnl
                entry_ts = min(u['entry_ts'] for u in units)
                t = Trade(
                    entry_time=entry_ts, exit_time=ts_arr[i],
                    entry_price=ep, exit_price=group_tp,
                    direction=1, size=sz,
                    pnl=pnl, fee=fee,
                    entry_funding=0, exit_funding=0, funding_pnl=0,
                    reason="止盈",
                )
                trades.append(t)
                peak = max(peak, capital)
                units = []

            # 止损
            if units and group_stop > 0 and lows[i] <= group_stop:
                sz = sum(u['size'] for u in units)
                ep = sum(u['entry_p'] * u['size'] for u in units) / sz
                diff = (group_stop - ep)
                fee = spread * 2 * sz
                pnl = diff * sz - fee
                capital += pnl
                entry_ts = min(u['entry_ts'] for u in units)
                t = Trade(
                    entry_time=entry_ts, exit_time=ts_arr[i],
                    entry_price=ep, exit_price=group_stop,
                    direction=1, size=sz,
                    pnl=pnl, fee=fee,
                    entry_funding=0, exit_funding=0, funding_pnl=0,
                    reason="止损",
                )
                trades.append(t)
                peak = max(peak, capital)
                units = []

            # 到期
            if units:
                still_open = []
                expired = []
                for u in units:
                    if i >= u['expire_i']:
                        expired.append(u)
                    else:
                        still_open.append(u)
                if expired:
                    sz_exp = sum(u['size'] for u in expired)
                    ep_exp = sum(u['entry_p'] * u['size'] for u in expired) / sz_exp if sz_exp else 0
                    exit_p = closes[i]
                    diff = (exit_p - ep_exp)
                    fee = spread * 2 * sz_exp
                    pnl = diff * sz_exp - fee
                    capital += pnl
                    entry_ts = min(u['entry_ts'] for u in expired)
                    t = Trade(
                        entry_time=entry_ts, exit_time=ts_arr[i],
                        entry_price=ep_exp, exit_price=exit_p,
                        direction=1, size=sz_exp,
                        pnl=pnl, fee=fee,
                        entry_funding=0, exit_funding=0, funding_pnl=0,
                        reason="到期",
                    )
                    trades.append(t)
                    peak = max(peak, capital)
                units = still_open
                if units:
                    last_entry_i = max(u['entry_i'] for u in units)
                    last_entry_p = max(u['entry_p'] for u in units)
                    atr_v = atr_arr[last_entry_i] if not np.isnan(atr_arr[last_entry_i]) else atr_arr[i]
                    group_stop = last_entry_p - sl_a * atr_v
                else:
                    group_stop = 0.0
                    group_tp = 0.0

            # Unit加仓 (max_unit>1才会触发)
            if units and len(units) < max_unit:
                last_entry_i = max(u['entry_i'] for u in units)
                last_entry_p = max(u['entry_p'] for u in units)
                atr_v = atr_arr[last_entry_i] if not np.isnan(atr_arr[last_entry_i]) else atr_arr[i]
                add_level = last_entry_p + unit_add_step * atr_v
                if highs[i] >= add_level:
                    ep = add_level
                    pv = cap_base * ppu * lev
                    sz = pv / ep
                    units.append({
                        'entry_i': i, 'entry_ts': ts_arr[i],
                        'entry_p': ep, 'size': sz,
                        'expire_i': i + hold_days,
                    })
                    group_stop = ep - sl_a * atr_v

        # === 入场 ===
        if not units and bull:
            upper = float(np.max(highs[i - dc_en: i]))
            if highs[i] > upper:
                ep = closes[i]
                atr_v = atr_arr[i]
                pv = cap_base * ppu * lev
                sz = pv / ep
                units = [{
                    'entry_i': i, 'entry_ts': ts_arr[i],
                    'entry_p': ep, 'size': sz,
                    'expire_i': i + hold_days,
                }]
                group_stop = ep - sl_a * atr_v
                group_tp = (ep + tp_a * atr_v) if tp_a > 0 else 0.0

        equity_curve.append((ts_arr[i], capital))

    # 清仓
    if units:
        sz_total = sum(u['size'] for u in units)
        ep_avg = sum(u['entry_p'] * u['size'] for u in units) / sz_total
        exit_p = closes[end_i - 1]
        diff = (exit_p - ep_avg)
        fee = spread * 2 * sz_total
        pnl = diff * sz_total - fee
        capital += pnl
        entry_ts = min(u['entry_ts'] for u in units)
        t = Trade(
            entry_time=entry_ts, exit_time=ts_arr[end_i - 1],
            entry_price=ep_avg, exit_price=exit_p,
            direction=1, size=sz_total,
            pnl=pnl, fee=fee,
            entry_funding=0, exit_funding=0, funding_pnl=0,
            reason="收盘",
        )
        trades.append(t)
        equity_curve.append((ts_arr[end_i - 1], capital))

    metrics = _calc_metrics(trades, equity_curve, initial_capital)
    price_curve = [(b.timestamp, b.close) for b in bins_1d
                   if start_ts <= b.timestamp <= end_ts + 86400]
    engine_sim = EngineSim(trades, equity_curve, initial_capital)
    return metrics, engine_sim, price_curve

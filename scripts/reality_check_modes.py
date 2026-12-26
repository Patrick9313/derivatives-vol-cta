"""终极现实检查：
1. Unit加仓+盈利再投入 → 产生460倍（纯数学幻觉）
2. Unit加仓+固定本金10万（赚了不放大仓位）→ 结果？
3. 不加仓+固定本金 → 策略真实edge
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from datetime import datetime, timezone, timedelta
import numpy as np
from core.backtest import DataRepository

BJ_TZ = timezone(timedelta(hours=8))
start_ts = int(datetime(2016, 1, 1, tzinfo=BJ_TZ).timestamp())
tr_end = int(datetime(2023, 12, 31, 23, 59, tzinfo=BJ_TZ).timestamp())
va_st = int(datetime(2024, 1, 1, tzinfo=BJ_TZ).timestamp())
end_ts = int(datetime(2026, 6, 30, 23, 59, tzinfo=BJ_TZ).timestamp())

# 直接重写回测：两种模式对比
def backtest_fixed(start, end, mode,
                   dc_entry_n=10, hold_days=80, sl_atr=3.0,
                   unit_add_step=0.5, max_unit=4, use_ma=True,
                   leverage=300, ppu=0.003, base_capital=100000):
    """
    mode:
      'compound_unit' = Unit加仓 + 盈利再投入（幻觉版，原策略）
      'fixedcap_unit' = Unit加仓 + 固定base_capital计算仓位（加仓但本金不膨胀）
      'compound_nounit' = 不加仓 + 盈利再投入
      'fixedcap_nounit' = 不加仓 + 固定本金
    """
    DataRepository.reset()
    repo = DataRepository('XAU_USD')
    repo.load(start, end)
    bins = repo.bins[1440]
    N = len(bins)
    ts = np.array([b.timestamp for b in bins])
    op = np.array([b.open for b in bins])
    hi = np.array([b.high for b in bins])
    lo = np.array([b.low for b in bins])
    cl = np.array([b.close for b in bins])

    ma50 = np.full(N, np.nan)
    ma200 = np.full(N, np.nan)
    for i in range(N):
        if i >= 50: ma50[i] = np.mean(cl[i-50:i])
        if i >= 200: ma200[i] = np.mean(cl[i-200:i])
    tr = np.zeros(N)
    for i in range(1,N):
        tr[i] = max(hi[i]-lo[i], abs(hi[i]-cl[i-1]), abs(lo[i]-cl[i-1]))
    atr = np.full(N, np.nan)
    for i in range(14,N):
        atr[i] = np.mean(tr[i-14:i])

    for si in range(N):
        if ts[si] >= start: break
    si = max(si, 200)
    for ei in range(si, N):
        if ts[ei] > end+86400: break

    capital = base_capital
    trades = []
    units = []; gstop=0
    peak = capital; max_dd=0
    eq = []
    spread = 0.35

    for i in range(max(si, dc_entry_n), ei):
        if np.isnan(atr[i]) or atr[i] < 1: continue
        bull = (use_ma and not np.isnan(ma50[i]) and not np.isnan(ma200[i]) and ma50[i] > ma200[i]) or not use_ma

        # 仓位计算（核心区别：用base_capital还是当前capital）
        if mode in ('compound_unit', 'compound_nounit'):
            cap_for_size = capital   # 盈利再投入
        else:
            cap_for_size = base_capital  # 固定本金
        actual_max_unit = max_unit if mode in ('compound_unit','fixedcap_unit') else 1

        if units:
            # 止损
            if gstop > 0 and lo[i] <= gstop:
                tot = sum(u['sz'] for u in units)
                ep = sum(u['ep']*u['sz'] for u in units)/tot
                diff = gstop - ep
                pnl = diff*tot - spread*2*tot
                capital += pnl
                entry_t = min(u['et'] for u in units)
                trades.append(('sl', entry_t, ts[i], ep, gstop, tot, pnl))
                peak = max(peak, capital)
                max_dd = max(max_dd, (peak-capital)/peak)
                units = []

            # 到期
            if units:
                open_list=[]; expired=[]
                for u in units:
                    if i >= u['exp']: expired.append(u)
                    else: open_list.append(u)
                if expired:
                    tot = sum(u['sz'] for u in expired)
                    ep = sum(u['ep']*u['sz'] for u in expired)/tot
                    xp = cl[i]
                    diff = xp-ep
                    pnl = diff*tot - spread*2*tot
                    capital += pnl
                    entry_t = min(u['et'] for u in expired)
                    trades.append(('exp', entry_t, ts[i], ep, xp, tot, pnl))
                    peak = max(peak, capital)
                    max_dd = max(max_dd, (peak-capital)/peak)
                units = open_list
                if units:
                    lep = max(u['ep'] for u in units)
                    li = max(u['idx'] for u in units)
                    a = atr[li] if not np.isnan(atr[li]) else atr[i]
                    gstop = lep - sl_atr*a
                else:
                    gstop = 0

            # Unit加仓
            if units and len(units) < actual_max_unit:
                lep = max(u['ep'] for u in units)
                li = max(u['idx'] for u in units)
                a = atr[li] if not np.isnan(atr[li]) else atr[i]
                add_lvl = lep + unit_add_step*a
                if hi[i] >= add_lvl:
                    ep = add_lvl
                    sz = (cap_for_size * ppu * leverage) / ep
                    units.append({'idx':i,'et':ts[i],'ep':ep,'sz':sz,'exp':i+hold_days})
                    gstop = ep - sl_atr*a

        # 入场
        if not units and bull:
            upper = float(np.max(hi[i-dc_entry_n:i]))
            if hi[i] > upper:
                ep = cl[i]
                a = atr[i]
                sz = (cap_for_size * ppu * leverage) / ep
                units = [{'idx':i,'et':ts[i],'ep':ep,'sz':sz,'exp':i+hold_days}]
                gstop = ep - sl_atr*a

        eq.append((ts[i], capital))

    if units:
        tot = sum(u['sz'] for u in units)
        ep = sum(u['ep']*u['sz'] for u in units)/tot
        xp = cl[ei-1]
        diff = xp-ep
        pnl = diff*tot - spread*2*tot
        capital += pnl
        entry_t = min(u['et'] for u in units)
        trades.append(('end', entry_t, ts[ei-1], ep, xp, tot, pnl))
        eq.append((ts[ei-1], capital))

    ret = (capital-base_capital)/base_capital*100
    n = len(trades)
    wins = [t for t in trades if t[6] > 0]
    wr = len(wins)/n*100 if n else 0
    avg_pnl = sum(t[6] for t in trades)/n if n else 0
    return ret, n, wr, max_dd*100, capital, avg_pnl

base_params = dict(
    dc_entry_n=10, hold_days=80, sl_atr=3.0,
    unit_add_step=0.5, max_unit=4, use_ma=True,
    leverage=300, ppu=0.003, base_capital=100000)

print("="*80)
print("现实检查：4种模式对比（lev=300, 每Unit=0.3%）")
print("="*80)
print(f"\n{'模式':<24} {'训练Ret':>10} {'训练N':>5} {'训练WR%':>8} {'训练DD%':>8} | "
      f"{'验证Ret':>10} {'验证N':>5} {'验证WR%':>8} {'验证DD%':>8}")
print("-"*110)
modes = [
    ('compound_unit', 'Unit加仓+盈利再投入(幻觉)'),
    ('fixedcap_unit',   'Unit加仓+固定本金    '),
    ('compound_nounit', '不加仓+盈利再投入     '),
    ('fixedcap_nounit', '不加仓+固定本金       '),
]
for mkey, mlabel in modes:
    r_tr = backtest_fixed(start_ts, tr_end, mkey, **base_params)
    r_va = backtest_fixed(va_st, end_ts, mkey, **base_params)
    print(f"{mlabel:<24} {r_tr[0]:>9.1f}% {r_tr[1]:>5} {r_tr[2]:>7.1f}% {r_tr[3]:>7.1f}% | "
          f"{r_va[0]:>9.1f}% {r_va[1]:>5} {r_va[2]:>7.1f}% {r_va[3]:>7.1f}%")

print(f"\n\n关键：固定本金版本下，每笔平均盈亏（训练集）：")
for mkey, mlabel in modes:
    r = backtest_fixed(start_ts, tr_end, mkey, **base_params)
    print(f"  {mlabel}: ${r[5]:,.0f} / 笔 (初始本金$100k)")

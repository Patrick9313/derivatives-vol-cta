"""
组合策略审计 - 完全复刻GUI _run_portfolio 逻辑
- BTC+ETH (1:1 等权)
- BTC+ETH+SOL (1:1:1 等权)
"""
import sys, os, math, inspect
import numpy as np
from scipy import stats
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from core.backtest import (
    DataRepository, BacktestEngine, VolatilityStrategy, BJ_TZ,
)
from core.backtest_gui import get_config, SYMBOLS
from datetime import datetime, timezone, timedelta

BJ_TZ = timezone(timedelta(hours=8))
def bj_ts(y, m, d, end_of_day=False):
    if end_of_day:
        return int(datetime(y, m, d, 23, 59, 59, tzinfo=BJ_TZ).timestamp())
    return int(datetime(y, m, d, 0, 0, 0, tzinfo=BJ_TZ).timestamp())

TRAIN_S = bj_ts(2020, 1, 1); TRAIN_E = bj_ts(2024, 12, 31, True)
VAL_S = bj_ts(2025, 1, 1);   VAL_E = bj_ts(2026, 6, 30, True)

# ==== 完全复刻GUI的_EP/_SP参数映射 ====
_EP = set(inspect.signature(BacktestEngine.__init__).parameters.keys()) - {'self'}
_SP = set(inspect.signature(VolatilityStrategy.__init__).parameters.keys()) - {'self'}

def run_one(sym_key, s, e, position_pct=None, leverage=None):
    """完全复刻GUI _run_portfolio_one"""
    cfg = get_config(sym_key)
    ep = {p: getattr(cfg, p.upper()) for p in _EP if hasattr(cfg, p.upper())}
    ep.update({'slippage': 0, 'contract_size': 0.01, 'max_positions': 1})
    if position_pct is not None:
        ep['position_pct'] = float(position_pct)
    if leverage is not None:
        ep['leverage'] = float(leverage)
    sp = {p: getattr(cfg, p.upper()) for p in _SP if hasattr(cfg, p.upper())}
    DataRepository.reset()
    symbol = SYMBOLS[sym_key]["symbol"]
    repo = DataRepository(symbol=symbol)
    repo.load(s, e)
    eng = BacktestEngine(**ep)
    strat = VolatilityStrategy(**sp)
    m = eng.run(repo, strat, quiet=True)
    return m, list(eng.equity_curve), list(eng.trades), cfg

def combine_equity(curves, weights, initial_capital):
    """完全复刻GUI _combine_equity: 归一化后加权叠加"""
    engine_capital = 100_000
    sub_capitals = [initial_capital * w for w in weights]
    normalized = []
    for curve in curves:
        if not curve:
            normalized.append({})
            continue
        ts_returns = {}
        for ts, eq in curve:
            ts_returns[ts] = eq / engine_capital
        normalized.append(ts_returns)
    all_ts = set()
    for nr in normalized:
        all_ts.update(nr.keys())
    all_ts = sorted(all_ts)
    last_vals = [1.0] * len(normalized)
    combined = []
    for ts in all_ts:
        total = 0
        for i, nr in enumerate(normalized):
            if ts in nr:
                last_vals[i] = nr[ts]
            total += last_vals[i] * sub_capitals[i]
        combined.append((ts, total))
    return combined

def calc_combo_metrics(curve, initial_capital):
    """完全复刻GUI _calc_combo_metrics + 补全全套指标"""
    import numpy as np
    from scipy import stats
    if not curve:
        return {}
    final = curve[-1][1]
    total_return = (final - initial_capital) / initial_capital
    
    # MaxDD
    peak = curve[0][1]
    max_dd = 0.0
    for _, eq in curve:
        peak = max(peak, eq)
        dd = (peak - eq) / peak if peak > 0 else 0
        max_dd = max(max_dd, dd)
    
    # 日权益
    daily_equity = {}
    for ts, eq in curve:
        dt = datetime.fromtimestamp(ts, tz=BJ_TZ).date()
        daily_equity[dt] = eq
    dates = sorted(daily_equity.keys())
    sharpe = sortino = calmar = 0
    ann_return = skewness = kurtosis = var95 = es95 = 0
    
    if len(dates) >= 2:
        daily_returns = []
        for i in range(1, len(dates)):
            prev = daily_equity[dates[i-1]]
            curr = daily_equity[dates[i]]
            if prev > 0:
                daily_returns.append((curr - prev) / prev)
        if daily_returns:
            avg = sum(daily_returns) / len(daily_returns)
            var = sum((r - avg)**2 for r in daily_returns) / len(daily_returns)
            std = math.sqrt(var)
            sharpe = (avg / std) * math.sqrt(252) if std > 0 else 0
            
            neg = [r for r in daily_returns if r < 0]
            if neg:
                neg_avg = sum(neg) / len(neg)
                neg_var = sum((r - neg_avg)**2 for r in neg) / len(neg)
                std_neg = math.sqrt(neg_var)
                sortino = (avg / std_neg) * math.sqrt(252) if std_neg > 0 else 0
            
            ann_return = (1 + avg) ** 252 - 1 if avg > -0.99 else 0
            calmar = ann_return / max_dd if max_dd > 0 else float('inf')
            
            if len(daily_returns) > 3:
                skewness = float(stats.skew(np.array(daily_returns)))
                kurtosis = float(stats.kurtosis(np.array(daily_returns)))
            
            arr = np.array(daily_returns)
            var95 = float(np.percentile(arr, 5)) * 100
            ts_ = int(0.05 * len(arr))
            if ts_ > 0:
                sorted_r = np.sort(arr)
                es95 = float(np.mean(sorted_r[:ts_])) * 100
            else:
                es95 = var95
    
    return {
        "final": final,
        "total_return": total_return,
        "max_dd": max_dd,
        "sharpe_252": sharpe,
        "sharpe_365": (sum(daily_returns)/max(len(daily_returns),1) / max(math.sqrt(sum((r - sum(daily_returns)/max(len(daily_returns),1))**2 for r in daily_returns)/max(len(daily_returns),1)),0.0001)) * math.sqrt(365) if (daily_returns) else 0,
        "sortino": sortino,
        "calmar": calmar,
        "ann_return": ann_return * 100,
        "skewness": skewness,
        "kurtosis": kurtosis,
        "var95": var95,
        "es95": es95,
        "n_days": len(dates),
    }

def print_header(title):
    print()
    print("=" * 85)
    print(f"  {title}")
    print("=" * 85)

def run_scenario(active_symbols, weights, title, scale_factor=1.0, cap=100000):
    print_header(f"🎯 {title}  weights={[f'{w*100:.0f}%' for w in weights]}  scale={scale_factor}x  cap=${cap:,.0f}")
    
    base_pos = {s: float(get_config(s).POSITION_PCT) for s in active_symbols}
    effective_pos = {s: base_pos[s] * scale_factor for s in active_symbols}
    actual_total = sum(effective_pos[s] * weights[i] for i, s in enumerate(active_symbols)) * 100
    print(f"  基础仓位: " + ", ".join([f"{s}={base_pos[s]*100:.1f}%" for s in active_symbols]))
    print(f"  实际仓位: " + ", ".join([f"{s}={effective_pos[s]*100:.1f}%" for s in active_symbols]))
    print(f"  加权合计仓位: {actual_total:.2f}%")
    
    results = {"train": {}, "val": {}}
    
    for phase, s, e in [("train", TRAIN_S, TRAIN_E), ("val", VAL_S, VAL_E)]:
        print(f"\n  ▶ {phase.upper()} 集: {datetime.fromtimestamp(s,tz=BJ_TZ).strftime('%Y-%m-%d')} → {datetime.fromtimestamp(e,tz=BJ_TZ).strftime('%Y-%m-%d')}")
        
        curves = []
        individual = {}
        for i, sym_key in enumerate(active_symbols):
            m, curve, trades, cfg = run_one(sym_key, s, e, position_pct=effective_pos[sym_key])
            curves.append(curve)
            individual[sym_key] = (m, trades, cfg)
            n = len(trades)
            wr = sum(1 for t in trades if t.is_win) / max(n,1) * 100
            ret_pct = m.get("total_return", 0) * 100
            sh = m.get("sharpe", 0)
            dd = m.get("max_drawdown", 0) * 100
            print(f"    {sym_key:4s}: 交易{n:4d}笔  胜率{wr:5.1f}%  收益{ret_pct:8.1f}%  Sharpe{sh:6.3f}  DD{dd:5.1f}%  PnL=${sum(t.pnl for t in trades):+,.0f}")
        
        combo_curve = combine_equity(curves, weights, cap)
        combo_m = calc_combo_metrics(combo_curve, cap)
        
        cm = combo_m
        print()
        print(f"    {title} 组合:")
        print(f"      最终资金: ${cm['final']:>12,.0f}")
        print(f"      总收益:   {cm['total_return']*100:>8.1f}%")
        print(f"      MaxDD:    {cm['max_dd']*100:>8.2f}%")
        print(f"      Sharpe(252): {cm['sharpe_252']:>7.3f}")
        print(f"      Sharpe(365): {cm['sharpe_365']:>7.3f}")
        print(f"      Sortino:   {cm['sortino']:>7.3f}")
        print(f"      Calmar:    {cm['calmar']:>7.3f}")
        print(f"      年化:      {cm['ann_return']:>7.1f}%")
        if cm['skewness'] != 0:
            print(f"      偏度: {cm['skewness']:+.3f}  超额峰度: {cm['kurtosis']:+.3f}")
            print(f"      VaR95: {cm['var95']:.2f}%  ES95: {cm['es95']:.2f}%")
        
        results[phase] = {"combo_m": combo_m, "individual": individual, "combo_curve": combo_curve}
    
    # Phase汇总
    t_m = results["train"]["combo_m"]
    v_m = results["val"]["combo_m"]
    print(f"\n  {title} 两期汇总:")
    print(f"    训练: 收益{t_m['total_return']*100:.0f}%  DD{t_m['max_dd']*100:.1f}%  Sh{t_m['sharpe_252']:.2f} / So{t_m['sortino']:.2f}")
    print(f"    验证: 收益{v_m['total_return']*100:.0f}%  DD{v_m['max_dd']*100:.1f}%  Sh{v_m['sharpe_252']:.2f} / So{v_m['sortino']:.2f}")
    print(f"    Score(Sh×Sh 252): {t_m['sharpe_252']*v_m['sharpe_252']:.4f}")
    print(f"    Score(Sh×Sh 365): {t_m['sharpe_365']*v_m['sharpe_365']:.4f}")
    
    # 过拟合判断
    if v_m['sharpe_252'] > t_m['sharpe_252']:
        print(f"    ✅ 验证Sharpe({v_m['sharpe_252']:.2f}) > 训练({t_m['sharpe_252']:.2f}) — 非过拟合")
    else:
        print(f"    ⚠️  验证Sharpe({v_m['sharpe_252']:.2f}) < 训练({t_m['sharpe_252']:.2f})")
    
    if v_m['max_dd'] < t_m['max_dd']:
        print(f"    ✅ 验证DD({v_m['max_dd']*100:.1f}%) < 训练({t_m['max_dd']*100:.1f}%) — 风险收缩")
    
    return results

def run_all():
    print()
    print("=" * 85)
    print("  🏛️  组合策略机构级审计  (完全复刻GUI组合逻辑)  2026-08-30")
    print("=" * 85)
    print(f"  训练集: {datetime.fromtimestamp(TRAIN_S,tz=BJ_TZ).strftime('%Y-%m-%d')} → {datetime.fromtimestamp(TRAIN_E,tz=BJ_TZ).strftime('%Y-%m-%d')}")
    print(f"  验证集: {datetime.fromtimestamp(VAL_S,tz=BJ_TZ).strftime('%Y-%m-%d')} → {datetime.fromtimestamp(VAL_E,tz=BJ_TZ).strftime('%Y-%m-%d')}")
    print(f"  注意: Sharpe 用 GUI 标准 sqrt(252), 同时附 sqrt(365) 供参考对比")
    
    # 1. BTC+ETH 双品种 1:1 等权 (GUI 默认 scale=1.0, cap=10w)
    r_be = run_scenario(
        active_symbols=["BTC", "ETH"],
        weights=[0.5, 0.5],
        title="BTC+ETH 双品种1:1等权",
        scale_factor=1.0,
    )
    
    # 2. BTC+ETH+SOL 三品种 1:1:1 等权
    r_bes = run_scenario(
        active_symbols=["BTC", "ETH", "SOL"],
        weights=[1/3, 1/3, 1/3],
        title="BTC+ETH+SOL 三品种1:1:1等权",
        scale_factor=1.0,
    )
    
    # 3. 汇总对比表
    print()
    print("=" * 85)
    print("  📊 组合方案综合对比表 (GUI参数 scale=1.0, 10w本金)")
    print("=" * 85)
    
    schemes = [
        ("BTC+ETH 1:1",       r_be),
        ("BTC+ETH+SOL 1:1:1", r_bes),
    ]
    
    hdr = f"{'方案':<20} {'期':<4} {'收益%':>9} {'DD%':>6} {'Sh252':>7} {'So252':>7} {'Ca':>7} {'Score252':>9}"
    print(f"\n{hdr}")
    print("-" * 85)
    
    for name, r in schemes:
        tm = r["train"]["combo_m"]
        vm = r["val"]["combo_m"]
        sc = tm["sharpe_252"] * vm["sharpe_252"]
        for lbl, m in [("训练", tm), ("验证", vm)]:
            row = f"{name:<20} {lbl:<4} {m['total_return']*100:>8.1f}% {m['max_dd']*100:>5.1f}% {m['sharpe_252']:>7.3f} {m['sortino']:>7.3f} {m['calmar']:>7.3f}"
            if lbl == "验证":
                row += f" {sc:>9.4f}"
            print(row)
    
    # 机构审计总结
    print()
    print("=" * 85)
    print("  🏛️  机构审计总结")
    print("=" * 85)
    
    for name, r in schemes:
        tm = r["train"]["combo_m"]
        vm = r["val"]["combo_m"]
        sc = tm["sharpe_252"] * vm["sharpe_252"]
        
        print(f"\n  {'─'*60}")
        print(f"  📌 {name}  Score(Sh252×Sh252)={sc:.4f}")
        print(f"  {'─'*60}")
        
        checks = [
            ("训练Sharpe≥1.0", tm["sharpe_252"] >= 1.0, f"{tm['sharpe_252']:.2f}"),
            ("验证Sharpe≥1.0", vm["sharpe_252"] >= 1.0, f"{vm['sharpe_252']:.2f}"),
            ("训练DD≤30%", tm["max_dd"] <= 0.30, f"{tm['max_dd']*100:.1f}%"),
            ("验证DD≤30%", vm["max_dd"] <= 0.30, f"{vm['max_dd']*100:.1f}%"),
            ("训练收益≥100%", tm["total_return"] >= 1.0, f"{tm['total_return']*100:.0f}%"),
            ("验证收益≥50%", vm["total_return"] >= 0.5, f"{vm['total_return']*100:.0f}%"),
            ("Sortino > Sharpe (下行可控)", vm["sortino"] > vm["sharpe_252"], f"{vm['sortino']:.2f}>{vm['sharpe_252']:.2f}"),
        ]
        for desc, ok, val in checks:
            print(f"    {'✅' if ok else '❌'} {desc}: {val}")
        
        # 过拟合判断
        if vm["sharpe_252"] > tm["sharpe_252"]:
            print(f"    ✅ 验证Sharpe({vm['sharpe_252']:.2f}) > 训练({tm['sharpe_252']:.2f}) — 无过拟合")
        else:
            gap = (vm["sharpe_252"] - tm["sharpe_252"]) / max(tm["sharpe_252"], 0.001) * 100
            print(f"    ⚠️  验证Sharpe下滑{gap:.0f}%: {vm['sharpe_252']:.2f} vs {tm['sharpe_252']:.2f}")
        
        if vm["max_dd"] < tm["max_dd"]:
            print(f"    ✅ 验证DD({vm['max_dd']*100:.1f}%) < 训练({tm['max_dd']*100:.1f}%) — 风险更集中在训练期")
        
        if vm["skewness"] > 0:
            print(f"    📐 验证偏度=+{vm['skewness']:.2f} — 正偏，盈利尾部厚（好）")
        else:
            print(f"    📐 验证偏度={vm['skewness']:.2f} — 负偏，亏损尾部厚（警惕）")
        
        print(f"    💵 VaR(95%)={vm['var95']:.2f}%  ES(95%)={vm['es95']:.2f}%")

if __name__ == "__main__":
    run_all()

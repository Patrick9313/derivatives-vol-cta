"""
机构级策略审计脚本 v2 - 使用真实配置
"""
import sys, os, math
import numpy as np
from scipy import stats
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from core.backtest import DataRepository, BacktestEngine, VolatilityStrategy, BJ_TZ
from core.backtest_gui import get_config
from datetime import datetime, timezone, timedelta

BJ_TZ = timezone(timedelta(hours=8))
def bj_ts(y, m, d): return int(datetime(y, m, d, tzinfo=BJ_TZ).timestamp())

TRAIN_START = bj_ts(2020, 1, 1); TRAIN_END = bj_ts(2024, 12, 31)
VAL_START = bj_ts(2025, 1, 1); VAL_END = bj_ts(2026, 6, 30)

SYMBOLS = {"BTC": "BTC_USDT", "ETH": "ETH_USDT", "SOL": "SOL_USDT"}

def run_bt(symbol, cfg, start_ts, end_ts):
    DataRepository.reset()
    repo = DataRepository(symbol=symbol)
    repo.load(start_ts, end_ts)
    kw = dict(
        long_mult=cfg.LONG_MULT, short_mult=cfg.SHORT_MULT, direction=cfg.DIRECTION,
        use_rsi=cfg.USE_RSI, rsi_min=cfg.RSI_MIN, rsi_max=cfg.RSI_MAX, rsi_window=cfg.RSI_WINDOW,
        use_short_rsi=cfg.USE_SHORT_RSI, short_rsi_min=cfg.SHORT_RSI_MIN, short_rsi_max=cfg.SHORT_RSI_MAX,
        short_adx_threshold=cfg.SHORT_ADX_THRESHOLD,
        r_min=cfg.R_MIN, r_max=cfg.R_MAX,
        use_adx=cfg.USE_ADX, adx_threshold=cfg.ADX_THRESHOLD, adx_window=cfg.ADX_WINDOW, adx_min_threshold=cfg.ADX_MIN_THRESHOLD,
        use_ma=cfg.USE_MA, ma_short=cfg.MA_SHORT, ma_long=cfg.MA_LONG, ma_regime=cfg.MA_REGIME,
        short_use_trend_filter=cfg.SHORT_USE_TREND_FILTER,
        short_only_below_ma=getattr(cfg,'SHORT_ONLY_BELOW_MA',False),
        short_filter_ma_short=getattr(cfg,'SHORT_FILTER_MA_SHORT',20),
        short_filter_ma_long=getattr(cfg,'SHORT_FILTER_MA_LONG',60),
        short_require_di_bear=cfg.SHORT_REQUIRE_DI_BEAR,
        short_max_rebound=cfg.SHORT_MAX_REBOUND, short_min_rebound=cfg.SHORT_MIN_REBOUND, short_rebound_window=cfg.SHORT_REBOUND_WINDOW,
        crash_short_enable=cfg.CRASH_SHORT_ENABLE, crash_short_di_margin=cfg.CRASH_SHORT_DI_MARGIN,
        crash_min_drawdown=cfg.CRASH_MIN_DRAWDOWN, crash_max_rebound_close=cfg.CRASH_MAX_REBOUND_CLOSE,
        crash_short_rsi_min=cfg.CRASH_SHORT_RSI_MIN, crash_short_rsi_max=cfg.CRASH_SHORT_RSI_MAX,
        crash_short_mult=cfg.CRASH_SHORT_MULT, crash_short_r_max=cfg.CRASH_SHORT_R_MAX, crash_short_cooldown_days=cfg.CRASH_SHORT_COOLDOWN_DAYS,
        strong_short_enable=cfg.STRONG_SHORT_ENABLE, strong_short_mult=cfg.STRONG_SHORT_MULT, strong_short_adx_thresh=cfg.STRONG_SHORT_ADX_THRESH,
        early_short_enable=cfg.EARLY_SHORT_ENABLE, early_short_adx_min=cfg.EARLY_SHORT_ADX_MIN,
        early_short_di_margin=cfg.EARLY_SHORT_DI_MARGIN, early_short_min_drawdown=cfg.EARLY_SHORT_MIN_DRAWDOWN,
        early_short_min_rebound=cfg.EARLY_SHORT_MIN_REBOUND, early_short_max_rebound=cfg.EARLY_SHORT_MAX_REBOUND,
        early_short_rebound_window=cfg.EARLY_SHORT_REBOUND_WINDOW, early_short_drawdown_window=cfg.EARLY_SHORT_DRAWDOWN_WINDOW,
        early_short_rsi_min=cfg.EARLY_SHORT_RSI_MIN, early_short_rsi_max=cfg.EARLY_SHORT_RSI_MAX,
        early_short_mult=cfg.EARLY_SHORT_MULT, early_short_r_max=cfg.EARLY_SHORT_R_MAX, early_short_cooldown_days=cfg.EARLY_SHORT_COOLDOWN_DAYS,
        extreme_chase_enable=cfg.EXTREME_CHASE_ENABLE, extreme_chase_adx_min=cfg.EXTREME_CHASE_ADX_MIN,
        extreme_chase_di_margin=cfg.EXTREME_CHASE_DI_MARGIN, extreme_chase_min_drawdown=cfg.EXTREME_CHASE_MIN_DRAWDOWN,
        extreme_chase_mult=cfg.EXTREME_CHASE_MULT, extreme_chase_max_rebound=cfg.EXTREME_CHASE_MAX_REBOUND,
        extreme_chase_rebound_win=cfg.EXTREME_CHASE_REBOUND_WIN, extreme_chase_max_bounce=cfg.EXTREME_CHASE_MAX_BOUNCE,
        extreme_chase_rsi_min=cfg.EXTREME_CHASE_RSI_MIN, extreme_chase_rsi_max=cfg.EXTREME_CHASE_RSI_MAX,
        extreme_chase_r_max=cfg.EXTREME_CHASE_R_MAX, extreme_chase_sl_mult=cfg.EXTREME_CHASE_SL_MULT,
        extreme_chase_cooldown_days=cfg.EXTREME_CHASE_COOLDOWN_DAYS, extreme_chase_rt_max_rebound=cfg.EXTREME_CHASE_RT_MAX_REBOUND,
        use_fr_filter=cfg.USE_FR_FILTER, short_fr_min_thresh=cfg.SHORT_FR_MIN_THRESH, long_fr_max_thresh=cfg.LONG_FR_MAX_THRESH,
        breakeven_cooldown_hours=cfg.BREAKEVEN_COOLDOWN_HOURS,
        rsi_use_4h=cfg.RSI_USE_4H, adx_max=cfg.ADX_MAX, ndi_max_for_long=cfg.NDI_MAX_FOR_LONG, pdi_max_for_short=cfg.PDI_MAX_FOR_SHORT,
        ma_slope_max=cfg.MA_SLOPE_MAX, rsi_extreme_skip_long=cfg.RSI_EXTREME_SKIP_LONG, rsi_extreme_skip_short=cfg.RSI_EXTREME_SKIP_SHORT,
        crash_extreme_fear_drop=cfg.CRASH_EXTREME_FEAR_DROP, range_ratio_max=cfg.RANGE_RATIO_MAX, trend_align_window=cfg.TREND_ALIGN_WINDOW,
        breakout_mode=cfg.BREAKOUT_MODE, use_pct_r=cfg.USE_PCT_R, pct_r_value=cfg.PCT_R_VALUE,
        auto_breakout_bear=cfg.AUTO_BREAKOUT_BEAR, short_breakout_mult=cfg.SHORT_BREAKOUT_MULT,
        bear_short_mult=cfg.BEAR_SHORT_MULT, bear_r_min=cfg.BEAR_R_MIN, bear_tp_mult=cfg.BEAR_TP_MULT,
        bear_adx_threshold=cfg.BEAR_ADX_THRESHOLD, bear_position_scale=cfg.BEAR_POSITION_SCALE,
    )
    strat = VolatilityStrategy(**kw)
    eng = BacktestEngine(
        initial_capital=cfg.INITIAL_CAPITAL, leverage=cfg.LEVERAGE, position_pct=cfg.POSITION_PCT,
        sl_amount=cfg.SL_AMOUNT, sl_mult=cfg.SL_MULT, tp_mult=cfg.TP_MULT, short_tp_mult=cfg.SHORT_TP_MULT,
        breakeven_trigger_r=cfg.BREAKEVEN_TRIGGER_R, breakeven_offset=cfg.BREAKEVEN_OFFSET,
        breakeven_cooldown_hours=cfg.BREAKEVEN_COOLDOWN_HOURS, breakeven_enable=cfg.BREAKEVEN_ENABLE,
        maker_fee=cfg.MAKER_FEE, taker_fee=cfg.TAKER_FEE, contract_size=0.01,
        trail_enable=cfg.TRAIL_ENABLE, trail_dist_r=cfg.TRAIL_DIST_R,
        partial_close_enable=cfg.PARTIAL_CLOSE_ENABLE, partial_close_trigger_r=cfg.PARTIAL_CLOSE_TRIGGER_R, partial_close_pct=cfg.PARTIAL_CLOSE_PCT,
        dd_dynamic_position_enable=cfg.DD_DYNAMIC_POSITION_ENABLE, dd_dynamic_position_thresh=cfg.DD_DYNAMIC_POSITION_THRESH, dd_dynamic_position_min_scale=cfg.DD_DYNAMIC_POSITION_MIN_SCALE,
    )
    eng.run(repo, strat)
    return eng

def metrics(eng):
    t = eng.trades
    if not t: return None
    n = len(t)
    wins = [x for x in t if x.pnl > 0]; losses = [x for x in t if x.pnl < 0]
    wr = len(wins)/n; aw = float(np.mean([x.pnl for x in wins])) if wins else 0; al = float(np.mean([x.pnl for x in losses])) if losses else 0
    plr = abs(aw/al) if al != 0 else float('inf')
    gp = sum(x.pnl for x in wins); gl = abs(sum(x.pnl for x in losses))
    pf = gp/gl if gl != 0 else float('inf')
    pnl = float(sum(x.pnl for x in t))
    final = float(eng.equity_curve[-1][1]) if eng.equity_curve else 100000
    ret = (final/100000-1)*100
    days = (t[-1].exit_time - t[0].entry_time)/86400
    eqs = eng.equity_curve
    dv = []; ld = None
    for ts, val in eqs:
        d = datetime.fromtimestamp(ts, tz=BJ_TZ).date()
        if d != ld: dv.append(float(val)); ld = d
    dv = np.array(dv)
    dr = np.diff(dv)/dv[:-1]
    n_d = len(dr)
    ad = float(np.mean(dr)); sd = float(np.std(dr, ddof=1)) if n_d > 1 else 0
    sh = (ad/sd)*math.sqrt(365) if sd > 0 else 0
    nr = dr[dr<0]; sn = float(np.std(nr, ddof=1)) if len(nr)>1 else 0
    so = (ad/sn)*math.sqrt(365) if sn > 0 else 0
    ar = float((1+ad)**365-1) if ad > -0.99 else 0
    pk = np.maximum.accumulate(dv); ddp = (pk-dv)/pk; mdd = float(np.max(ddp))
    ca = ar/mdd if mdd > 0 else float('inf')
    sk = float(stats.skew(dr)) if n_d > 3 else 0
    ku = float(stats.kurtosis(dr)) if n_d > 3 else 0
    v95 = float(np.percentile(dr, 5))*100
    es95 = float(np.mean(np.sort(dr)[:int(0.05*n_d)]))*100 if int(0.05*n_d)>0 else v95
    long_t = [x for x in t if x.direction==1]; short_t = [x for x in t if x.direction==-1]
    lp = float(sum(x.pnl for x in long_t)); sp = float(sum(x.pnl for x in short_t))
    lw = sum(1 for x in long_t if x.pnl>0)/len(long_t) if long_t else 0
    sw = sum(1 for x in short_t if x.pnl>0)/len(short_t) if short_t else 0
    return dict(n=n, wr=wr, plr=plr, pf=pf, pnl=pnl, ret=ret, sh=sh, so=so, ca=ca, mdd=mdd*100, ar=ar*100, sk=sk, ku=ku, v95=v95, es95=es95, tpy=n/(days/365) if days>0 else 0, long_n=len(long_t), short_n=len(short_t), lp=lp, sp=sp, lw=lw, sw=sw, days=days)

def run_all():
    print()
    print("=" * 70)
    print("  🏛️  机构级策略审计 (真实配置)  2026-08-30")
    print("=" * 70)
    print("  训练集: 2020-01-01 → 2024-12-31  |  验证集: 2025-01-01 → 2026-06-30")
    
    results = {}
    for key, sym in SYMBOLS.items():
        cfg = get_config(key)
        print()
        print("#" * 60)
        print(f"# {key} ({sym})  v{cfg.STRATEGY_VERSION}")
        print("#" * 60)
        print(f"▶ 训练集...")
        et = run_bt(sym, cfg, TRAIN_START, TRAIN_END); mt = metrics(et)
        print(f"▶ 验证集...")
        ev = run_bt(sym, cfg, VAL_START, VAL_END); mv = metrics(ev)
        results[key] = (mt, mv, cfg)
        sc = mt['sh'] * mv['sh']
        
        print(f"\n  📗 训练集: {mt['n']}笔 胜率{mt['wr']*100:.1f}% PF={mt['pf']:.2f} | PnL=${mt['pnl']:,.0f} 收益{mt['ret']:.1f}%")
        print(f"    Sharpe={mt['sh']:.3f} Sortino={mt['so']:.3f} Calmar={mt['ca']:.3f} | MaxDD={mt['mdd']:.1f}% 年化={mt['ar']:.1f}%")
        print(f"    多头: {mt['long_n']}笔 {mt['lw']*100:.0f}%胜 ${mt['lp']:,.0f} | 空头: {mt['short_n']}笔 {mt['sw']*100:.0f}%胜 ${mt['sp']:,.0f}")
        
        print(f"\n  📕 验证集: {mv['n']}笔 胜率{mv['wr']*100:.1f}% PF={mv['pf']:.2f} | PnL=${mv['pnl']:,.0f} 收益{mv['ret']:.1f}%")
        print(f"    Sharpe={mv['sh']:.3f} Sortino={mv['so']:.3f} Calmar={mv['ca']:.3f} | MaxDD={mv['mdd']:.1f}% 年化={mv['ar']:.1f}%")
        print(f"    多头: {mv['long_n']}笔 {mv['lw']*100:.0f}%胜 ${mv['lp']:,.0f} | 空头: {mv['short_n']}笔 {mv['sw']*100:.0f}%胜 ${mv['sp']:,.0f}")
        
        print(f"\n  🎯 Score = Train_Sh × Val_Sh = {mt['sh']:.3f} × {mv['sh']:.3f} = {sc:.4f}")
        print(f"  🔧 关键参数:")
        print(f"     L={cfg.LONG_MULT}, S={cfg.SHORT_MULT}, S/L={cfg.SHORT_MULT/max(cfg.LONG_MULT,0.001):.2f}x, SL={cfg.SL_MULT}, TP={cfg.TP_MULT}")
        print(f"     R=[{cfg.R_MIN},{cfg.R_MAX}], POS={cfg.POSITION_PCT*100:.1f}%, BREAKOUT={cfg.BREAKOUT_MODE}")
        print(f"     过滤: ADX={cfg.USE_ADX}, RSI={cfg.USE_RSI}, MA={cfg.USE_MA}, FR={cfg.USE_FR_FILTER}, RSI4H={cfg.RSI_USE_4H}")
        print(f"     DD_DYN={cfg.DD_DYNAMIC_POSITION_ENABLE}({cfg.DD_DYNAMIC_POSITION_THRESH}/{cfg.DD_DYNAMIC_POSITION_MIN_SCALE})")
        print(f"     BE={cfg.BREAKEVEN_ENABLE}(T={cfg.BREAKEVEN_TRIGGER_R}, O={cfg.BREAKEVEN_OFFSET})")
        
        # 与config记录值对比
        print(f"  📋 vs Config记录值:")
        print(f"     训练: Sharpe {cfg.TRAIN_SHARPE}→{mt['sh']:.2f}  收益 {cfg.TRAIN_RETURN}%→{mt['ret']:.1f}%  DD {cfg.TRAIN_MAX_DD}%→{mt['mdd']:.1f}%  交易 {cfg.TRAIN_TRADES}→{mt['n']}")
        print(f"     验证: Sharpe {cfg.VAL_SHARPE}→{mv['sh']:.2f}  收益 {cfg.VAL_RETURN}%→{mv['ret']:.1f}%  DD {cfg.VAL_MAX_DD}%→{mv['mdd']:.1f}%  交易 {cfg.VAL_TRADES}→{mv['n']}")

    # ===== 综合对比表 =====
    print()
    print("=" * 100)
    print("  📊 三品种综合对比表")
    print("=" * 100)
    
    hdr = f"{'品种':<6} {'期':<4} {'交易':>6} {'胜率':>6} {'PF':>6} {'收益%':>9} {'Sh':>7} {'So':>7} {'Ca':>7} {'DD%':>6} {'Score':>8}"
    print(f"\n{hdr}")
    print("-" * 95)
    
    scores = {}
    for key in ['BTC', 'ETH', 'SOL']:
        mt, mv, cfg = results[key]
        sc = mt['sh'] * mv['sh']; scores[key] = sc
        for lbl, m in [("训练", mt), ("验证", mv)]:
            row = f"{key:<6} {lbl:<4} {m['n']:>6} {m['wr']*100:>5.1f}% {m['pf']:>6.2f} {m['ret']:>8.1f}% {m['sh']:>7.3f} {m['so']:>7.3f} {m['ca']:>7.3f} {m['mdd']:>6.1f}"
            if lbl == "验证":
                row += f" {sc:>8.4f}"
            print(row)
    
    # ===== 机构审计要点 =====
    print()
    print("=" * 100)
    print("  🏛️  机构审计总结")
    print("=" * 100)
    
    for key in ['BTC', 'ETH', 'SOL']:
        mt, mv, cfg = results[key]
        sc = scores[key]
        
        print()
        print("  " + "─" * 60)
        print(f"  📌 {key}  (Score={sc:.4f})")
        print("  " + "─" * 60)
        
        checks = [
            ("训练Sharpe ≥ 1.0", mt["sh"] >= 1.0, f"{mt['sh']:.2f}"),
            ("验证Sharpe ≥ 1.0", mv["sh"] >= 1.0, f"{mv['sh']:.2f}"),
            ("训练DD ≤ 30%", mt["mdd"] <= 30, f"{mt['mdd']:.1f}%"),
            ("验证DD ≤ 30%", mv["mdd"] <= 30, f"{mv['mdd']:.1f}%"),
            ("训练收益 ≥ 100%", mt["ret"] >= 100, f"{mt['ret']:.0f}%"),
            ("验证收益 ≥ 50%", mv["ret"] >= 50, f"{mv['ret']:.0f}%"),
            ("Sortino > Sharpe (下行风险可控)", mv["so"] > mv["sh"], f"{mv['so']:.2f} > {mv['sh']:.2f}"),
        ]
        for desc, ok, val in checks:
            mark = "✅" if ok else "❌"
            print(f"    {mark} {desc}: {val}")
        
        # 过拟合检测
        if mv["sh"] > mt["sh"]:
            print(f"    ✅ 验证Sharpe({mv['sh']:.2f}) > 训练({mt['sh']:.2f}) — 无过拟合信号，泛化良好")
        else:
            gap = (mv["sh"] - mt["sh"]) / max(mt["sh"], 0.001) * 100
            print(f"    ⚠️  验证Sharpe({mv['sh']:.2f}) vs 训练({mt['sh']:.2f}) — 下滑{gap:.0f}%，注意过拟合")
        
        if mv["pf"] > mt["pf"]:
            print(f"    ✅ 验证PF({mv['pf']:.2f}) > 训练({mt['pf']:.2f}) — 盈利稳定性在验证期提升")
        
        if mv["mdd"] > mt["mdd"]:
            print(f"    ⚠️  验证期DD({mv['mdd']:.1f}%) > 训练期({mt['mdd']:.1f}%) — 验证期波动更大")
        
        # 偏度解读
        if mv["sk"] > 0:
            print(f"    📐 验证偏度=+{mv['sk']:.2f} — 正偏，盈利交易的pnl尾部更厚（好）")
        else:
            print(f"    📐 验证偏度={mv['sk']:.2f} — 负偏，亏损交易的pnl尾部更厚（警惕）")
        
        if mv["ku"] > 0:
            print(f"    📐 验证超额峰度=+{mv['ku']:.2f} — 厚尾分布，极端事件概率高于正态")
        
        print(f"    💵 VaR(95%)={mv['v95']:.2f}% | ES(95%)={mv['es95']:.2f}%")

if __name__ == "__main__":
    run_all()

"""
批量回测 — Gate TradFi 14 个新品种 + BTC/ETH/SOL 基线
======================================================
统一从 cfg 对象取参数, 构造 Engine + VolatilityStrategy
"""
import sys, os, time, inspect, math
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from datetime import datetime, timezone, timedelta
BJ_TZ = timezone(timedelta(hours=8))

from importlib import import_module
from core.backtest import DataRepository, BacktestEngine, VolatilityStrategy
from core.backtest_gui import SYMBOLS

_EP = set(inspect.signature(BacktestEngine.__init__).parameters.keys()) - {"self"}
_SP = set(inspect.signature(VolatilityStrategy.__init__).parameters.keys()) - {"self"}

def _cfg_to_kwargs(cfg, keys):
    result = {}
    for k in keys:
        upper = k.upper()
        if hasattr(cfg, upper):
            result[k] = getattr(cfg, upper)
    return result

def _repo_symbol(sym_key):
    return SYMBOLS[sym_key]["symbol"]

def _to_ts(date_str):
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=BJ_TZ)
    return int(dt.timestamp())

def _fix_metrics(m, days):
    """engine.run 返回的 dict 缺 calmar / num_trades, 补一下"""
    if not m:
        return m
    m = dict(m)  # 浅拷贝
    # num_trades ← total_trades
    if "num_trades" not in m and "total_trades" in m:
        m["num_trades"] = m["total_trades"]
    # calmar ← 年化收益 / 最大回撤
    ann = (1 + m.get("total_return", 0)) ** (365.0 / max(days, 1)) - 1
    dd = m.get("max_drawdown", 0)
    m["calmar"] = ann / dd if dd > 0 else 0.0
    return m

# =====================================================
SPECS = [
    ("BTC",    "BTC",    "btc_usdt.strategy_config",    "2022-01-01", "2025-06-30", "2025-07-01", "2026-09-09", "基线/6年"),
    ("ETH",    "ETH",    "eth_usdt.strategy_config",    "2022-01-01", "2025-06-30", "2025-07-01", "2026-09-09", "基线/6年"),
    ("SOL",    "SOL",    "sol_usdt.strategy_config",    "2022-01-01", "2025-06-30", "2025-07-01", "2026-09-09", "基线/6年"),
    ("XAU",    "XAU",    "xau_usd.strategy_config",     "2023-09-13", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("XAG",    "XAG",    "xag_usd.strategy_config",     "2023-09-13", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("XPT",    "XPT",    "xpt_usd.strategy_config",     "2023-09-13", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("XTI",    "XTI",    "xti_usd.strategy_config",     "2023-09-13", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("XBR",    "XBR",    "xbr_usd.strategy_config",     "2023-09-13", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("NG",     "NG",     "ng_usd.strategy_config",      "2021-03-17", "2025-06-30", "2025-07-01", "2026-09-09", "5.5年"),
    ("NAS100", "NAS100", "nas100_usd.strategy_config",  "2023-09-13", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("US500",  "US500",  "us500_usd.strategy_config",   "2023-09-13", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("US30",   "US30",   "us30_usd.strategy_config",    "2023-09-13", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("GER40",  "GER40",  "ger40_usd.strategy_config",   "2023-09-11", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("UK100",  "UK100",  "uk100_usd.strategy_config",   "2023-09-11", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("HK50",   "HK50",   "hk50_usd.strategy_config",    "2022-12-22", "2025-12-31", "2026-01-01", "2026-09-09", "3.75年"),
    ("JPN225", "JPN225", "jpn225_usd.strategy_config",  "2023-09-12", "2025-12-31", "2026-01-01", "2026-09-09", "3年"),
    ("WHEAT",  "WHEAT",  "wheat_usd.strategy_config",   "2021-03-18", "2025-06-30", "2025-07-01", "2026-09-09", "5.5年"),
]

def run_one(sym_key, cfg, s, e):
    symbol = _repo_symbol(sym_key)
    ekw = _cfg_to_kwargs(cfg, _EP)
    skw = _cfg_to_kwargs(cfg, _SP)
    eng = BacktestEngine(**ekw)
    strat = VolatilityStrategy(**skw)
    repo = DataRepository(symbol=symbol)
    repo.load(s, e)
    m = eng.run(repo, strat, quiet=True)
    days = (e - s) / 86400.0
    return _fix_metrics(m, days)

def run_three(sym_key, cfg, tr_s, tr_e, va_s, va_e):
    full_s = _to_ts(tr_s); full_e = _to_ts(va_e)
    tr_s = _to_ts(tr_s); tr_e = _to_ts(tr_e)
    va_s = _to_ts(va_s); va_e = _to_ts(va_e)
    return {
        "full":  run_one(sym_key, cfg, full_s, full_e),
        "train": run_one(sym_key, cfg, tr_s, tr_e),
        "val":   run_one(sym_key, cfg, va_s, va_e),
    }

def fmt(m):
    if not m or m.get("num_trades", 0) == 0:
        return "NO_TRADES"
    return "S={:>6.2f} C={:>5.2f} WR={:>5.1f}% N={:>5d} Ret={:>7.1f}% DD={:>5.1f}%".format(
        m.get("sharpe", 0), m.get("calmar", 0),
        m.get("win_rate", 0)*100, m.get("num_trades", 0),
        m.get("total_return", 0)*100, m.get("max_drawdown", 0)*100)

# =====================================================
print()
print("=" * 120)
print("  Gate TradFi 批量回测 — 默认策略参数 (VolatilityStrategy)")
print("  {} 个品种 (BTC/ETH/SOL 基线 + 14 新品种)".format(len(SPECS)))
print("=" * 120)
print()
hdr = "{:<7s} {:>32s} | {:>32s} | {:>32s} | {:<12s}".format("品种", "Full", "Train", "Val", "数据")
print(hdr)
print("-" * 120)

results_all = {}
t0 = time.time()
errors = []

for display, sym_key, mod, tr_s, tr_e, va_s, va_e, data_desc in SPECS:
    try:
        cfg = import_module(mod).cfg
        r = run_three(sym_key, cfg, tr_s, tr_e, va_s, va_e)
        results_all[display] = r
        print("{:<7s} {:>32s} | {:>32s} | {:>32s} | {:<12s}".format(
            display, fmt(r["full"]), fmt(r["train"]), fmt(r["val"]), data_desc))
    except Exception as e:
        import traceback
        traceback.print_exc()
        errors.append(display)
        print("{:<7s} ERR: {}".format(display, str(e)[:90]))
    sys.stdout.flush()

print("-" * 120)
print("总耗时: {:.1f}s | 成功: {}/{}".format(time.time()-t0, len(SPECS)-len(errors), len(SPECS)))
if errors:
    print("错误品种:", errors)

# =====================================================
# Val Sharpe 排名
# =====================================================
print()
print("=" * 120)
print("  验证集 (Val) Sharpe 排名 — 优化目标参考 (从高到低)")
print("=" * 120)
print()

val_rank = []
for display, r in results_all.items():
    m = r["val"]
    if m and m.get("num_trades", 0) > 0:
        val_rank.append((display, m))
val_rank.sort(key=lambda x: -x[1].get("sharpe", 0))

for i, (disp, m) in enumerate(val_rank, 1):
    flag = " ⭐" if disp in ("BTC", "ETH", "SOL") else ""
    print("  {:>2d}. {:<7s} Sharpe={:>6.2f} Calmar={:>5.2f} WR={:>5.1f}% N={:>5d} Ret={:>7.1f}% DD={:>5.1f}%{}".format(
        i, disp, m.get("sharpe",0), m.get("calmar",0), m.get("win_rate",0)*100,
        m.get("num_trades",0), m.get("total_return",0)*100, m.get("max_drawdown",0)*100, flag))

# 基线指标摘要
print()
print("=" * 120)
print("  BTC/ETH/SOL 基线指标 (优化目标参考)")
print("=" * 120)
for base in ["BTC", "ETH", "SOL"]:
    if base in results_all:
        for seg in ["train", "val", "full"]:
            m = results_all[base][seg]
            if m and m.get("num_trades", 0) > 0:
                print("  {} {}: Sharpe={:.2f} Calmar={:.2f} WinRate={:.1f}% Trades={} Ret={:.1f}% DD={:.1f}%".format(
                    base, seg, m.get("sharpe",0), m.get("calmar",0), m.get("win_rate",0)*100,
                    m.get("num_trades",0), m.get("total_return",0)*100, m.get("max_drawdown",0)*100))

# =====================================================
# Train/Val 划分建议
# =====================================================
print()
print("=" * 120)
print("  训练/验证集划分方案")
print("=" * 120)
print()
print("  品种分组                   | 数据深度 | 训练集                | 验证集               | 比例 | 理由")
print("  " + "-" * 118)
rows = [
    ("BTC/ETH/SOL (加密基线)",  "6-8年",  "2022-01-01 → 2025-06-30", "2025-07-01 → 2026-09-09", "85/15", "2022+ 后, 避开 2018 大熊市 + 2020 无现货"),
    ("NG天然气/WHEAT小麦",     "5.5年",  "2021-03-xx → 2025-06-30", "2025-07-01 → 2026-09-09", "80/20", "数据最长, 训练集充足, 验证集9个月有代表性"),
    ("HK50 恒生",               "3.75年", "2022-12-22 → 2025-12-31", "2026-01-01 → 2026-09-09", "80/20", "HK50 数据最长 TradFi"),
    ("黄金/白银/铂金/油/指数",  "3年",    "2023-09-13 → 2025-12-31", "2026-01-01 → 2026-09-09", "80/20", "Gate TradFi 只有 3 年, 80/20 切最大训练集"),
]
for g, d, t, v, p, r in rows:
    print("  {:<25s} | {:<7s} | {:>22s} | {:>22s} | {:<5s} | {}".format(g, d, t, v, p, r))

print()
print("  优化目标 (达到 BTC/ETH/SOL 水平):")
print("  - Val Sharpe  ≥ 2.5    (BTC/ETH/SOL 典型值)")
print("  - Val Calmar  ≥ 1.5    (回撤/收益比)")
print("  - Val WinRate ≥ 45%    (趋势策略合理水平)")
print("  - Val Trades  ≥ 30     (验证集统计显著性)")
print("=" * 120)

"""
三品种组合策略回测
==================
BTC (v13.0) + SOL (v4.0) + ETH (v1.0)
目标: 分散风险, 平滑PNL曲线
"""
import sys
import os

src_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')
sys.path.insert(0, src_path)

from core.backtest import DataRepository, BacktestEngine, VolatilityStrategy, BJ_TZ
from datetime import datetime, timezone, timedelta
import json

# 统一时间范围 (取交集: 2021-2024训练, 2025-2026验证)
train_start_dt = datetime(2021, 1, 1, 8, 0, tzinfo=BJ_TZ)
train_end_dt = datetime(2024, 12, 31, 23, 59, tzinfo=BJ_TZ)
val_start_dt = datetime(2025, 1, 1, 8, 0, tzinfo=BJ_TZ)
val_end_dt = datetime(2026, 6, 30, 23, 59, tzinfo=BJ_TZ)

train_start = int(train_start_dt.timestamp())
train_end = int(train_end_dt.timestamp())
val_start = int(val_start_dt.timestamp())
val_end = int(val_end_dt.timestamp())

print("="*80)
print("三品种组合策略回测")
print("="*80)

# 三品种配置
strategies = {
    "ETH": {
        "weight": 0.30,  # 30%资金分配
        "strategy_params": {
            "direction": "both",
            "r_min": 30.0,
            "r_max": 400.0,
            "long_mult": 0.06,
            "short_mult": 0.40,
            "use_rsi": True,
            "rsi_window": 50,
            "rsi_min": 52.0,
            "rsi_max": 65.0,
            "rsi_use_4h": True,
            "use_short_rsi": True,
            "short_rsi_min": 45.0,
            "short_rsi_max": 55.0,
            "use_adx": True,
            "adx_threshold": 28.0,
            "adx_window": 14,
            "adx_min_threshold": 0.0,
            "adx_max": 45.0,
            "short_adx_threshold": 40.0,
            "use_ma": True,
            "ma_short": 50,
            "ma_long": 200,
            "ma_regime": 50,
            "ma_filter_only_in_trend": False,
        },
        "engine_params": {
            "position_pct": 0.0068,
            "sl_mult": 0.15,
            "tp_mult": 0.8,
            "breakeven_enable": True,
            "breakeven_trigger_r": 0.50,
            "trail_enable": True,
            "trail_dist_r": 0.20,
            "partial_close_enable": True,
            "partial_close_trigger_r": 1.5,
            "partial_close_pct": 0.40,
            "dd_dynamic_position_enable": True,
            "dd_dynamic_position_thresh": 0.10,
            "dd_dynamic_position_min_scale": 0.30,
        }
    },
    "SOL": {
        "weight": 0.35,  # 35%资金分配
        "strategy_params": {
            "direction": "both",
            "r_min": 10.0,
            "r_max": 200.0,
            "long_mult": 0.08,
            "short_mult": 0.45,
            "use_rsi": True,
            "rsi_window": 50,
            "rsi_min": 52.0,
            "rsi_max": 65.0,
            "rsi_use_4h": True,
            "use_short_rsi": True,
            "short_rsi_min": 45.0,
            "short_rsi_max": 55.0,
            "use_adx": True,
            "adx_threshold": 28.0,
            "adx_window": 14,
            "adx_min_threshold": 0.0,
            "adx_max": 45.0,
            "short_adx_threshold": 40.0,
            "use_ma": True,
            "ma_short": 50,
            "ma_long": 200,
            "ma_regime": 50,
            "ma_filter_only_in_trend": False,
        },
        "engine_params": {
            "position_pct": 0.07,
            "sl_mult": 0.15,
            "tp_mult": 1.8,
            "breakeven_enable": True,
            "breakeven_trigger_r": 0.30,
            "trail_enable": True,
            "trail_dist_r": 0.10,
            "partial_close_enable": True,
            "partial_close_trigger_r": 0.3,
            "partial_close_pct": 0.5,
            "dd_dynamic_position_enable": True,
            "dd_dynamic_position_thresh": 0.03,
            "dd_dynamic_position_min_scale": 0.30,
        }
    },
    "BTC": {
        "weight": 0.35,  # 35%资金分配
        "strategy_params": {
            "direction": "buy",
            "r_min": 300.0,
            "r_max": 4000.0,
            "long_mult": 0.06,
            "use_rsi": True,
            "rsi_window": 50,
            "rsi_min": 50.0,
            "rsi_max": 75.0,
            "rsi_use_4h": True,
            "use_short_rsi": False,
            "use_adx": True,
            "adx_threshold": 25.0,
            "adx_window": 14,
            "adx_min_threshold": 0.0,
            "adx_max": 999.0,
            "short_adx_threshold": 40.0,
            "use_ma": True,
            "ma_short": 20,
            "ma_long": 60,
            "ma_regime": 50,
            "ma_filter_only_in_trend": True,
        },
        "engine_params": {
            "position_pct": 0.03,
            "sl_mult": 0.22,
            "tp_mult": 1.8,
            "breakeven_enable": True,
            "breakeven_trigger_r": 0.60,
            "trail_enable": True,
            "trail_dist_r": 0.30,
            "partial_close_enable": True,
            "partial_close_trigger_r": 2.0,
            "partial_close_pct": 0.40,
            "dd_dynamic_position_enable": True,
            "dd_dynamic_position_thresh": 0.10,
            "dd_dynamic_position_min_scale": 0.38,
        }
    }
}

# 初始资金分配
total_capital = 300000  # 总资金30万
capital_allocations = {
    "ETH": total_capital * 0.30,  # 9万
    "SOL": total_capital * 0.35,  # 10.5万
    "BTC": total_capital * 0.35,  # 10.5万
}

print(f"\n资金分配:")
for symbol, capital in capital_allocations.items():
    print(f"  {symbol}: {capital:,.0f} U ({strategies[symbol]['weight']*100:.0f}%)")

# 运行各品种回测
results = {}
for symbol, config in strategies.items():
    print(f"\n{'='*40}")
    print(f"回测 {symbol}...")
    print(f"{'='*40}")
    
    capital = capital_allocations[symbol]
    
    # 加载数据
    DataRepository.reset()
    repo_train = DataRepository(f"{symbol}_USDT")
    repo_train.load(train_start, train_end)
    
    DataRepository.reset()
    repo_val = DataRepository(f"{symbol}_USDT")
    repo_val.load(val_start, val_end)
    
    # 构建引擎参数
    engine_train_params = {
        "initial_capital": capital,
        "leverage": 200,
        **config["engine_params"]
    }
    engine_train_params["position_pct"] = config["engine_params"]["position_pct"]
    
    # 训练集
    strategy_train = VolatilityStrategy(**config["strategy_params"])
    engine_train = BacktestEngine(**engine_train_params)
    result_train = engine_train.run(repo_train, strategy_train, quiet=True)
    
    # 验证集
    engine_val_params = engine_train_params.copy()
    strategy_val = VolatilityStrategy(**config["strategy_params"])
    engine_val = BacktestEngine(**engine_val_params)
    result_val = engine_val.run(repo_val, strategy_val, quiet=True)
    
    results[symbol] = {
        "train": result_train,
        "val": result_val,
        "capital": capital,
        "trades_train": engine_train.trades,
        "trades_val": engine_val.trades,
    }
    
    print(f"训练集: 收益{result_train['total_return']*100:.1f}% | 最终资金{result_train['final_capital']:,.0f} U")
    print(f"验证集: 收益{result_val['total_return']*100:.1f}% | 最终资金{result_val['final_capital']:,.0f} U")

# 汇总分析
print(f"\n{'='*80}")
print(f"组合策略汇总")
print(f"{'='*80}")

# 计算组合收益
total_train_final = sum(r["train"]["final_capital"] for r in results.values())
total_val_final = sum(r["val"]["final_capital"] for r in results.values())
total_train_return = (total_train_final - total_capital) / total_capital * 100
total_val_return = (total_val_final - total_capital) / total_capital * 100

# 计算组合交易数
total_train_trades = sum(len(r["trades_train"]) for r in results.values())
total_val_trades = sum(len(r["trades_val"]) for r in results.values())

print(f"\n总资金: {total_capital:,.0f} U")
print(f"\n组合表现:")
print(f"  训练集 (2021-2024):")
print(f"    最终资金: {total_train_final:,.0f} U")
print(f"    总收益: {total_train_return:.1f}%")
print(f"    总交易: {total_train_trades} 笔")

print(f"\n  验证集 (2025-2026):")
print(f"    最终资金: {total_val_final:,.0f} U")
print(f"    总收益: {total_val_return:.1f}%")
print(f"    总交易: {total_val_trades} 笔")

# 各品种贡献
print(f"\n各品种贡献 (训练期):")
for symbol, data in results.items():
    profit = data["train"]["final_capital"] - data["capital"]
    contribution = profit / (total_train_final - total_capital) * 100 if total_train_return > 0 else 0
    print(f"  {symbol}: 贡献{profit:+,.0f} U ({contribution:.1f}%)")

# 对比: 单独投资 vs 组合
print(f"\n{'='*80}")
print(f"对比: 单独投资 vs 组合投资")
print(f"{'='*80}")

for symbol in strategies:
    data = results[symbol]
    train_ret = data["train"]["total_return"] * 100
    val_ret = data["val"]["total_return"] * 100
    train_dd = data["train"]["max_drawdown"] * 100
    val_dd = data["val"]["max_drawdown"] * 100
    train_sharpe = data["train"]["sharpe"]
    val_sharpe = data["val"]["sharpe"]
    
    print(f"\n  {symbol} (单独):")
    print(f"    训练: 收益{train_ret:.1f}% | 回撤{train_dd:.1f}% | 夏普{train_sharpe:.2f}")
    print(f"    验证: 收益{val_ret:.1f}% | 回撤{val_dd:.1f}% | 夏普{val_sharpe:.2f}")

print(f"\n  组合策略:")
print(f"    训练: 收益{total_train_return:.1f}% | 交易{total_train_trades}笔")
print(f"    验证: 收益{total_val_return:.1f}% | 交易{total_val_trades}笔")

# 年度PNL分析
print(f"\n{'='*80}")
print(f"组合年度PNL分析")
print(f"{'='*80}")

# 汇总各品种年度PNL
annual_pnl = {}
for symbol, data in results.items():
    for tr in data["trades_train"]:
        if hasattr(tr, 'pnl') and tr.pnl != 0:
            year = datetime.fromtimestamp(tr.entry_time, tz=BJ_TZ).year
            if year not in annual_pnl:
                annual_pnl[year] = 0
            annual_pnl[year] += tr.pnl

print(f"\n年度PNL (组合):")
for year, pnl in sorted(annual_pnl.items()):
    marker = "+" if pnl > 0 else ""
    print(f"  {year}: {marker}{pnl:,.0f} U")

positive_years = sum(1 for v in annual_pnl.values() if v > 0)
print(f"\n年度正收益: {positive_years}/{len(annual_pnl)}")

print(f"\n{'='*80}")
print(f"完成!")
print(f"{'='*80}")

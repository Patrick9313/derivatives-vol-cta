"""
检查v8.0原始配置的资金费率情况
对比不同R范围和TP值对资金费率的影响
"""
import sys
import os

src_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')
sys.path.insert(0, src_path)

from core.backtest import DataRepository, BacktestEngine, VolatilityStrategy, BJ_TZ
from datetime import datetime, timezone, timedelta
import json

# 定义时间范围
train_start_dt = datetime(2020, 1, 1, 8, 0, tzinfo=BJ_TZ)
train_end_dt = datetime(2024, 12, 31, 23, 59, tzinfo=BJ_TZ)

train_start = int(train_start_dt.timestamp())
train_end = int(train_end_dt.timestamp())

# 加载BTC数据
print("加载数据...")
DataRepository.reset()
repo = DataRepository("BTC_USDT")
repo.load(train_start, train_end)

# 对比配置
configs = [
    {
        "name": "v8.0原始 (R=400-10546, TP=4.0)",
        "strategy": {
            "direction": "buy",
            "r_min": 400.0,
            "r_max": 10546.0,
            "long_mult": 0.08,
            "use_rsi": True,
            "rsi_window": 80,
            "rsi_min": 52.0,
            "rsi_max": 82.0,
            "rsi_use_4h": True,
            "use_short_rsi": False,
            "use_adx": True,
            "adx_threshold": 30.0,
            "adx_window": 14,
            "adx_min_threshold": 0.0,
            "adx_max": 999.0,
            "short_adx_threshold": 40.0,
            "use_ma": True,
            "ma_short": 50,
            "ma_long": 200,
            "ma_regime": 50,
            "ma_filter_only_in_trend": False,
        },
        "engine": {
            "initial_capital": 100000,
            "leverage": 200,
            "position_pct": 0.04,
            "sl_mult": 0.34,
            "tp_mult": 4.0,
            "breakeven_enable": True,
            "breakeven_trigger_r": 0.80,
            "trail_enable": True,
            "trail_dist_r": 0.40,
            "partial_close_enable": True,
            "partial_close_trigger_r": 3.0,
            "partial_close_pct": 0.50,
        }
    },
    {
        "name": "新方案 (R=500-8000, TP=2.0)",
        "strategy": {
            "direction": "buy",
            "r_min": 500.0,
            "r_max": 8000.0,
            "long_mult": 0.08,
            "use_rsi": True,
            "rsi_window": 50,
            "rsi_min": 52.0,
            "rsi_max": 68.0,
            "rsi_use_4h": True,
            "use_short_rsi": False,
            "use_adx": True,
            "adx_threshold": 28.0,
            "adx_window": 14,
            "adx_min_threshold": 0.0,
            "adx_max": 50.0,
            "short_adx_threshold": 40.0,
            "use_ma": True,
            "ma_short": 50,
            "ma_long": 200,
            "ma_regime": 50,
            "ma_filter_only_in_trend": False,
        },
        "engine": {
            "initial_capital": 100000,
            "leverage": 200,
            "position_pct": 0.05,
            "sl_mult": 0.25,
            "tp_mult": 2.0,
            "breakeven_enable": True,
            "breakeven_trigger_r": 0.80,
            "trail_enable": True,
            "trail_dist_r": 0.40,
            "partial_close_enable": True,
            "partial_close_trigger_r": 2.0,
            "partial_close_pct": 0.50,
        }
    },
    {
        "name": "中间方案 (R=500-8000, TP=3.5)",
        "strategy": {
            "direction": "buy",
            "r_min": 500.0,
            "r_max": 8000.0,
            "long_mult": 0.08,
            "use_rsi": True,
            "rsi_window": 60,
            "rsi_min": 52.0,
            "rsi_max": 75.0,
            "rsi_use_4h": True,
            "use_short_rsi": False,
            "use_adx": True,
            "adx_threshold": 30.0,
            "adx_window": 14,
            "adx_min_threshold": 0.0,
            "adx_max": 80.0,
            "short_adx_threshold": 40.0,
            "use_ma": True,
            "ma_short": 50,
            "ma_long": 200,
            "ma_regime": 50,
            "ma_filter_only_in_trend": False,
        },
        "engine": {
            "initial_capital": 100000,
            "leverage": 200,
            "position_pct": 0.04,
            "sl_mult": 0.30,
            "tp_mult": 3.5,
            "breakeven_enable": True,
            "breakeven_trigger_r": 0.80,
            "trail_enable": True,
            "trail_dist_r": 0.40,
            "partial_close_enable": True,
            "partial_close_trigger_r": 2.5,
            "partial_close_pct": 0.50,
        }
    },
]

print("="*80)
print("BTC 资金费率对比分析")
print("="*80)

for cfg in configs:
    print(f"\n{'='*60}")
    print(f"配置: {cfg['name']}")
    print(f"{'='*60}")
    
    strategy_params = cfg['strategy']
    engine_params = cfg['engine']
    
    strategy = VolatilityStrategy(**strategy_params)
    engine = BacktestEngine(**engine_params)
    result = engine.run(repo, strategy, quiet=True)
    
    # 详细分析
    trade_pnl = result.get('交易盈亏', 0)
    funding_pnl = result.get('资金费率', 0)
    total_pnl = result.get('总盈亏', 0)
    total_return = result['total_return'] * 100
    max_dd = result['max_drawdown'] * 100
    sharpe = result['sharpe']
    trades = result['total_trades']
    winrate = result['win_rate'] * 100
    
    print(f"交易盈亏: {trade_pnl:+,.0f} U")
    print(f"资金费率: {funding_pnl:+,.0f} U")
    print(f"总盈亏: {total_pnl:+,.0f} U")
    print(f"收益率: {total_return:.2f}%")
    print(f"最大回撤: {max_dd:.2f}%")
    print(f"夏普: {sharpe:.2f}")
    print(f"交易数: {trades}")
    print(f"胜率: {winrate:.1f}%")
    
    # 年度分析
    annual_pnl = {}
    annual_funding = {}
    for tr in engine.trades:
        year = datetime.fromtimestamp(tr.entry_time, tz=BJ_TZ).year
        if hasattr(tr, 'pnl') and tr.pnl != 0:
            annual_pnl[year] = annual_pnl.get(year, 0) + tr.pnl
    
    print(f"\n年度交易盈亏:")
    for year in sorted(annual_pnl.keys()):
        pnl = annual_pnl[year]
        marker = "+" if pnl > 0 else ""
        print(f"  {year}: {marker}{pnl:,.0f} U")
    
    # 资金费率占比
    if trade_pnl != 0:
        funding_ratio = funding_pnl / abs(trade_pnl) * 100
        print(f"\n资金费率/交易盈亏比: {funding_ratio:.1f}%")
        print(f"  (资金费率吃掉了 {funding_ratio:.1f}% 的交易利润)")

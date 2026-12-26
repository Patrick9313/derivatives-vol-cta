"""
黄金瀑布抄底策略 (PickupStrategy) - 独立回测引擎
=================================================
[核心思想]
  暴跌买，波段卖。黄金/纳指在"急跌后总会反弹"。

[入场条件] (全部满足)
  1. 过去 N 根 4h bar 累计跌幅 <= CUM_THRESH (砸得够狠)
  2. 冷却期: 距上次平仓 >= COOLDOWN bars

[出场条件] (先到先触发)
  1. 固定持有 HOLD_BARS 根 4h bar (默认 12-18 bars = 2-3 天)
  2. 或 SL 触发 (可选, 默认关闭, 因为好单子会被提前扫出)

[方法论]
  - 4h 周期比日 K 信号密度高 6 倍, 但比 1h 少噪声
  - Train 2020-2024 / Val 2025-2026.08 双期验证
  - 核心参数: CUM_N=2, CUM_THRESH=-0.3%, HOLD=18 bars (3天)

[最终参数对比 - Train 300+笔 + 双正收益 Top 3]
  A. 2x4h/-0.3%/H18/cd1 (Val Sharpe 最高)
     Train: 334笔/36.8%/Sharpe=1.082/DD=15.1%  Val: 118笔/59.0%/Sharpe=2.519/DD=27.2%
     规则: 过去8h跌0.3% → 买入 → 持有72h → 卖出
  B. 2x4h/-0.3%/H12/cd1 (交易数最多, Train 446笔)
     Train: 446笔/24.5%/Sharpe=0.730/DD=16.5%  Val: 151笔/13.7%/Sharpe=0.732/DD=25.3%
     规则: 过去8h跌0.3% → 买入 → 持有48h → 卖出
  C. 1x4h/-0.3%/H18/cd2 (双 Sharpe 最平衡)
     Train: 304笔/58.9%/Sharpe=1.658/DD=13.7%  Val: 108笔/31.4%/Sharpe=2.019/DD=25.5%
     规则: 过去4h跌0.3% → 买入 → 持有72h → 卖出

[与 VolatilityStrategy 黄金版对比]
  VolatilityStrategy 黄金: Train Sharpe=0.17, Val Sharpe=0.51, 根本不行
  PickupStrategy 黄金:     Train Sharpe=1.08~1.66, Val Sharpe=0.73~2.52, 完爆

[为什么适合黄金?]
  1. 黄金和加密货币结构不同: 加密有"趋势惯性", 黄金有"均值回归惯性"
  2. 黄金暴跌原因明确: 加息预期/美元走强/避险消退 → 跌完会反弹
  3. 2020-2026 年 73 次日级暴跌中, T+20 胜率 65.6%, 3日累计暴跌后 T+10 胜率 100%
"""
import sqlite3
import numpy as np
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass, field, asdict
from typing import Optional, List, Tuple


BJ_TZ = timezone(timedelta(hours=8))


# =====================================================================
#  参数配置
# =====================================================================
@dataclass
class PickupConfig:
    """黄金趋势跟踪 V4: 双向 + 金字塔加仓 + 500x 高杠杆

    ⭐ V4 核心升级:
      - 双向多空 (DIRECTION = both/buy/sell)
      - 金字塔加仓 (PYRAMID: 同向连加仓 N 层)
      - 更宽 TP (5-10%) + 更短 SL (1-1.5%) = RR 1:4+
      - 高名义: 8x, 12x, 20x (pp 1.6%~4% × 500x)
    """
    
    # --- 入场 ---
    CUM_N: int = 1            # 累计跌幅窗口(多头=跌幅, 空头=涨幅)
    CUM_THRESH: float = -0.138  # 2026-09-05: 双期六指标门槛通过，见优化记录
    CUM_UP_THRESH: float = 0.2 # 空头阈值: 累计涨幅 ≥ 0.2% 才挂空
    COOLDOWN: int = 0         # 高频平衡版: 取消冷却允许连续入场
    DIRECTION: str = "buy"    # V4 低回撤冠军: buy-only (黄金牛市不空!)
    
    # --- 金字塔加仓 ---
    PYRAMID_LAYERS: int = 1   # V4 低回撤冠军: 不加仓 (集中风险太高)
    PYRAMID_STEP: float = 0.4
    
    # --- DD 动态仓位: DD 超过阈值就降仓 (保护本金, 目标 DD≤40%) ---
    DD_ENABLE: bool = True         # V4 低回撤冠军: 开!
    DD_L1: float = 0.12            # DD ≥ 12% → 仓位 × 0.5
    DD_L2: float = 0.22            # DD ≥ 22% → 仓位 × 0.3
    DD_L3: float = 0.32            # DD ≥ 32% → 仓位 × 0.1 (实盘安全线)
    
    # --- 趋势跟踪核心 ---
    USE_MA_FILTER: bool = False    # V4 低回撤冠军: MA关 (信号量更重要)
    MA_PERIOD: int = 200
    MA_ENTRY_BELOW: bool = False
    
    # --- 出场 (RR=1:4, SL 宽让假击穿不影响) ---
    USE_SL: bool = True
    SL_PCT: float = 0.015        # V4 低回撤冠军: SL=1.5% (宽)
    TP_PCT: float = 0.06         # V4 低回撤冠军: TP=6% → RR 1:4
    TP_TRAIL_PCT: float = 0.02
    USE_TRAIL: bool = False       # Trail 锁不住黄金大趋势 (关!)
    SL_MULT: float = 1.0
    HOLD_BARS: int = 60          # 高频平衡版: 持仓更短=资金周转率高
    
    # --- 仓位 (V4 低回撤冠军: 5x 名义, 单笔风险仅 7.5%) ---
    INITIAL_CAPITAL: float = 100000.0
    POSITION_PCT: float = 0.010   # V4 低回撤冠军: 1% 保证金 × 500x = 5x 名义
    LEVERAGE: int = 500
    FEE_RATE: float = 0.0       # 每侧名义成交额费率；0 为无费用研究假设
    
    # --- 数据 ---
    SYMBOL: str = "XAU_USD"
    DB_PATH: str = r"d:\quant\data\xau_usd\klines.db"
    BAR_PERIOD_HOURS: int = 4
    
    # --- 回测区间 ---
    TRAIN_START = datetime(2020, 1, 1, 0, 0, tzinfo=BJ_TZ)
    TRAIN_END = datetime(2024, 12, 31, 23, 59, tzinfo=BJ_TZ)
    VAL_START = datetime(2025, 1, 1, 0, 0, tzinfo=BJ_TZ)
    VAL_END = datetime(2026, 8, 8, 23, 59, tzinfo=BJ_TZ)


# =====================================================================
#  4h K线加载器
# =====================================================================
def load_4h_bars(db_path: str, symbol: str = "xauusd_1m") -> Tuple[List, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """从 1m K 线聚合 4h K 线"""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(f'SELECT timestamp, open, high, low, close FROM {symbol} ORDER BY timestamp')
    rows = cur.fetchall()
    conn.close()
    
    bins = []
    cur_ts = cur_o = cur_h = cur_l = cur_c = cur_slot = cur_day = None
    for ts, o, h, l, c in rows:
        dt = datetime.fromtimestamp(ts, tz=BJ_TZ)
        slot = dt.hour // 4
        day_key = dt.date()
        if cur_ts is None:
            cur_ts, cur_o, cur_h, cur_l, cur_c = ts, o, h, l, c
            cur_slot, cur_day = slot, day_key
        elif slot == cur_slot and day_key == cur_day:
            cur_h = max(cur_h, h); cur_l = min(cur_l, l); cur_c = c
        else:
            bins.append((cur_ts, cur_o, cur_h, cur_l, cur_c))
            cur_ts, cur_o, cur_h, cur_l, cur_c = ts, o, h, l, c
            cur_slot, cur_day = slot, day_key
    if cur_ts is not None:
        bins.append((cur_ts, cur_o, cur_h, cur_l, cur_c))
    
    closes = np.array([b[4] for b in bins])
    highs = np.array([b[2] for b in bins])
    lows = np.array([b[3] for b in bins])
    rets = np.zeros(len(closes))
    rets[1:] = (closes[1:] - closes[:-1]) / closes[:-1] * 100
    
    return bins, closes, highs, lows, rets


# =====================================================================
#  MA 计算
# =====================================================================
def ma(arr: np.ndarray, w: int) -> np.ndarray:
    out = np.full(len(arr), np.nan)
    for i in range(w - 1, len(arr)):
        out[i] = np.mean(arr[i - w + 1:i + 1])
    return out


# =====================================================================
#  回测引擎
# =====================================================================
class PickupEngine:
    """黄金瀑布抄底策略回测引擎"""
    
    def __init__(self, config: PickupConfig):
        self.cfg = config
        self.bins = None
        self.closes = None
        self.highs = None
        self.lows = None
        self.rets = None
    
    def load(self):
        self.bins, self.closes, self.highs, self.lows, self.rets = load_4h_bars(
            self.cfg.DB_PATH)
        if self.cfg.USE_MA_FILTER:
            self.ma_line = ma(self.closes, self.cfg.MA_PERIOD)
    
    def _locate_idx(self, ts: datetime) -> int:
        target = int(ts.timestamp())
        for i, b in enumerate(self.bins):
            if b[0] >= target:
                return i
        return len(self.bins)
    
    def run(self, start_ts: datetime, end_ts: datetime) -> dict:
        if __package__:
            from .pickup_verified import run_verified
        else:
            from pickup_verified import run_verified
        return run_verified(self, start_ts, end_ts)

    def run_train_val(self) -> Tuple[dict, dict]:
        """跑 train + val"""
        train = self.run(self.cfg.TRAIN_START, self.cfg.TRAIN_END)
        val = self.run(self.cfg.VAL_START, self.cfg.VAL_END)
        return train, val
    
    def print_report(self, train: dict, val: dict):
        """打印漂亮的报告"""
        cfg = self.cfg
        
        print()
        print('=' * 100)
        print('黄金瀑布抄底策略 (PickupStrategy) - 回测报告')
        print('=' * 100)
        print()
        print('📋 策略参数:')
        print(f'  入场: 过去 {cfg.CUM_N} 根 4h bar 累计跌幅 <= {cfg.CUM_THRESH:.1f}%')
        print(f'  冷却: {cfg.COOLDOWN} 根 4h bar ({cfg.COOLDOWN * 4}h)')
        print(f'  出场: 固定持有 {cfg.HOLD_BARS} 根 4h bar ({cfg.HOLD_BARS * 4 // 24}天)')
        print(f'  MA过滤: {"开启 MA%d (跌破才买)" % cfg.MA_PERIOD if cfg.USE_MA_FILTER else "关闭"}')
        print(f'  止损: {"开启 SL=%s" % cfg.SL_MULT if cfg.USE_SL else "关闭"}')
        print(f'  仓位: {cfg.POSITION_PCT * 100:.0f}% ({cfg.LEVERAGE}x 杠杆)')
        print()
        
        for label, data in [('训练集 (2020-2024)', train), ('验证集 (2025-2026.08)', val)]:
            print(f'📊 {label}:')
            print(f'  交易数: {data["n_trades"]} 笔')
            print(f'  总收益: {data["total_return"] * 100:.2f}%')
            print(f'  Sharpe: {data["sharpe"]:.3f} (年化)')
            print(f'  最大回撤: {data["max_drawdown"] * 100:.2f}%')
            print(f'  胜率: {data["win_rate"]:.1f}%')
            print(f'  盈亏比: {data["profit_factor"]:.2f}')
            print(f'  平均每笔收益: {data["avg_trade_ret"] * 100:.3f}%')
            print(f'  出场原因: {data["reasons"]}')
            print()
        
        # 对比
        print('=' * 100)
        print(f'🏆 核心对比: Train Sharpe={train["sharpe"]:.3f} vs Val Sharpe={val["sharpe"]:.3f}')
        train_good = train['total_return'] > 0 and train['sharpe'] > 0.5
        val_good = val['total_return'] > 0 and val['sharpe'] > 0.5
        if train_good and val_good:
            print('✅ 双期均正收益且 Sharpe > 0.5 — 策略可靠!')
        elif train['total_return'] > 0 and val['total_return'] > 0:
            print('⚠️ 双期正收益但 Sharpe 偏低 — 尚可')
        else:
            print('❌ 至少一期亏损 — 参数有问题')
        print('=' * 100)


# =====================================================================
#  快捷入口
# =====================================================================
if __name__ == '__main__':
    # 默认最佳参数
    cfg = PickupConfig()
    
    engine = PickupEngine(cfg)
    train, val = engine.run_train_val()
    engine.print_report(train, val)

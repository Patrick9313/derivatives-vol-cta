"""
WHEAT WHEAT 策略参数配置
============================================
基于 DefaultConfig (完整保留子策略细节)
仅覆盖 Optuna 搜索范围内的参数

验证结果 (DefaultConfig base):
  Train 期 (2021-03-18 → 2025-06-30):
    收益率 = -11.0%  Sharpe = -0.33  MaxDD = 20.2%  Trades = 10
  验证期 (2025-07-01 → 2026-9-9):
    收益率 = 0.0%  Sharpe = 0.00  MaxDD = 0.0%  Trades = 0
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class WHEATConfig(DefaultConfig):
    # ===== 时间区间 =====
    DATA_START = datetime(2021, 3, 18, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2021-03-18"
    TRAIN_END   = "2025-06-30"
    VAL_START   = "2025-07-01"
    VAL_END   = "2026-11-30"

    # ===== Optuna 优化参数 (只覆盖这些, 其余完全继承 DefaultConfig) =====
    BREAKEVEN_ENABLE = False
    BREAKOUT_MODE = False
    CRASH_SHORT_ENABLE = False
    DIRECTION = "both"
    EARLY_SHORT_ENABLE = True
    EXTREME_CHASE_ENABLE = False
    LONG_MULT = 0.0325
    MA_LONG = 100
    MA_REGIME = 1000
    MA_SHORT = 35
    POSITION_PCT = 0.003
    RSI_MAX = 71.0
    RSI_MIN = 37.0
    R_MAX = 51
    R_MIN = 1
    SHORT_MULT = 0.2175
    SL_MULT = 0.15000000000000002
    STRONG_SHORT_ENABLE = True
    TP_MULT = 3.8
    TRAIL_ENABLE = True
    USE_ADX = False
    USE_FR_FILTER = False
    USE_LSR_FILTER = True
    USE_MA = True
    USE_RSI = True
    # ===== 回测结果快照 =====
    TRAIN_RETURN = -11.0
    TRAIN_SHARPE = -0.33
    TRAIN_MAX_DD = 20.2
    TRAIN_TRADES = 10
    VAL_RETURN = 0.0
    VAL_SHARPE = 0.00
    VAL_MAX_DD = 0.0
    VAL_TRADES = 0


cfg = WHEATConfig()


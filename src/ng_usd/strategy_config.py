"""
NG NG 策略参数配置
============================================
基于 DefaultConfig (完整保留子策略细节)
仅覆盖 Optuna 搜索范围内的参数

验证结果 (DefaultConfig base):
  Train 期 (2021-03-17 → 2025-06-30):
    收益率 = 0.0%  Sharpe = 0.00  MaxDD = 0.0%  Trades = 0
  验证期 (2025-07-01 → 2026-9-9):
    收益率 = 0.0%  Sharpe = 0.00  MaxDD = 0.0%  Trades = 0
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class NGConfig(DefaultConfig):
    # ===== 时间区间 =====
    DATA_START = datetime(2021, 3, 17, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2021-03-17"
    TRAIN_END   = "2025-06-30"
    VAL_START   = "2025-07-01"
    VAL_END   = "2026-11-30"

    # ===== Optuna 优化参数 (只覆盖这些, 其余完全继承 DefaultConfig) =====
    BREAKEVEN_ENABLE = True
    BREAKOUT_MODE = True
    CRASH_SHORT_ENABLE = False
    DIRECTION = "long"
    EARLY_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = True
    LONG_MULT = 0.135
    POSITION_PCT = 0.004
    RSI_MAX = 76.0
    RSI_MIN = 31.0
    R_MAX = 7480
    R_MIN = 440
    SHORT_MULT = 0.47750000000000004
    SL_MULT = 0.15000000000000002
    STRONG_SHORT_ENABLE = False
    TP_MULT = 5.3
    TRAIL_ENABLE = True
    USE_ADX = False
    USE_FR_FILTER = True
    USE_LSR_FILTER = False
    USE_MA = False
    USE_RSI = True
    # ===== 回测结果快照 =====
    TRAIN_RETURN = 0.0
    TRAIN_SHARPE = 0.00
    TRAIN_MAX_DD = 0.0
    TRAIN_TRADES = 0
    VAL_RETURN = 0.0
    VAL_SHARPE = 0.00
    VAL_MAX_DD = 0.0
    VAL_TRADES = 0


cfg = NGConfig()


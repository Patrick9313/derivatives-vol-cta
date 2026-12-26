"""
XTI XTI 策略参数配置
============================================
基于 DefaultConfig (完整保留子策略细节)
仅覆盖 Optuna 搜索范围内的参数

验证结果 (DefaultConfig base):
  Train 期 (2023-9-13 → 2026-01-31):
    收益率 = -11.7%  Sharpe = -0.69  MaxDD = 12.5%  Trades = 7
  验证期 (2026-02-01 → 2026-9-9):
    收益率 = 13.1%  Sharpe = 0.65  MaxDD = 26.2%  Trades = 10
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class XTIConfig(DefaultConfig):
    # ===== 时间区间 =====
    DATA_START = datetime(2023, 9, 13, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2023-9-13"
    TRAIN_END   = "2026-01-31"
    VAL_START   = "2026-02-01"
    VAL_END   = "2026-11-30"

    # ===== Optuna 优化参数 (只覆盖这些, 其余完全继承 DefaultConfig) =====
    BREAKEVEN_ENABLE = False
    BREAKOUT_MODE = False
    CRASH_SHORT_ENABLE = False
    DIRECTION = "both"
    EARLY_SHORT_ENABLE = True
    EXTREME_CHASE_ENABLE = False
    LONG_MULT = 0.055
    MA_LONG = 350
    MA_REGIME = 3500
    MA_SHORT = 11
    POSITION_PCT = 0.003
    RSI_MAX = 79.0
    RSI_MIN = 34.0
    R_MAX = 112
    R_MIN = 7
    SHORT_MULT = 0.31
    SL_MULT = 0.19
    STRONG_SHORT_ENABLE = True
    TP_MULT = 2.8
    TRAIL_ENABLE = True
    USE_ADX = False
    USE_FR_FILTER = False
    USE_LSR_FILTER = True
    USE_MA = True
    USE_RSI = True
    # ===== 回测结果快照 =====
    TRAIN_RETURN = -11.7
    TRAIN_SHARPE = -0.69
    TRAIN_MAX_DD = 12.5
    TRAIN_TRADES = 7
    VAL_RETURN = 13.1
    VAL_SHARPE = 0.65
    VAL_MAX_DD = 26.2
    VAL_TRADES = 10


cfg = XTIConfig()


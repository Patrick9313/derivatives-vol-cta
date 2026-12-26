"""
XPT (XPT_USD) 策略配置 — Gate TradFi 500x
========================================
Regime: TRENDING_WEAK
DefaultConfig 基类 + 参数覆盖 (Optuna 22 trials, 蒙特卡洛 p=1.000)
Train (2023-9-13 → 2026-01-31): Ret=-59.9% S=-0.60 DD=72.7% N=8
Val   (2026-02-01 → 2026-9-9): Ret=4.3% S=-0.05 DD=49.6% N=4
MC Robust: False (p=1.000, sharpe_real=-1.62)
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class XPTConfig(DefaultConfig):
    DATA_START = datetime(2023, 9, 13, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2023-9-13"; TRAIN_END = "2026-01-31"
    VAL_START   = "2026-02-01"; VAL_END   = "2026-11-30"

    # ===== 优化参数 (TRENDING_WEAK) =====
    ADX_THRESHOLD = 39.82377618478566
    BREAKEVEN_ENABLE = True
    BREAKOUT_MODE = True
    CRASH_SHORT_ENABLE = True
    DIRECTION = "both"
    EARLY_SHORT_ENABLE = True
    EXTREME_CHASE_ENABLE = False
    LEVERAGE = 500
    LONG_MULT = 0.19764633521227667
    MA_LONG = 222
    MA_SHORT = 89
    POSITION_PCT = 0.015
    RSI_WINDOW = 100
    R_MAX = 2398.5990354282644
    R_MIN = 248
    SHORT_MULT = 0.11835548773474128
    SL_MULT = 0.11488954713917755
    STRONG_SHORT_ENABLE = True
    TP_MULT = 7.853933481729088
    TRAIL_ENABLE = True
    USE_ADX = True
    USE_FR_FILTER = False
    USE_LSR_FILTER = False
    USE_MA = True
    USE_RSI = False
    # ===== 回测快照 =====
    TRAIN_RETURN = -59.9
    TRAIN_SHARPE = -0.60
    TRAIN_MAX_DD = 72.7
    TRAIN_TRADES = 8
    VAL_RETURN = 4.3
    VAL_SHARPE = -0.05
    VAL_MAX_DD = 49.6
    VAL_TRADES = 4


cfg = XPTConfig()


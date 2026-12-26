"""
XAG (XAG_USD) 策略配置 — Gate TradFi 500x
========================================
Regime: TRENDING
DefaultConfig 基类 + 参数覆盖 (Optuna 20 trials, 蒙特卡洛 p=1.000)
Train (2023-9-13 → 2026-01-31): Ret=0.0% S=0.00 DD=0.0% N=0
Val   (2026-02-01 → 2026-9-9): Ret=0.0% S=0.00 DD=0.0% N=0
MC Robust: False (p=1.000, sharpe_real=0.00)
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class XAGConfig(DefaultConfig):
    DATA_START = datetime(2023, 9, 13, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2023-9-13"; TRAIN_END = "2026-01-31"
    VAL_START   = "2026-02-01"; VAL_END   = "2026-11-30"

    # ===== 优化参数 (TRENDING) =====
    ADX_THRESHOLD = 34.17779342083569
    BREAKEVEN_ENABLE = False
    BREAKOUT_MODE = True
    CRASH_SHORT_ENABLE = False
    DIRECTION = "both"
    EARLY_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = True
    LEVERAGE = 500
    LONG_MULT = 0.12020838819909643
    MA_LONG = 200
    MA_SHORT = 50
    POSITION_PCT = 0.015
    RSI_WINDOW = 100
    R_MAX = 3641.1180239307973
    R_MIN = 380
    SHORT_MULT = 0.1201975341512912
    SL_MULT = 0.40977390378506573
    STRONG_SHORT_ENABLE = False
    TP_MULT = 3.197227148346058
    TRAIL_ENABLE = False
    USE_ADX = True
    USE_FR_FILTER = False
    USE_LSR_FILTER = False
    USE_MA = False
    USE_RSI = False
    # ===== 回测快照 =====
    TRAIN_RETURN = 0.0
    TRAIN_SHARPE = 0.00
    TRAIN_MAX_DD = 0.0
    TRAIN_TRADES = 0
    VAL_RETURN = 0.0
    VAL_SHARPE = 0.00
    VAL_MAX_DD = 0.0
    VAL_TRADES = 0


cfg = XAGConfig()


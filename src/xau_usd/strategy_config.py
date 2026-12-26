"""
XAU (XAU_USD) 策略配置 — Gate TradFi 500x
========================================
Regime: TRENDING
DefaultConfig 基类 + 参数覆盖 (Optuna 21 trials, 蒙特卡洛 p=1.000)
Train (2023-9-13 → 2026-01-31): Ret=0.0% S=0.00 DD=0.0% N=0
Val   (2026-02-01 → 2026-9-9): Ret=35.0% S=1.03 DD=27.4% N=3
MC Robust: False (p=1.000, sharpe_real=-1.64)
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class XAUConfig(DefaultConfig):
    DATA_START = datetime(2023, 9, 13, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2023-9-13"; TRAIN_END = "2026-01-31"
    VAL_START   = "2026-02-01"; VAL_END   = "2026-11-30"

    # ===== 优化参数 (TRENDING) =====
    ADX_THRESHOLD = 28.981041298577356
    BREAKEVEN_ENABLE = True
    BREAKOUT_MODE = True
    CRASH_SHORT_ENABLE = True
    DIRECTION = "long"
    EARLY_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = False
    LEVERAGE = 500
    LONG_MULT = 0.13901596589706222
    MA_LONG = 286
    MA_SHORT = 43
    POSITION_PCT = 0.015
    RSI_WINDOW = 100
    R_MAX = 5781.793225832718
    R_MIN = 412
    SHORT_MULT = 0.0
    SL_MULT = 0.11904492100058686
    STRONG_SHORT_ENABLE = True
    TP_MULT = 2.16486432119787
    TRAIL_ENABLE = True
    USE_ADX = True
    USE_FR_FILTER = False
    USE_LSR_FILTER = False
    USE_MA = True
    USE_RSI = False
    # ===== 回测快照 =====
    TRAIN_RETURN = 0.0
    TRAIN_SHARPE = 0.00
    TRAIN_MAX_DD = 0.0
    TRAIN_TRADES = 0
    VAL_RETURN = 35.0
    VAL_SHARPE = 1.03
    VAL_MAX_DD = 27.4
    VAL_TRADES = 3


cfg = XAUConfig()


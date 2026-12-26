"""
NAS100 (NAS100_USD) 策略配置 — Gate TradFi 500x
========================================
Regime: TRENDING
DefaultConfig 基类 + 参数覆盖 (Optuna 20 trials, 蒙特卡洛 p=1.000)
Train (2023-9-13 → 2026-01-31): Ret=98.7% S=0.66 DD=42.1% N=13
Val   (2026-02-01 → 2026-9-9): Ret=218.7% S=2.06 DD=42.2% N=13
MC Robust: False (p=1.000, sharpe_real=-0.94)
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class NAS100Config(DefaultConfig):
    DATA_START = datetime(2023, 9, 13, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2023-9-13"; TRAIN_END = "2026-01-31"
    VAL_START   = "2026-02-01"; VAL_END   = "2026-11-30"

    # ===== 优化参数 (TRENDING) =====
    ADX_THRESHOLD = 25.0
    BREAKEVEN_ENABLE = False
    BREAKOUT_MODE = True
    CRASH_SHORT_ENABLE = True
    DIRECTION = "long"
    EARLY_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = False
    LEVERAGE = 500
    LONG_MULT = 0.4687683445471618
    MA_LONG = 101
    MA_SHORT = 88
    POSITION_PCT = 0.015
    RSI_WINDOW = 100
    R_MAX = 4367.054388203741
    R_MIN = 435
    SHORT_MULT = 0.0
    SL_MULT = 0.30403032973138056
    STRONG_SHORT_ENABLE = True
    TP_MULT = 3.727861808110758
    TRAIL_ENABLE = False
    USE_ADX = False
    USE_FR_FILTER = False
    USE_LSR_FILTER = False
    USE_MA = True
    USE_RSI = False
    # ===== 回测快照 =====
    TRAIN_RETURN = 98.7
    TRAIN_SHARPE = 0.66
    TRAIN_MAX_DD = 42.1
    TRAIN_TRADES = 13
    VAL_RETURN = 218.7
    VAL_SHARPE = 2.06
    VAL_MAX_DD = 42.2
    VAL_TRADES = 13


cfg = NAS100Config()


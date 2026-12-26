"""
UK100 (UK100_USD) 策略配置 — Gate TradFi 500x
========================================
Regime: TRENDING_WEAK
DefaultConfig 基类 + 参数覆盖 (Optuna 21 trials, 蒙特卡洛 p=1.000)
Train (2023-9-11 → 2026-01-31): Ret=192.0% S=0.96 DD=51.8% N=17
Val   (2026-02-01 → 2026-9-9): Ret=111.3% S=1.57 DD=29.3% N=5
MC Robust: False (p=1.000, sharpe_real=-1.96)
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class UK100Config(DefaultConfig):
    DATA_START = datetime(2023, 9, 11, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2023-9-11"; TRAIN_END = "2026-01-31"
    VAL_START   = "2026-02-01"; VAL_END   = "2026-11-30"

    # ===== 优化参数 (TRENDING_WEAK) =====
    ADX_THRESHOLD = 25.0
    BREAKEVEN_ENABLE = False
    BREAKOUT_MODE = True
    CRASH_SHORT_ENABLE = False
    DIRECTION = "both"
    EARLY_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = True
    LEVERAGE = 500
    LONG_MULT = 0.13049695931556807
    MA_LONG = 106
    MA_SHORT = 74
    POSITION_PCT = 0.015
    RSI_WINDOW = 100
    R_MAX = 275.9240310798631
    R_MIN = 114
    SHORT_MULT = 0.15205424943991533
    SL_MULT = 0.528979539480675
    STRONG_SHORT_ENABLE = False
    TP_MULT = 6.352206968624538
    TRAIL_ENABLE = False
    USE_ADX = False
    USE_FR_FILTER = False
    USE_LSR_FILTER = True
    USE_MA = True
    USE_RSI = False
    # ===== 回测快照 =====
    TRAIN_RETURN = 192.0
    TRAIN_SHARPE = 0.96
    TRAIN_MAX_DD = 51.8
    TRAIN_TRADES = 17
    VAL_RETURN = 111.3
    VAL_SHARPE = 1.57
    VAL_MAX_DD = 29.3
    VAL_TRADES = 5


cfg = UK100Config()


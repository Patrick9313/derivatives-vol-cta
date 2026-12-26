"""
HK50 (HK50_USD) 策略配置 — Gate TradFi 500x
========================================
Regime: TRENDING
DefaultConfig 基类 + 参数覆盖 (Optuna 23 trials, 蒙特卡洛 p=1.000)
Train (2022-12-22 → 2025-12-31): Ret=455.5% S=0.98 DD=77.3% N=48
Val   (2026-01-01 → 2026-9-9): Ret=16.4% S=0.62 DD=44.9% N=11
MC Robust: False (p=1.000, sharpe_real=0.9)
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class HK50Config(DefaultConfig):
    DATA_START = datetime(2022, 12, 22, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2022-12-22"; TRAIN_END = "2025-12-31"
    VAL_START   = "2026-01-01"; VAL_END   = "2026-11-30"

    # ===== 优化参数 (TRENDING) =====
    ADX_THRESHOLD = 33.59213106706102
    BREAKEVEN_ENABLE = False
    BREAKOUT_MODE = True
    CRASH_SHORT_ENABLE = True
    DIRECTION = "both"
    EARLY_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = False
    LEVERAGE = 500
    LONG_MULT = 0.21183752431866068
    MA_LONG = 190
    MA_SHORT = 100
    POSITION_PCT = 0.015
    RSI_WINDOW = 125
    R_MAX = 2257.090737378263
    R_MIN = 193
    SHORT_MULT = 0.1182154695149174
    SL_MULT = 0.4838412785666559
    STRONG_SHORT_ENABLE = True
    TP_MULT = 2.101152961694366
    TRAIL_ENABLE = False
    USE_ADX = True
    USE_FR_FILTER = True
    USE_LSR_FILTER = True
    USE_MA = True
    USE_RSI = True
    # ===== 回测快照 =====
    TRAIN_RETURN = 455.5
    TRAIN_SHARPE = 0.98
    TRAIN_MAX_DD = 77.3
    TRAIN_TRADES = 48
    VAL_RETURN = 16.4
    VAL_SHARPE = 0.62
    VAL_MAX_DD = 44.9
    VAL_TRADES = 11


cfg = HK50Config()


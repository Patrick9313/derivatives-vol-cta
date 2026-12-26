"""
US30 策略配置 — Gate TradFi CFD 500x
====================================
DefaultConfig 基类 + 19 个参数覆盖 (500x 环境验证)
Train (2023-9-13 → 2026-01-31): Ret=137.1% S=0.76 DD=73.2% N=70
Val   (2026-02-01 → 2026-9-9): Ret=221.5% S=2.15 DD=31.5% N=11
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class US30Config(DefaultConfig):
    DATA_START = datetime(2023, 9, 13, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2023-9-13"; TRAIN_END = "2026-01-31"
    VAL_START   = "2026-02-01"; VAL_END   = "2026-11-30"

    # ===== 覆盖参数 =====
    BREAKEVEN_ENABLE = False
    BREAKOUT_MODE = True
    CRASH_SHORT_ENABLE = True
    DIRECTION = "both"
    EARLY_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = True
    LONG_MULT = 0.155
    R_MAX = 4760
    R_MIN = 280
    SHORT_MULT = 0.10250000000000001
    SL_MULT = 0.38
    STRONG_SHORT_ENABLE = True
    TP_MULT = 4.3
    TRAIL_ENABLE = False
    USE_ADX = False
    USE_FR_FILTER = True
    USE_LSR_FILTER = True
    USE_MA = False
    USE_RSI = False
    LEVERAGE = 500
    POSITION_PCT = 0.015
    # ===== 回测快照 =====
    TRAIN_RETURN = 137.1
    TRAIN_SHARPE = 0.76
    TRAIN_MAX_DD = 73.2
    TRAIN_TRADES = 70
    VAL_RETURN = 221.5
    VAL_SHARPE = 2.15
    VAL_MAX_DD = 31.5
    VAL_TRADES = 11


cfg = US30Config()


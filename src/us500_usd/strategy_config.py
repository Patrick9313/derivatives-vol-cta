"""
US500 策略配置 — Gate TradFi CFD 500x
====================================
DefaultConfig 基类 + 19 个参数覆盖 (500x 环境验证)
Train (2023-9-13 → 2026-01-31): Ret=586.9% S=1.30 DD=58.9% N=15
Val   (2026-02-01 → 2026-9-9): Ret=182.0% S=2.25 DD=35.2% N=9
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class US500Config(DefaultConfig):
    DATA_START = datetime(2023, 9, 13, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2023-9-13"; TRAIN_END = "2026-01-31"
    VAL_START   = "2026-02-01"; VAL_END   = "2026-11-30"

    # ===== 覆盖参数 =====
    BREAKEVEN_ENABLE = False
    BREAKOUT_MODE = True
    CRASH_SHORT_ENABLE = False
    DIRECTION = "both"
    EARLY_SHORT_ENABLE = True
    EXTREME_CHASE_ENABLE = False
    LONG_MULT = 0.1675
    R_MAX = 1551
    R_MIN = 141
    SHORT_MULT = 0.0525
    SL_MULT = 0.39
    STRONG_SHORT_ENABLE = True
    TP_MULT = 2.8
    TRAIL_ENABLE = True
    USE_ADX = False
    USE_FR_FILTER = False
    USE_LSR_FILTER = False
    USE_MA = False
    USE_RSI = False
    LEVERAGE = 500
    POSITION_PCT = 0.015
    # ===== 回测快照 =====
    TRAIN_RETURN = 586.9
    TRAIN_SHARPE = 1.30
    TRAIN_MAX_DD = 58.9
    TRAIN_TRADES = 15
    VAL_RETURN = 182.0
    VAL_SHARPE = 2.25
    VAL_MAX_DD = 35.2
    VAL_TRADES = 9


cfg = US500Config()


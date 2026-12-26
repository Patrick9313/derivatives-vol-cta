"""
JPN225 (JPN225_USD) 策略配置 — Gate TradFi 500x
========================================
Regime: TRENDING
DefaultConfig 基类 + 参数覆盖 (Optuna 21 trials, 蒙特卡洛 p=1.000)
Train (2023-9-12 → 2026-01-31): Ret=55.4% S=0.54 DD=67.7% N=27
Val   (2026-02-01 → 2026-9-9): Ret=213.5% S=2.41 DD=36.8% N=17
MC Robust: False (p=1.000, sharpe_real=0.98)
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))


class JPN225Config(DefaultConfig):
    DATA_START = datetime(2023, 9, 12, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2023-9-12"; TRAIN_END = "2026-01-31"
    VAL_START   = "2026-02-01"; VAL_END   = "2026-11-30"

    # ===== 优化参数 (TRENDING) =====
    ADX_THRESHOLD = 25.0
    BREAKEVEN_ENABLE = True
    BREAKOUT_MODE = True
    CRASH_SHORT_ENABLE = True
    DIRECTION = "long"
    EARLY_SHORT_ENABLE = True
    EXTREME_CHASE_ENABLE = False
    LEVERAGE = 500
    LONG_MULT = 0.05371812161077168
    MA_LONG = 213
    MA_SHORT = 98
    POSITION_PCT = 0.015
    RSI_WINDOW = 90
    R_MAX = 1118.753459306996
    R_MIN = 431
    SHORT_MULT = 0.0
    SL_MULT = 0.40906103426437385
    STRONG_SHORT_ENABLE = True
    TP_MULT = 7.782694521240081
    TRAIL_ENABLE = False
    USE_ADX = False
    USE_FR_FILTER = True
    USE_LSR_FILTER = False
    USE_MA = True
    USE_RSI = True
    # ===== 回测快照 =====
    TRAIN_RETURN = 55.4
    TRAIN_SHARPE = 0.54
    TRAIN_MAX_DD = 67.7
    TRAIN_TRADES = 27
    VAL_RETURN = 213.5
    VAL_SHARPE = 2.41
    VAL_MAX_DD = 36.8
    VAL_TRADES = 17


cfg = JPN225Config()


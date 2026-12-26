# Auto-generated: US30 (from v6)

from core.backtest import DefaultConfig

class Config(DefaultConfig):
    LEVERAGE = 500
    POSITION_PCT = 0.008001
    BREAKOUT_MODE = True
    DIRECTION = "long"
    LONG_MULT = 0.385810
    SHORT_MULT = 0.000000
    R_MIN = 191
    R_MAX = 2511.8
    ENTRY_INTERVAL = 28800
    SL_MULT = 0.254392
    TP_MULT = 3.332882
    TRAIL_ENABLE = False
    BREAKEVEN_ENABLE = True
    BREAKEVEN_TRIGGER_R = 0.687074
    BREAKEVEN_OFFSET = 0.004174
    USE_ADX = False
    USE_RSI = False
    USE_MA = True
    CRASH_SHORT_ENABLE = False
    STRONG_SHORT_ENABLE = False
    EARLY_SHORT_ENABLE = True
    EXTREME_CHASE_ENABLE = False

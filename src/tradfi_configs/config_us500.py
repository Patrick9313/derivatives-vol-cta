# Auto-generated: US500 (from v6)

from core.backtest import DefaultConfig

class Config(DefaultConfig):
    LEVERAGE = 500
    POSITION_PCT = 0.013532
    BREAKOUT_MODE = True
    DIRECTION = "long"
    LONG_MULT = 0.405146
    SHORT_MULT = 0.000000
    R_MIN = 110
    R_MAX = 1603.1
    ENTRY_INTERVAL = 14400
    SL_MULT = 0.230175
    TP_MULT = 4.817291
    TRAIL_ENABLE = False
    BREAKEVEN_ENABLE = True
    BREAKEVEN_TRIGGER_R = 0.581867
    BREAKEVEN_OFFSET = 0.009094
    USE_ADX = False
    USE_RSI = False
    USE_MA = True
    CRASH_SHORT_ENABLE = True
    STRONG_SHORT_ENABLE = False
    EARLY_SHORT_ENABLE = True
    EXTREME_CHASE_ENABLE = True

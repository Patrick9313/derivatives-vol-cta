"""
TradFi Strategy: UK100 (GUI-EXACT Optuna v3)
Train/Val dates verified with backtest_gui.py code path.
"""
import sys
sys.path.insert(0, ".")
from core.backtest import DefaultConfig


class UK100Config(DefaultConfig):
    """Optuna-tuned config for UK100."""

    # === Core ===
    LEVERAGE = 500
    POSITION_PCT = 0.013909
    BREAKOUT_MODE = True
    DIRECTION = "long"

    # === Entry ===
    LONG_MULT = 0.202658
    SHORT_MULT = 0.400000
    R_MIN = 151
    R_MAX = 1967.38
    ENTRY_INTERVAL = 3600

    # === SL/TP ===
    SL_MULT = 0.271505
    TP_MULT = 1.474823

    # === Trail/Breakeven ===
    TRAIL_ENABLE = False
    BREAKEVEN_ENABLE = True
    BREAKEVEN_TRIGGER_R = 0.582943
    BREAKEVEN_OFFSET = 0.001596

    # === Filters ===
    USE_ADX = False
    USE_RSI = False
    USE_MA = True

    # === Breakout Features ===
    CRASH_SHORT_ENABLE = True
    STRONG_SHORT_ENABLE = False
    EARLY_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = True

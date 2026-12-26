"""
TradFi Strategy: XBR (GUI-EXACT Optuna v3)
Train/Val dates verified with backtest_gui.py code path.
"""
import sys
sys.path.insert(0, ".")
from core.backtest import DefaultConfig


class XBRConfig(DefaultConfig):
    """Optuna-tuned config for XBR."""

    # === Core ===
    LEVERAGE = 500
    POSITION_PCT = 0.008866
    BREAKOUT_MODE = True
    DIRECTION = "both"

    # === Entry ===
    LONG_MULT = 0.392901
    SHORT_MULT = 0.447095
    R_MIN = 3
    R_MAX = 11.35
    ENTRY_INTERVAL = 14400

    # === SL/TP ===
    SL_MULT = 0.326038
    TP_MULT = 2.552347

    # === Trail/Breakeven ===
    TRAIL_ENABLE = False
    BREAKEVEN_ENABLE = False

    # === Filters ===
    USE_ADX = False
    USE_RSI = False
    USE_MA = False

    # === Breakout Features ===
    CRASH_SHORT_ENABLE = False
    STRONG_SHORT_ENABLE = True
    EARLY_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = False

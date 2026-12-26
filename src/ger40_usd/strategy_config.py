"""
GER40_USD 策略配置 — v8 均值回归 (ETH风格)
================================================
来源: v71 grid scan, 唯一双期正收益品种

参数:  ETH 风格均值回归 (胜率高, 小止盈, 紧止损)
      BREAKOUT=False (挂单入场)
      ENTRY=14400 (4h)
      LONG=0.10, SHORT=0.25 (不对称)
      R_MIN=70, SL=0.15, TP=1.0

Train (2023-09-11 → 2026-01-31): +78.3% DD=37.8% N=163
Val   (2026-02-01 → 2026-09-09): +20.3% DD=21.9% N=59 Sharpe=0.75
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))

class GER40_USDConfig(DefaultConfig):
    # ==================== 元数据 ====================
    STRATEGY_VERSION = "v8_mean_reversion"
    STRATEGY_NAME = "GER40 均值回归 (ETH风格)"
    STRATEGY_DESC = "BREAK=False + 双向挂单 + RSI过滤 | 500x | 1.5%仓位"

    # ==================== 时间区间 ====================
    DATA_START = datetime(2023, 9, 11, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)
    TRAIN_START = "2023-09-11"
    TRAIN_END   = "2026-01-31"
    VAL_START   = "2026-02-01"
    VAL_END     = "2026-11-30"
    
    TRAIN_TRADES = 163
    TRAIN_RETURN = 78.3
    TRAIN_MAX_DD = 37.8
    
    VAL_TRADES = 59
    VAL_RETURN = 20.3
    VAL_MAX_DD = 21.9
    VAL_SHARPE = 0.75
    
    # ==================== 核心参数 ====================
    LEVERAGE = 500
    POSITION_PCT = 0.015
    
    # 均值回归模式
    BREAKOUT_MODE = False
    DIRECTION = "both"
    
    # R 阈值 (EUR 波动率小于 BTC)
    R_MIN = 70.0
    R_MAX = 700.0
    
    # MULT: ETH风格 — 多单贴价, 空单远离
    LONG_MULT = 0.10
    SHORT_MULT = 0.25
    
    # 入场间隔
    ENTRY_INTERVAL = 14400  # 4小时
    
    # 出场: 紧止损 + 小止盈 (ETH风格)
    SL_MULT = 0.15
    TP_MULT = 1.0
    
    # 过滤器
    USE_ADX = False
    ADX_MIN_THRESHOLD = 25.0
    USE_RSI = True
    RSI_WINDOW = 14
    USE_MA = False
    
    # 子策略
    CRASH_SHORT_ENABLE = False
    STRONG_SHORT_ENABLE = False
    EARLY_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = False
    USE_FR_FILTER = False
    USE_LSR_FILTER = False

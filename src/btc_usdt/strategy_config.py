"""
BTC_USDT 策略参数配置 v51+LSR (大户多空比过滤器)
→ v51: 高原微调基准版 (L=0.0225, S=0.025)
→ v51+LSR: 新增大户持仓多空比过滤 (最近172天回测有效):
           Ret -29.8% → +18.9% (+48.7%),  DD 34.7% → 15.2%,  Sharpe -0.90 → 1.14
           核心: 当 LSR(=top_long/top_short) > 1.10 时 → 禁止做空 (不跟大户反向)
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))

class BTC_USDTConfig(DefaultConfig):
    # ==================== 策略元数据 ====================
    STRATEGY_VERSION = "v51+LSR"
    STRATEGY_NAME = "BTC趋势策略 (v51+大户多空比过滤器)"
    STRATEGY_DESC = "突破跟踪 + LSR过滤 | 0.333%仓位 | 200x杠杆 | 三策略合计1%, 1:1:1分配"
    
    # 策略亮点
    STRATEGY_HIGHLIGHTS = [
        "📈 趋势跟踪, 捕捉大行情",
        "✅ 双周期正收益",
        "🎯 训练3517%, 验证138%",
        "💪 训练Sharpe 1.04, 验证Sharpe 1.29",
        "🛡 训练回撤从62.7%降至61.1%",
    ]
    
    # 训练集回测指标 (2020-01-01 ~ 2024-12-31)
    TRAIN_RETURN = 3517.3       # %
    TRAIN_MAX_DD = 61.1         # %
    TRAIN_SHARPE = 1.04
    TRAIN_TRADES = 555
    TRAIN_WIN_RATE = 14.3       # %

    # 验证集回测指标 (2025-01-01 ~ 2026-06-30)
    VAL_RETURN = 138.3          # %
    VAL_MAX_DD = 34.9           # %
    VAL_SHARPE = 1.29
    VAL_TRADES = 171
    VAL_WIN_RATE = 14.9         # %
    
    DATA_START = datetime(2020, 1, 1, 8, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)

    TRAIN_START = "2020-01-01"
    TRAIN_END   = "2024-12-31"
    VAL_START   = "2025-01-01"
    VAL_END   = "2026-11-30"

    # ===== 核心策略参数 (v51: LONG_MULT微调至高原内DD最小组) =====
    POSITION_PCT = 0.01
    R_MIN = 400.0
    R_MAX = 3000.0
    LONG_MULT = 0.0225     # v50=0.025 → 微调降0.0025, 做多入场稍宽松
    SHORT_MULT = 0.025     # 做空不变
    SL_MULT = 0.30         # 不变
    TP_MULT = 2.0          # 不变
    DIRECTION = "both"
    
    # ===== 关键: 启用趋势跟踪模式 =====
    BREAKOUT_MODE = True

    # ===== 所有过滤器关闭 (纯趋势) =====
    USE_RSI = False
    USE_SHORT_RSI = False
    USE_ADX = False
    USE_MA = False
    USE_FR_FILTER = False

    # ==================================================================
    #  🔥 大户持仓多空比 (LSR) 过滤器  (BTC 最近 172 天回测)
    #   Baseline: Ret=-29.8%  DD=34.7%  Sharpe=-0.90
    #   +LSR:    Ret=+18.9%  DD=15.2%  Sharpe=1.14
    #   原理: LSR(=大户多/大户空) >1.10 → 大户偏向做多, 此时做空=跟大户对着干 → 禁空
    #         LSRT <0.95 → 大户偏向做空, 此时做多=逆势 → 禁多 (BTC 这个阈值不生效)
    # ==================================================================
    USE_LSR_FILTER = True                    # LSR 过滤器总开关
    LSR_LONG_SKIP_BELOW  = 0.0              # lsr < 0 → 禁多 (BTC 不关)
    LSR_SHORT_SKIP_ABOVE = 1.10             # lsr > 1.10 → 禁空 (关键参数!)
    # --- 变化率过滤 (BTC 不需要, 水平阈值就够) ---
    LSR_DELTA_HOURS = 0                     # 0=不用
    LSR_DELTA_LONG_SKIP_BELOW = -100.0
    LSR_DELTA_SHORT_SKIP_ABOVE = 100.0

    # ===== 自适应全部关闭 =====
    AUTO_BREAKOUT_BEAR = False

    # ===== 特殊做空模式全部关闭 =====
    CRASH_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = False
    EARLY_SHORT_ENABLE = False
    STRONG_SHORT_ENABLE = False

    # ===== MA趋势过滤器关闭 =====
    MA_FILTER_ONLY_IN_TREND = False
    MA_SLOPE_LONG_FILTER = False
    SHORT_USE_TREND_FILTER = False

    # ===== 引擎参数 (继承DefaultConfig) =====
    INITIAL_CAPITAL = 100000
    LEVERAGE = 200
    MAKER_FEE = 0.0002
    TAKER_FEE = 0.00045
    ENTRY_INTERVAL = 14400  # 4小时
    CONTRACT_SIZE = 0.01
    MAX_POSITIONS = 1

    # ===== 保本止损 =====
    BREAKEVEN_ENABLE = True
    BREAKEVEN_TRIGGER_R = 0.50
    BREAKEVEN_OFFSET = 0.003   # 0.3% 保本偏移 (提升训练收益至4059%)
    BREAKEVEN_COOLDOWN_HOURS = 4
    
    # ===== 连亏熔断 =====
    CONSECUTIVE_SL_LIMIT = 0
    CONSECUTIVE_SL_COOLDOWN_HOURS = 0

cfg = BTC_USDTConfig()


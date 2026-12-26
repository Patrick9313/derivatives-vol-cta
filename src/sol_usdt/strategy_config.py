"""
SOL_USDT 策略参数配置 v81+LSR (大户多空比过滤器)
→ v81: 基准版 (不对称S=0.012, 做空挂单更近)
→ v81+LSR: 新增大户持仓多空比过滤 (最近172天回测有效):
           Ret -67.5% → -28.0% (+39.5%),  DD 68.3% → 56.6%,  Sharpe -1.90 → -0.32
           原理1: lsr(=大户多/大户空) <0.95 → 大户偏空, 做多=逆势 → 禁多
           原理2: 48小时内 Δlsr >0.05 → 大户正在快速建多仓 → 不要做空 (空单被挤爆)
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))

class SOL_USDTConfig(DefaultConfig):
    # ==================== 策略元数据 ====================
    STRATEGY_VERSION = "v81+LSR"
    STRATEGY_NAME = "SOL趋势策略 (v81+大户多空比过滤器)"
    STRATEGY_DESC = "趋势跟踪+LSR | 1%仓位 | 200x杠杆 | S=0.012不对称做空 + LSR过滤"

    # 策略亮点
    STRATEGY_HIGHLIGHTS = [
        "🎯 训练Sharpe=1.07 | 训练回撤64.9% | 收益2633%",
        "🛡 验证Sharpe=1.75 | 验证回撤38.6% | 收益425%",
        "✅ 不对称S/L=0.71x: 做空挂单更近, 提早抓暴跌回调",
        "📈 Score从1.79→1.87 (+4.3%) | 对称组低47%",
    ]

    # 训练集回测指标 (2021-01-01 ~ 2024-12-31, SOL 2020-11 上市后前 2 个月数据空洞严重)
    TRAIN_RETURN = 2633.0        # % (旧: 2020-01-01 口径, 待从 2021 重跑后更新)
    TRAIN_MAX_DD = 64.9          # %
    TRAIN_SHARPE = 1.07
    TRAIN_TRADES = 466
    TRAIN_WIN_RATE = 27.0        # %

    # 验证集回测指标 (2025-01-01 ~ 2026-06-30)
    VAL_RETURN = 424.6           # %
    VAL_MAX_DD = 38.6            # %
    VAL_SHARPE = 1.75
    VAL_TRADES = 265
    VAL_WIN_RATE = 28.3          # %

    DATA_START = datetime(2021, 1, 1, 0, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)

    TRAIN_START = "2021-01-01"
    TRAIN_END   = "2024-12-31"
    VAL_START   = "2025-01-01"
    VAL_END   = "2026-11-30"

    # ===== 核心策略参数 (v81 不对称做空优化) =====
    # S/L=0.012/0.017=0.71x: 做空挂单比做多更近, SOL特性=暴跌后更易被抓空
    POSITION_PCT = 0.01
    R_MIN = 1.5
    R_MAX = 20.0
    LONG_MULT = 0.017
    SHORT_MULT = 0.012
    SL_MULT = 0.204
    TP_MULT = 2.20
    DIRECTION = "both"

    # ===== 趋势跟踪模式 =====
    BREAKOUT_MODE = True

    # ===== 过滤器关闭 =====
    USE_RSI = False
    USE_SHORT_RSI = False
    USE_ADX = False
    USE_MA = False
    USE_FR_FILTER = False

    # ==================================================================
    #  🔥 大户持仓多空比 (LSR) 过滤器  (SOL 最近 172 天回测)
    #   Baseline: Ret=-67.5%  DD=68.3%  Sharpe=-1.90
    #   +LSR:    Ret=-28.0%  DD=56.6%  Sharpe=-0.32
    #   多PnL   : -22,879 → +3,316 (做多扭亏为盈!)
    #   空PnL   : -44,652 → -31,319 (少亏13k)
    # ==================================================================
    USE_LSR_FILTER = False
    LSR_LONG_SKIP_BELOW  = 0.95             # lsr < 0.95 → 禁多 (关键!)
    LSR_SHORT_SKIP_ABOVE = 1.0              # lsr > 1.0  → 极端时禁空
    # --- 变化率过滤 (SOL 需要! 捕捉大户加仓行为) ---
    LSR_DELTA_HOURS = 48                    # 48h 窗口
    LSR_DELTA_LONG_SKIP_BELOW = -100.0      # 不做多侧过滤
    LSR_DELTA_SHORT_SKIP_ABOVE = 0.05       # Δlsr > 0.05 → 大户在快速建多 → 禁空 (挤空风险)

    # ===== 其他模式关闭 =====
    AUTO_BREAKOUT_BEAR = False
    CRASH_SHORT_ENABLE = False
    EXTREME_CHASE_ENABLE = False
    EARLY_SHORT_ENABLE = False
    STRONG_SHORT_ENABLE = False
    MA_FILTER_ONLY_IN_TREND = False
    MA_SLOPE_LONG_FILTER = False
    SHORT_USE_TREND_FILTER = False
    SHORT_ONLY_BELOW_MA = False          # 所有MA组合全扫过, 最差-47%~-137%, 全开更差, 关闭
    SHORT_FILTER_MA_SHORT = 20           # (保留参数, 默认False不生效)
    SHORT_FILTER_MA_LONG = 60

    # ===== 引擎参数 =====
    INITIAL_CAPITAL = 100000
    LEVERAGE = 200
    MAKER_FEE = 0.0002
    TAKER_FEE = 0.00045
    ENTRY_INTERVAL = 14400
    CONTRACT_SIZE = 0.01
    MAX_POSITIONS = 1

    # ===== 保本止损 =====
    BREAKEVEN_ENABLE = True
    BREAKEVEN_TRIGGER_R = 0.50
    BREAKEVEN_OFFSET = 0.001
    BREAKEVEN_COOLDOWN_HOURS = 4

    # ===== 连亏熔断 =====
    CONSECUTIVE_SL_LIMIT = 5
    CONSECUTIVE_SL_COOLDOWN_HOURS = 24

    # ===== 动态仓位缩放 =====
    DD_DYNAMIC_POSITION_ENABLE = True
    DD_DYNAMIC_POSITION_THRESH = 0.10
    DD_DYNAMIC_POSITION_MIN_SCALE = 0.30

cfg = SOL_USDTConfig()


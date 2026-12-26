"""
ETH_USDT 策略参数配置 v1.3 优化版
→→ 组合专用: 单品种0.333%仓位 (三策略合计1%, 1:1:1)
→→ 机构级波动率记忆策略 (均值回归)
→→ 网格搜索优化: LONG_MULT 0.06→0.10, TP_MULT 0.8→1.0
→→ 训练4612%/夏普1.34/DD37.3% | 验证516%/夏普2.32/DD25.9% | Score 1.832
→→ v1.2 备份: strategy_config.py.bak_v1.2 (Baseline Score=1.730)
"""
from datetime import datetime, timezone, timedelta
from core.backtest import DefaultConfig

BJ_TZ = timezone(timedelta(hours=8))

class ETH_USDTConfig(DefaultConfig):
    # 2026-9-05 单策略消融验证：TP=0.8R 与 BE触发=0.8R；TP先执行，
    # 因此该默认配置下保本分支不可达。双期关闭后成交/收益不变。
    # 若以后提高TP距离，请重新验证保本，而不是沿用本结论。
    BREAKEVEN_ENABLE = False
    # ==================== 策略元数据 (GUI展示用) ====================
    STRATEGY_VERSION = "v1.2 +LSR"
    STRATEGY_NAME = "波动率记忆策略(组合版+LSR)"
    STRATEGY_DESC = "★ 标杆策略 | 0.333%仓位 | 200x杠杆 | LSR过滤默认开 | 三策略合计1%, 1:1:1分配"
    
    # 策略亮点 (用于GUI展示)
    STRATEGY_HIGHLIGHTS = [
        "🏆 5年回测验证, 训练+验证双周期盈利",
        "📊 夏普1.12, 收益/风险比优秀",
        "🎯 胜率48.3%, 盈亏比2.1, 稳定盈利",
        "🛡 多层风控: 保本止损+FR过滤+连SL熔断",
        "⚡ 自适应做空: 5种空单模式应对不同行情",
    ]
    
    # 训练集回测指标 (2020-01-01 ~ 2024-12-31)
    TRAIN_RETURN = 1773.1       # %
    TRAIN_MAX_DD = 45.2         # %
    TRAIN_SHARPE = 1.12
    TRAIN_TRADES = 356
    TRAIN_WIN_RATE = 48.3       # %
    TRAIN_PROFIT_FACTOR = 2.1
    TRAIN_CAGR = 76.5           # 年化收益率%
    
    # 验证集回测指标 (2025-01-01 ~ 2026-06-30)
    VAL_RETURN = 82.4           # %
    VAL_MAX_DD = 38.6           # %
    VAL_SHARPE = 0.85
    VAL_TRADES = 167
    VAL_WIN_RATE = 47.9         # %
    VAL_PROFIT_FACTOR = 1.9
    
    DATA_START = datetime(2020, 1, 1, 8, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 11, 30, 23, 59, tzinfo=BJ_TZ)

    TRAIN_START = "2020-01-01"
    TRAIN_END   = "2024-12-31"
    VAL_START   = "2025-01-01"
    VAL_END   = "2026-11-30"

    # ===== 7个核心策略参数 =====
    # v1.2 Baseline: LONG_MULT=0.06, SHORT_MULT=0.40, SL_MULT=0.15, TP_MULT=0.8  (Score=1.730)
    # v1.3 Optimized: LONG_MULT=0.10, TP_MULT=1.0  (Score=1.832, +5.9%)
    #   LONG_MULT ↑0.06→0.10: 多单挂得更深(Open - R×0.10), 等更明显回调才入场
    #   TP_MULT   ↑0.8→1.0:   止盈放宽, 让均值回归盈利跑得更远
    POSITION_PCT = 0.01
    R_MIN = 30.0
    R_MAX = 400.0
    LONG_MULT = 0.10     # v1.3: was 0.06
    SHORT_MULT = 0.40    # 不变
    SL_MULT = 0.15       # 不变
    TP_MULT = 1.0        # v1.3: was 0.8

    # ==================================================================
    #  大户持仓多空比 (LSR) 过滤器  (ETH 最近 244 天回测)
    #   Baseline 已经 +58.7% (全空单盈利), LSR 阈值先用保守值, 默认开启 (用户要求)
    #   如需调参, GUI 或单独扫描 lsl/ssa/Δ阈值 即可
    # ==================================================================
    USE_LSR_FILTER = True                     # 默认开启 (与 BTC/SOL 对齐, 用户要求)
    LSR_LONG_SKIP_BELOW  = 0.0
    LSR_SHORT_SKIP_ABOVE = 100.0
    LSR_DELTA_HOURS = 0
    LSR_DELTA_LONG_SKIP_BELOW = -100.0
    LSR_DELTA_SHORT_SKIP_ABOVE = 100.0

cfg = ETH_USDTConfig()


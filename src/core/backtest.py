"""
回测系统核心框架（通用）
- Bin: K线数据单元
- Trade: 单笔交易记录
- LimitOrder: 限价单
- DataRepository (单例): 多周期历史数据中心
- Strategy: 策略基类
- BacktestEngine: 回测引擎 (支持限价单 + 固定止损)
- VolatilityStrategy: 波动率记忆策略（通用模板）
"""

import math
import threading
import bisect
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Optional

from core.klines_db import KlineDB

BJ_TZ = timezone(timedelta(hours=8))


def closed_bar_index(bars, timestamp, period_seconds):
    """Index of the last fully closed bucket, including across missing buckets."""
    lo, hi = 0, len(bars)
    cutoff = timestamp - timestamp % period_seconds - period_seconds
    while lo < hi:
        mid = (lo + hi) // 2
        if bars[mid].timestamp <= cutoff:
            lo = mid + 1
        else:
            hi = mid
    return lo - 1

# 默认配置常量
R_WINDOW = 2880
R2_WINDOW = 4320
ENTRY_INTERVAL = 14400
RSI_WINDOW_DEFAULT = 100
ADX_WINDOW_DEFAULT = 14

# 默认策略配置（通用模板，默认值为ETH的最优参数）
class DefaultConfig:
    ENTRY_INTERVAL = 14400  # 开仓检查间隔(秒): 4h=14400, 2h=7200, 1h=3600
    BREAKOUT_MODE = False   # True=趋势跟踪(突破限价单), False=均值回归(挂单)
    USE_PCT_R = False       # True=百分比R(基于价格), False=48h振幅R
    PCT_R_VALUE = 0.02      # 百分比R值(价格比例)
    LONG_MULT = 0.06
    SHORT_MULT = 0.40
    DIRECTION = "both"
    R_MIN = 30.0
    R_MAX = 400.0
    USE_ADX = True
    ADX_THRESHOLD = 27.0
    ADX_WINDOW = 14
    ADX_MIN_THRESHOLD = 0.0
    SHORT_ADX_THRESHOLD = 40.0
    MA_SLOPE_LONG_FILTER = False
    MA_SLOPE_LONG_THRESH = 0.0
    COMPLEMENT_LIMIT_MODE = ""
    USE_RSI = True
    RSI_WINDOW = 100
    RSI_MIN = 52.6
    RSI_MAX = 60.5
    USE_SHORT_RSI = True
    SHORT_RSI_MIN = 48.0
    SHORT_RSI_MAX = 54.0
    USE_MA = True
    MA_SHORT = 50
    MA_LONG = 200
    MA_REGIME = 200
    SHORT_USE_TREND_FILTER = True
    SHORT_REQUIRE_DI_BEAR = True
    SHORT_MAX_REBOUND = 5.0
    SHORT_MIN_REBOUND = 0.0
    SHORT_REBOUND_WINDOW = 10
    SHORT_ONLY_BELOW_MA = False   # True=只允许MA短<MA长(死叉)时做空 (牛市禁空, SOL专项用)
    SHORT_FILTER_MA_SHORT = 20    # 短MA周期 (默认20, 因子挖掘发现MA20<MA60最优)
    SHORT_FILTER_MA_LONG = 60     # 长MA周期 (默认60)
    CRASH_SHORT_ENABLE = True
    CRASH_SHORT_DI_MARGIN = 23.0
    CRASH_MIN_DRAWDOWN = 20.0
    CRASH_MAX_REBOUND_CLOSE = 2.0
    CRASH_SHORT_RSI_MIN = 38.0
    CRASH_SHORT_RSI_MAX = 48.0
    CRASH_SHORT_MULT = 0.18
    CRASH_SHORT_R_MAX = 800
    CRASH_SHORT_COOLDOWN_DAYS = 5
    STRONG_SHORT_ENABLE = True
    STRONG_SHORT_MULT = 0.22
    STRONG_SHORT_ADX_THRESH = 38.0
    EARLY_SHORT_ENABLE = True
    EARLY_SHORT_ADX_MIN = 30.0
    EARLY_SHORT_DI_MARGIN = 20.0
    EARLY_SHORT_MIN_DRAWDOWN = 15.0
    EARLY_SHORT_MIN_REBOUND = 2.0
    EARLY_SHORT_MAX_REBOUND = 15.0
    EARLY_SHORT_REBOUND_WINDOW = 10
    EARLY_SHORT_DRAWDOWN_WINDOW = 20
    EARLY_SHORT_RSI_MIN = 40.0
    EARLY_SHORT_RSI_MAX = 62.0
    EARLY_SHORT_MULT = 0.18
    EARLY_SHORT_R_MAX = 800.0
    EARLY_SHORT_COOLDOWN_DAYS = 5
    EXTREME_CHASE_ENABLE = True
    EXTREME_CHASE_ADX_MIN = 38.0
    EXTREME_CHASE_DI_MARGIN = 23.0
    EXTREME_CHASE_MIN_DRAWDOWN = 25.0
    EXTREME_CHASE_MULT = 0.22
    EXTREME_CHASE_SL_MULT = 0.30
    EXTREME_CHASE_MAX_REBOUND = 2.0
    EXTREME_CHASE_REBOUND_WIN = 3
    EXTREME_CHASE_MAX_BOUNCE = 3.0
    EXTREME_CHASE_RSI_MIN = 38.0
    EXTREME_CHASE_RSI_MAX = 51.0
    EXTREME_CHASE_R_MAX = 800.0
    EXTREME_CHASE_COOLDOWN_DAYS = 2
    EXTREME_CHASE_RT_MAX_REBOUND = 3.5
    USE_FR_FILTER = True
    SHORT_FR_MIN_THRESH = -0.0001
    LONG_FR_MAX_THRESH = 0.005
    INITIAL_CAPITAL = 100000.0
    LEVERAGE = 200
    POSITION_PCT = 0.007
    SL_AMOUNT = 0.0
    SL_MULT = 0.15
    TP_MULT = 0.8
    SHORT_TP_MULT = 0.0  # 0.0=空单复用TP_MULT; >0=空单独立止盈倍数(熊市快进快出)
    BREAKEVEN_TRIGGER_R = 0.80
    BREAKEVEN_OFFSET = 0.0005
    BREAKEVEN_COOLDOWN_HOURS = 4
    BREAKEVEN_ENABLE = True
    TRAIL_ENABLE = False
    TRAIL_DIST_R = 0.40
    PARTIAL_CLOSE_ENABLE = False
    PARTIAL_CLOSE_TRIGGER_R = 3.0
    PARTIAL_CLOSE_PCT = 0.5

    MAKER_FEE = 0.0002
    TAKER_FEE = 0.00045

    DD_DYNAMIC_POSITION_ENABLE = False
    DD_DYNAMIC_POSITION_THRESH = 0.15
    DD_DYNAMIC_POSITION_MIN_SCALE = 0.30

    # ===== 额外风控开关 (默认全关=ETH原始最优值; BTC/SOL按需单独开启) =====
    # 连续止损限制: 连续SL达到N次后, 暂停入场COOLDOWN_HOURS小时 (0=只跳过下一个信号)
    CONSECUTIVE_SL_LIMIT = 0
    CONSECUTIVE_SL_COOLDOWN_HOURS = 0
    # 回撤熔断: 回撤达到THRESH后, 暂停入场COOLDOWN_HOURS小时
    DD_CIRCUIT_BREAK_ENABLE = False
    DD_CIRCUIT_BREAK_THRESH = 0.25
    DD_CIRCUIT_BREAK_COOLDOWN_HOURS = 24
    # 止损价格上限百分比: SL距离不超过入场价的此比例 (1.0=不限制, ETH/BTC默认不限制)
    SL_PRICE_CAP_PCT = 1.0
    # ATR止损 (False=关闭, True=使用ATR倍数止损)
    ATR_SL_ENABLE = False
    ATR_SL_MULT = 2.0
    ATR_PERIOD = 14
    # 百分比止损 (False=关闭, True=使用价格百分比止损)
    PCT_SL_ENABLE = False
    PCT_SL_PCT = 0.02  # 2% of price

    # ===== 熊市自适应做空 (顶级量化: 熊市自动用更激进的做空参数) =====
    AUTO_BREAKOUT_BEAR = False    # True=熊市(MA50<MA200)空单用跌破限价单
    SHORT_BREAKOUT_MULT = 0.30   # 熊市跌破挂单距离 (比SHORT_MULT小, 贴价追空)
    # 熊市自适应: MA50<MA200时自动用这些参数替代正常参数
    # 注意: 0.0=禁用 (不覆盖), >0=启用 (覆盖正常参数)
    BEAR_SHORT_MULT = 0.0        # 熊市做空挂单乘数 (更小=更激进)
    BEAR_R_MIN = 0.0             # 熊市R值下限 (更小=更多交易机会)
    BEAR_TP_MULT = 0.0           # 熊市做空止盈 (更小=快进快出)
    BEAR_ADX_THRESHOLD = 0.0     # 熊市ADX阈值 (更低=更容易入场)
    BEAR_POSITION_SCALE = 1.0    # 熊市仓位缩放 (0.5=半仓, 1.0=正常)

    # ===== 大户多空比 (LSR) 过滤器 (默认全关=不影响现有回测; top_lsr_size=top_long_size/top_short_size) =====
    USE_LSR_FILTER = False                    # 总开关
    # --- 水平阈值: 直接禁止某方向入场 (基于当前top_lsr_size与1.0的偏离) ---
    LSR_LONG_SKIP_BELOW = 0.0                 # lsr < 此值 → 禁多 (0.0=不关; 0.7=空头极强时禁多)
    LSR_SHORT_SKIP_ABOVE = 100.0              # lsr > 此值 → 禁空 (100=不关; 1.5=多头极强时禁空)
    # --- 变化率: delta_lsr = lsr(ts) - lsr(ts - N_hours) ---
    LSR_DELTA_HOURS = 0                       # 0=不用变化率; 常用: 24/48/72 (大户仓位变化速度)
    LSR_DELTA_LONG_SKIP_BELOW = -100.0        # delta < 此值 → 禁多 (大户正在减多)
    LSR_DELTA_SHORT_SKIP_ABOVE = 100.0        # delta > 此值 → 禁空 (大户正在减空)
    # --- 仓位缩放 (预留, 本次先不做): LSR 极端时缩放仓位 ---
    LSR_POS_SCALE_ENABLE = False
    LSR_POS_SCALE_THRESH = 0.2                # lsr 偏离 1.0 的阈值
    LSR_POS_SCALE_MIN = 0.5                   # 最低保留仓位比例

    # ===== 6个进阶过滤器 (默认全宽松=不过滤, 保证ETH完全不受影响; BTC/SOL按需单独设置) =====
    # RSI计算周期切换: False=日线(ETH默认), True=4h周期(SOL/BTC可选)
    RSI_USE_4H = False
    # ADX上限过滤 (ADX过高=趋势过度延伸, 避免末期追入; 默认999=关)
    ADX_MAX = 999.0
    # ±DI反向强势过滤: 多单时-NDI太高(空头强势)不做多; 空单时+PDI太高(多头强势)不做空 (默认999=关)
    NDI_MAX_FOR_LONG = 999.0
    PDI_MAX_FOR_SHORT = 999.0
    # MA斜率上限: MA斜率过高(暴涨陡峭)禁止做多 (默认999=关)
    MA_SLOPE_MAX = 999.0
    # RSI极端跳过: RSI超极端值(85+/15-)时放弃入场 (默认999/0=关)
    RSI_EXTREME_SKIP_LONG = 999.0
    RSI_EXTREME_SKIP_SHORT = 0.0
    # 恐慌暴跌过滤: 单日跌幅超过此值后(极端恐慌), 下一根周期跳过 (默认999=关)
    CRASH_EXTREME_FEAR_DROP = 999.0
    # 横盘震荡过滤: 近TREND_ALIGN_WINDOW根(14日)内(最高-最低)/收盘价 < RANGE_RATIO_MAX 视为横盘 (默认999=关)
    RANGE_RATIO_MAX = 999.0
    TREND_ALIGN_WINDOW = 336  # 用于range_ratio的窗口(根)

cfg = DefaultConfig()

# ======================================================================
#  数据结构Bin: 单根K线
# ======================================================================
@dataclass
class Bin:
    timestamp: int
    datetime: str
    open: float
    high: float
    low: float
    close: float
    volume: float

    @classmethod
    def from_db(cls, row: tuple) -> "Bin":
        return cls(row[0], row[1], row[2], row[3], row[4], row[5], row[6])


# ======================================================================
#  Trade: 单笔交易
# ======================================================================
@dataclass
class Trade:
    entry_time: int
    exit_time: int
    entry_price: float
    exit_price: float
    direction: int          # 1=做多, -1=做空
    size: float             # 合约张数
    pnl: float              # 交易盈亏 (USDT, 不含资金费)
    fee: float              # 手续费
    entry_funding: float    # 开仓时资金费率
    exit_funding: float     # 平仓时资金费率
    funding_pnl: float = 0.0  # 持仓期间资金费率净收支
    reason: str = ""        # 平仓原因: "止损"/"止盈"/"收盘"
    order_1m_idx: int = 0   # 挂单时 1m bar 索引 (用于 RSI 分析)
    r_value: float = 0.0    # 入场时的R值(48h波幅)
    is_early_short: bool = False  # 是否是牛转熊早期空单
    is_crash_short: bool = False  # 是否是崩盘空单(死叉后极端自由落体)
    is_extreme_chase: bool = False  # 是否是极端追空(金叉期自由落体)

    @property
    def is_win(self) -> bool:
        return (self.pnl + self.funding_pnl) > 0

    @property
    def return_pct(self) -> float:
        return self.pnl / (self.entry_price * self.size) if self.entry_price * self.size > 0 else 0


# ======================================================================
#  LimitOrder: 限价单
# ======================================================================
@dataclass
class LimitOrder:
    direction: int       # 1=做多, -1=做空
    limit_price: float   # 限价
    r_value: float       # 入场时的 R 值 (用于计算止盈)
    placed_at: int       # 挂单时间戳
    placed_at_idx: int = 0  # 挂单时 1m bar 索引
    is_early_short: bool = False  # 是否是牛转熊早期空单
    is_crash_short: bool = False  # 是否是崩盘空单
    is_extreme_chase: bool = False  # 是否是极端追空(金叉期自由落体)
    sl_mult_override: float = 0.0  # 止损倍数覆盖(0=使用引擎默认值)
    stop_order: bool = False  # True=突破限价单(stop), False=普通限价单(limit)


# ======================================================================
#  DataRepository: 多周期数据中心 (支持多品种)
# ======================================================================
class DataRepository:
    _instances = {}
    _lock = threading.Lock()

    SUPPORTED_INTERVALS = [1, 5, 15, 60, 240, 1440]

    def __new__(cls, symbol: str = "ETH_USDT"):
        symbol = symbol.upper()
        if symbol not in cls._instances:
            with cls._lock:
                if symbol not in cls._instances:
                    cls._instances[symbol] = super().__new__(cls)
        return cls._instances[symbol]

    def __init__(self, symbol: str = "ETH_USDT"):
        self.symbol = symbol.upper()
        if hasattr(self, "_initialized"):
            return
        self._initialized = True
        # User-requested SOL restoration: reproduce its original row-count R.
        # Corrected timestamps stay enabled; the separate timing switch is for
        # controlled historical attribution only. Audit runners freeze both.
        self.legacy_r_window = self.symbol == "SOL_USDT"
        self.legacy_data_timing = False

        self._db = KlineDB(symbol=self.symbol)
        self._klines_1m: list[Bin] = []
        self._funding_rates: list[tuple] = []
        self._lsr_data: list[tuple] = []

        self.bins: dict[int, list[Bin]] = {
            1: [], 5: [], 15: [], 60: [], 240: [], 1440: [],
        }

        self.start_ts: int = 0
        self.end_ts: int = 0

    @classmethod
    def reset(cls):
        """重置所有实例，用于多品种回测"""
        cls._instances = {}

    def load(self, start_ts: int, end_ts: int):
        self.start_ts = start_ts
        self.end_ts = end_ts

        warmup_days = 300
        warmup_secs = warmup_days * 86400
        load_start = start_ts - warmup_secs

        print(f"[{self.symbol}] 加载数据: {datetime.fromtimestamp(start_ts, tz=BJ_TZ)} → "
              f"{datetime.fromtimestamp(end_ts, tz=BJ_TZ)} (预热{warmup_days}天)")

        rows = self._db.get_range(load_start, end_ts)
        self._klines_1m = [Bin.from_db(r) for r in rows]
        self.bins[1] = self._klines_1m
        print(f"  1m: {len(self._klines_1m)} 根")

        self._funding_rates = self._db.get_funding_rates(start_ts, end_ts)
        self._lsr_data = self._db.get_lsr_range(start_ts - 3600 * 72, end_ts)

        threads = []
        for interval in [5, 15, 60, 240, 1440]:
            t = threading.Thread(target=self._resample, args=(interval,))
            threads.append(t)
            t.start()
        for t in threads:
            t.join()

        print(f"  资金费率: {len(self._funding_rates)} 条")

    def _resample(self, interval_min: int):
        if not self._klines_1m:
            return
        result = []
        interval_sec = interval_min * 60
        first_ts = self._klines_1m[0].timestamp
        bucket_start = first_ts - (first_ts % interval_sec)
        bucket_end = bucket_start + interval_sec
        o = h = l = c = self._klines_1m[0].open
        v = 0.0
        count = 0

        for b in self._klines_1m:
            if b.timestamp >= bucket_end:
                if count > 0:
                    dt = datetime.fromtimestamp(bucket_start, tz=BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")
                    result.append(Bin(bucket_start, dt, o, h, l, c, v))
                # A data gap may span many buckets. Never timestamp a future
                # observation as though it belonged to the next missing bucket.
                bucket_start = (bucket_end if getattr(self, 'legacy_data_timing', False)
                                else b.timestamp - (b.timestamp % interval_sec))
                bucket_end = bucket_start + interval_sec
                o = b.open
                h = b.high
                l = b.low
                v = 0.0
                count = 0
            h = max(h, b.high)
            l = min(l, b.low)
            c = b.close
            v += b.volume
            count += 1

        if count > 0:
            dt = datetime.fromtimestamp(bucket_start, tz=BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")
            result.append(Bin(bucket_start, dt, o, h, l, c, v))

        self.bins[interval_min] = result
        print(f"  {interval_min}m: {len(result)} 根")

    def get_funding_rate(self, ts: int) -> float:
        latest = 0.0
        for ft, _, fr in self._funding_rates:
            if ft <= ts:
                latest = fr
            else:
                break
        return latest

    def get_lsr(self, ts: int) -> float:
        """获取 <= ts 的最新大户持仓多空比 (top_lsr_size)"""
        latest = 1.0
        for lt, _, top_lsr, _, _ in self._lsr_data:
            if lt <= ts:
                latest = top_lsr
            else:
                break
        return latest

    def get_lsr_avg(self, ts: int, lookback_hours: int = 72) -> float:
        """获取过去 N 小时的大户持仓多空比均值"""
        start = ts - lookback_hours * 3600
        values = []
        for lt, _, top_lsr, _, _ in self._lsr_data:
            if start <= lt <= ts:
                values.append(top_lsr)
        if not values:
            return 1.0
        return sum(values) / len(values)


# ======================================================================
#  Strategy: 策略基类
# ======================================================================
class Strategy(ABC):
    def __init__(self, params: dict = None):
        self.params = params or {}
        self.repo: Optional[DataRepository] = None
        self.name = self.__class__.__name__

    @abstractmethod
    def on_4h_open(self, engine: "BacktestEngine", bin_1m: Bin, idx_1m: int):
        """每根4h K线开盘时调用，用于计算信号并挂限价单"""
        pass


# ======================================================================
#  BacktestEngine: 回测引擎 (限价单模式)
# ======================================================================
class BacktestEngine:
    def __init__(self,
                 initial_capital: float = 100000.0,
                 leverage: int = 200,
                 position_pct: float = 0.007,
                 sl_amount: float = 0.0,
                 sl_mult: float = 0.15,
                 tp_mult: float = 0.8,
                 short_tp_mult: float = 0.0,
                 breakeven_trigger_r: float = 0.80,
                 breakeven_offset: float = 0.0005,
                 breakeven_cooldown_hours: int = 4,
                 breakeven_enable: bool = True,
                 maker_fee: float = 0.0002,
                 taker_fee: float = 0.00045,
                 slippage: float = 0.0,
                 contract_size: float = 0.01,
                 max_positions: int = 1,
                 trail_enable: bool = False,
                 trail_dist_r: float = 0.40,
                 partial_close_enable: bool = False,
                 partial_close_trigger_r: float = 3.0,
                 partial_close_pct: float = 0.5,
                 dd_dynamic_position_enable: bool = False,
                 dd_dynamic_position_thresh: float = 0.15,
                 dd_dynamic_position_min_scale: float = 0.30,
                 ma_short: int = 50,
                 ma_long: int = 200,
                 # ===== 额外风控 (默认全关) =====
                 consecutive_sl_limit: int = 0,
                 consecutive_sl_cooldown_hours: int = 0,
                 dd_circuit_break_enable: bool = False,
                 dd_circuit_break_thresh: float = 0.25,
                 dd_circuit_break_cooldown_hours: int = 24,
                 equity_stop_enable: bool = False,
                 equity_stop_dd: float = 0.20,
                 equity_stop_cooldown_hours: int = 72,
                 sl_price_cap_pct: float = 1.0,
                 entry_interval: int = 14400,
                 # ===== ATR止损 (0=关闭, >0=ATR倍数止损) =====
                 atr_sl_enable: bool = False,
                 atr_sl_mult: float = 2.0,
                 atr_period: int = 14,
                 # ===== 百分比止损 (0=关闭, >0=价格百分比止损, 如0.02=2%) =====
                 pct_sl_enable: bool = False,
                 pct_sl_pct: float = 0.02):
        self.initial_capital = initial_capital
        self.leverage = leverage
        self.position_pct = position_pct
        self.sl_amount = sl_amount
        self.sl_mult = sl_mult
        self.tp_mult = tp_mult
        self.short_tp_mult = short_tp_mult
        self.breakeven_trigger_r = breakeven_trigger_r
        self.breakeven_offset = breakeven_offset
        self.breakeven_cooldown_hours = breakeven_cooldown_hours
        self.breakeven_enable = breakeven_enable
        self.maker_fee = maker_fee
        self.taker_fee = taker_fee
        self.slippage = slippage
        self.contract_size = contract_size
        self.max_positions = max_positions
        self.trail_enable = trail_enable
        self.trail_dist_r = trail_dist_r
        self.partial_close_enable = partial_close_enable
        self.partial_close_trigger_r = partial_close_trigger_r
        self.partial_close_pct = partial_close_pct
        self.dd_dynamic_position_enable = dd_dynamic_position_enable
        self.dd_dynamic_position_thresh = dd_dynamic_position_thresh
        self.dd_dynamic_position_min_scale = dd_dynamic_position_min_scale
        self.ma_short = ma_short
        self.ma_long = ma_long
        # ===== 额外风控 =====
        self.consecutive_sl_limit = consecutive_sl_limit
        self.consecutive_sl_cooldown_hours = consecutive_sl_cooldown_hours
        self.dd_circuit_break_enable = dd_circuit_break_enable
        self.dd_circuit_break_thresh = dd_circuit_break_thresh
        self.dd_circuit_break_cooldown_hours = dd_circuit_break_cooldown_hours
        # ===== 全局权益止损 (回撤超阈值强制平仓) =====
        self.equity_stop_enable = equity_stop_enable
        self.equity_stop_dd = equity_stop_dd
        self.equity_stop_cooldown_hours = equity_stop_cooldown_hours
        self._equity_stop_cooldown_until: int = 0
        self.sl_price_cap_pct = sl_price_cap_pct
        self.entry_interval = entry_interval
        # ===== ATR止损 =====
        self.atr_sl_enable = atr_sl_enable
        self.atr_sl_mult = atr_sl_mult
        self.atr_period = atr_period
        self._atr_values: list[float] = []  # ATR缓存
        self._tr_values: list[float] = []   # TR缓存
        self._prev_close: float = 0.0       # 上一根K线收盘价
        # ===== 百分比止损 =====
        self.pct_sl_enable = pct_sl_enable
        self.pct_sl_pct = pct_sl_pct

        self.repo: Optional[DataRepository] = None
        self.trades: list[Trade] = []
        self.equity_curve: list[tuple[int, float]] = []

        # 持仓状态
        self._position: int = 0
        self._entry_price: float = 0
        self._entry_size: float = 0
        self._sl_price: float = 0
        self._tp_price: float = 0
        self._entry_ts: int = 0
        self._entry_1m_idx: int = 0  # 挂单时 1m bar 索引
        self._entry_fee: float = 0.0   # 入场手续费
        self._entry_funding: float = 0
        self._entry_is_early_short: bool = False
        self._entry_is_crash_short: bool = False
        self._entry_is_extreme_chase: bool = False
        self._cumulative_funding: float = 0.0  # 当前持仓累计资金费
        self._breakeven_triggered: bool = False  # 保本止损是否已触发
        self._partial_closed: bool = False  # 部分平仓是否已执行
        self._entry_r_value: float = 0          # 当前持仓的R值(用于保本止损判断)
        self._best_fav_price: float = 0         # 保本触发后的最有利价格(用于移动止损)
        self._last_be_exit_ts: int = 0          # 上次保本/追踪止盈出场时间戳(用于冷却)

        # 挂单
        self._pending_orders: list[LimitOrder] = []

        self._capital: float = initial_capital
        self._strategy_name: str = "unknown"

        # 回撤动态仓位状态
        self._dd_peak_equity: float = initial_capital

        # ===== 连续止损 / 回撤熔断 状态 =====
        self._consec_sl_count: int = 0          # 当前连续止损次数
        self._skip_next_entry: bool = False     # 连续止损COOLDOWN=0时: 跳过下一个信号
        self._sl_cooldown_until: int = 0        # 连续止损冷却截止时间戳
        self._dd_cb_cooldown_until: int = 0     # 回撤熔断冷却截止时间戳

    # ---- 限价单 ----
    def place_limit_order(self, direction: int, limit_price: float,
                          r_value: float, ts: int, idx_1m: int = 0,
                          is_early_short: bool = False, is_crash_short: bool = False,
                          is_extreme_chase: bool = False, sl_mult_override: float = 0.0,
                          stop_order: bool = False):
        self._pending_orders.append(LimitOrder(direction, limit_price, r_value, ts, idx_1m,
                                               is_early_short, is_crash_short, is_extreme_chase,
                                               sl_mult_override, stop_order))

    def reset(self):
        """重置引擎状态，用于多次回测"""
        self.trades = []
        self.equity_curve = []
        self._position = 0
        self._entry_price = 0
        self._entry_size = 0
        self._sl_price = 0
        self._tp_price = 0
        self._entry_ts = 0
        self._entry_1m_idx = 0
        self._entry_fee = 0.0
        self._entry_funding = 0
        self._entry_is_early_short = False
        self._entry_is_crash_short = False
        self._entry_is_extreme_chase = False
        self._cumulative_funding = 0.0
        self._breakeven_triggered = False
        self._partial_closed = False
        self._entry_r_value = 0
        self._best_fav_price = 0
        self._last_be_exit_ts = 0
        self._pending_orders = []
        self._capital = self.initial_capital
        self.strategy = None
        # ===== 风控状态重置 =====
        self._dd_peak_equity = self.initial_capital
        self._consec_sl_count = 0
        self._skip_next_entry = False
        self._sl_cooldown_until = 0
        self._dd_cb_cooldown_until = 0
        self._equity_stop_cooldown_until = 0

    def cancel_all_orders(self):
        self._pending_orders.clear()

    # ---- 订单检查 ----
    def _check_orders(self, bin_1m: Bin):
        """检查挂单是否成交"""
        for order in self._pending_orders[:]:
            filled = False
            if order.stop_order:
                # 突破限价单: 多单等价格涨破限价, 空单等价格跌破限价
                if order.direction == 1 and bin_1m.high >= order.limit_price:
                    filled = True
                elif order.direction == -1 and bin_1m.low <= order.limit_price:
                    filled = True
            else:
                # 普通限价单: 多单等价格跌到限价, 空单等价格涨到限价
                if order.direction == 1 and bin_1m.low <= order.limit_price:
                    filled = True
                elif order.direction == -1 and bin_1m.high >= order.limit_price:
                    filled = True

            if filled:
                self._fill_order(order, bin_1m)
                self._pending_orders.remove(order)
                # 只持有一单，其余挂单取消
                self.cancel_all_orders()
                break

    def _fill_order(self, order: LimitOrder, bin_1m: Bin):
        """限价单成交：无仓则开仓"""
        price = order.limit_price
        if self._capital <= 0:
            return

        position_scale = 1.0
        if self.dd_dynamic_position_enable and self._dd_peak_equity > 0:
            current_equity = self._capital
            drawdown = 1.0 - current_equity / self._dd_peak_equity
            if drawdown >= self.dd_dynamic_position_thresh:
                position_scale = max(self.dd_dynamic_position_min_scale,
                                    1.0 - (drawdown - self.dd_dynamic_position_thresh) / self.dd_dynamic_position_thresh)

        position_value = self._capital * self.position_pct * self.leverage * position_scale
        contracts = position_value / (price * self.contract_size)
        if contracts <= 0:
            return
        fee = contracts * self.contract_size * price * self.maker_fee
        effective_sl_mult = order.sl_mult_override if order.sl_mult_override > 0 else self.sl_mult

        self._entry_fee = fee  # 记录入场费，出场时合并到 pnl
        self._position = order.direction
        self._entry_price = price
        self._entry_size = contracts
        self._entry_ts = bin_1m.timestamp
        self._entry_1m_idx = order.placed_at_idx
        self._entry_funding = self.repo.get_funding_rate(bin_1m.timestamp)
        self._entry_is_early_short = order.is_early_short
        self._entry_is_crash_short = order.is_crash_short
        self._entry_is_extreme_chase = order.is_extreme_chase
        self._breakeven_triggered = False
        self._partial_closed = False
        self._entry_r_value = order.r_value
        self._best_fav_price = 0

        if self.pct_sl_enable and self.pct_sl_pct > 0:
            sl_diff = price * self.pct_sl_pct
        elif self.atr_sl_enable and len(self._atr_values) > 0:
            current_atr = self._atr_values[-1]
            sl_diff = current_atr * self.atr_sl_mult
        elif effective_sl_mult > 0:
            sl_diff = order.r_value * effective_sl_mult
        else:
            sl_diff = self.sl_amount / (contracts * self.contract_size)
        # 空单独立止盈: short_tp_mult>0 时空单用小TP(熊市快进快出), 否则复用 tp_mult
        eff_tp_mult = self.short_tp_mult if (order.direction == -1 and self.short_tp_mult > 0) else self.tp_mult
        tp_diff = order.r_value * eff_tp_mult

        # 安全约束: 防止低价格/高R时止盈止损价出界 (只约束极端值, 高价品种ETH/BTC无影响)
        # SL_PRICE_CAP_PCT: SL距离不超过入场价的此比例 (默认1.0=不限制; SOL设0.25限制最大25%)
        # 空单: TP不能低于入场价50% (止盈最大对应价格跌50%, SOL/山寨腰斩可达)
        # 多单: SL不低于入场价0.1% (极端保护, 防负数/爆仓)
        if order.direction == 1:
            max_sl_drop = price * self.sl_price_cap_pct
            if sl_diff > max_sl_drop:
                sl_diff = max_sl_drop
            self._sl_price = max(price - sl_diff, price * 0.001)
            self._tp_price = price + tp_diff
        else:
            max_tp_drop = price * 0.50          # 止盈最大跌幅 50% (腰斩到位)
            if tp_diff > max_tp_drop:
                tp_diff = max_tp_drop
            max_sl_rise = price * self.sl_price_cap_pct
            if sl_diff > max_sl_rise:
                sl_diff = max_sl_rise
            self._sl_price = price + sl_diff
            self._tp_price = price - tp_diff

    # ---- 止盈止损 ----
    def _check_sl_tp(self, bin_1m: Bin):
        if self._position == 0:
            return

        r = self._entry_r_value

        # 第一步: 检查止损(最优先,保守假设)
        # 止损单性质: 无论保本止损还是普通止损,都是止损单(不是限价单)
        #   - 多头SL < open: SL在下方,价格回落到SL触发,以SL成交
        #   - 多头SL >= open: 跳空低开,开盘已穿SL,以开盘价止损(比SL更差)
        #   - 空头SL > open: SL在上方,价格反弹到SL触发,以SL成交
        #   - 空头SL <= open: 跳空高开,开盘已穿SL,以开盘价止损(比SL更差)
        triggered = False
        reason = ""
        price = 0.0
        if self._position == 1:
            if self._sl_price < bin_1m.open:
                sl_hit = bin_1m.low <= self._sl_price
                price = self._sl_price
            else:
                sl_hit = True
                price = bin_1m.open
            if sl_hit:
                triggered = True
                if self._breakeven_triggered and self._sl_price > self._entry_price * (1 + 0.0005):
                    reason = "追踪止盈"
                elif self._breakeven_triggered:
                    reason = "保本"
                else:
                    reason = "止损"
        else:
            if self._sl_price > bin_1m.open:
                sl_hit = bin_1m.high >= self._sl_price
                price = self._sl_price
            else:
                sl_hit = True
                price = bin_1m.open
            if sl_hit:
                triggered = True
                if self._breakeven_triggered and self._sl_price < self._entry_price * (1 - 0.0005):
                    reason = "追踪止盈"
                elif self._breakeven_triggered:
                    reason = "保本"
                else:
                    reason = "止损"
        if triggered:
            self._close_position(bin_1m.timestamp, price, reason)
            return

        # 第二步: 检查部分平仓(在TP之前,确保同K线先部分平仓再TP剩余仓位)
        # 成交价=触发价(入场价+触发距离), 不用K线极值(避免未来函数)
        if self.partial_close_enable and not self._partial_closed and r > 0:
            initial_risk = r * self.sl_mult
            pc_trigger_dist = initial_risk * self.partial_close_trigger_r
            if self._position == 1:
                fav_move = bin_1m.high - self._entry_price
                if fav_move >= pc_trigger_dist:
                    self._partial_closed = True
                    trigger_price = self._entry_price + pc_trigger_dist
                    self._partial_close(bin_1m.timestamp, trigger_price, self.partial_close_pct)
            else:
                fav_move = self._entry_price - bin_1m.low
                if fav_move >= pc_trigger_dist:
                    self._partial_closed = True
                    trigger_price = self._entry_price - pc_trigger_dist
                    self._partial_close(bin_1m.timestamp, trigger_price, self.partial_close_pct)

        # 第三步: 检查止盈(部分平仓后剩余仓位仍可能触TP)
        if self._position == 1:
            if bin_1m.high >= self._tp_price:
                self._close_position(bin_1m.timestamp, self._tp_price, "止盈")
                return
        else:
            if bin_1m.low <= self._tp_price:
                self._close_position(bin_1m.timestamp, self._tp_price, "止盈")
                return

        # 第四步: 保本触发 — 价格移动 breakeven_trigger_r × R 后, 止损移到保本位
        if self.breakeven_enable and not self._breakeven_triggered and self.breakeven_trigger_r > 0 and r > 0:
            trigger_dist = r * self.breakeven_trigger_r
            if self._position == 1:
                if bin_1m.high - self._entry_price >= trigger_dist:
                    self._breakeven_triggered = True
                    self._sl_price = self._entry_price * (1 + self.breakeven_offset)
                    self._best_fav_price = bin_1m.high
            else:
                if self._entry_price - bin_1m.low >= trigger_dist:
                    self._breakeven_triggered = True
                    self._sl_price = self._entry_price * (1 - self.breakeven_offset)
                    self._best_fav_price = bin_1m.low

        # 第五步: 无出场则更新追踪止损位，供下一根K线使用
        if self.trail_enable and self._breakeven_triggered and r > 0:
            trail_dist = r * self.trail_dist_r
            if self._position == 1:
                if bin_1m.high > self._best_fav_price:
                    self._best_fav_price = bin_1m.high
                new_sl = self._best_fav_price - trail_dist
                if new_sl > self._sl_price and new_sl < self._tp_price:
                    self._sl_price = new_sl
            else:
                if bin_1m.low < self._best_fav_price:
                    self._best_fav_price = bin_1m.low
                new_sl = self._best_fav_price + trail_dist
                if new_sl < self._sl_price and new_sl > self._tp_price:
                    self._sl_price = new_sl

    def _partial_close(self, ts: int, price: float, pct: float):
        """部分平仓: 平掉pct比例的仓位,锁定利润,剩余仓位止损移到保本位"""
        if self._position == 0 or pct <= 0 or pct >= 1:
            return
        close_size = self._entry_size * pct
        exit_fee = close_size * self.contract_size * price * self.taker_fee
        partial_pnl = close_size * self.contract_size * (price - self._entry_price) * self._position - exit_fee
        self._capital += partial_pnl

        # 记录部分平仓Trade
        exit_funding = self.repo.get_funding_rate(ts)
        trade = Trade(
            entry_time=self._entry_ts, exit_time=ts,
            entry_price=self._entry_price, exit_price=price,
            direction=self._position, size=close_size,
            pnl=partial_pnl, fee=exit_fee + self._entry_fee * pct,
            funding_pnl=self._cumulative_funding * pct,
            entry_funding=self._entry_funding, exit_funding=exit_funding,
            reason="部分平仓", order_1m_idx=self._entry_1m_idx,
            r_value=self._entry_r_value,
            is_early_short=self._entry_is_early_short,
            is_crash_short=self._entry_is_crash_short,
            is_extreme_chase=self._entry_is_extreme_chase,
        )
        self.trades.append(trade)

        # 减少持仓,剩余资金费按比例减少
        self._entry_size -= close_size
        self._cumulative_funding *= (1 - pct)
        self._entry_fee *= (1 - pct)

        # 剩余仓位止损移到保本位
        self._breakeven_triggered = True
        if self._position == 1:
            self._sl_price = self._entry_price * (1 + 0.0005)
        else:
            self._sl_price = self._entry_price * (1 - 0.0005)
        self._best_fav_price = price

    def _close_position(self, ts: int, price: float, reason: str):
        if self._position == 0:
            return

        # ========= 正常全仓平仓逻辑 =========
        if reason == "止盈":
            exit_fee_rate = self.maker_fee
        else:
            exit_fee_rate = self.taker_fee
        exit_fee = self._entry_size * self.contract_size * price * exit_fee_rate
        fee = exit_fee + self._entry_fee
        pnl = self._entry_size * self.contract_size * (price - self._entry_price) * self._position - fee
        exit_funding = self.repo.get_funding_rate(ts)

        trade = Trade(
            entry_time=self._entry_ts,
            exit_time=ts,
            entry_price=self._entry_price,
            exit_price=price,
            direction=self._position,
            size=self._entry_size,
            pnl=pnl,
            fee=fee,
            funding_pnl=self._cumulative_funding,
            entry_funding=self._entry_funding,
            exit_funding=exit_funding,
            reason=reason,
            order_1m_idx=self._entry_1m_idx,
            r_value=self._entry_r_value,
            is_early_short=self._entry_is_early_short,
            is_crash_short=self._entry_is_crash_short,
            is_extreme_chase=self._entry_is_extreme_chase,
        )
        self.trades.append(trade)
        self._capital += pnl  # 资金费已在持仓期间逐次结算, 此处只加交易盈亏
        self._position = 0
        self._cumulative_funding = 0.0

        # 保本/追踪止盈出场后进入冷却期
        if reason in ("保本", "追踪止盈"):
            self._last_be_exit_ts = ts

        # ===== 连续止损计数 & 冷却 =====
        if self.consecutive_sl_limit > 0:
            is_loss = (trade.pnl + trade.funding_pnl) <= 0
            if reason == "止损" or is_loss:
                self._consec_sl_count += 1
                # 达到限制 -> 进入冷却
                if self._consec_sl_count >= self.consecutive_sl_limit:
                    self._consec_sl_count = 0
                    if self.consecutive_sl_cooldown_hours <= 0:
                        # COOLDOWN=0: 只跳过下一个入场信号
                        self._skip_next_entry = True
                    else:
                        self._sl_cooldown_until = ts + self.consecutive_sl_cooldown_hours * 3600
            else:
                # 盈利 -> 重置计数
                self._consec_sl_count = 0

        if self.strategy is not None and hasattr(self.strategy, 'on_trade_closed'):
            self.strategy.on_trade_closed(trade)

    # ---- 资金费率结算 ----
    def _apply_funding(self, ts: int, mark_price: float):
        """每8h资金费率结算 (UTC 00:00/08:00/16:00)"""
        if self._position == 0:
            return
        rate = self.repo.get_funding_rate(ts)
        if rate == 0:
            return
        position_value = self._entry_size * self.contract_size * mark_price
        funding_payment = -self._position * position_value * rate
        self._capital += funding_payment
        self._cumulative_funding += funding_payment

    # ---- 权益曲线 ----
    def _record_equity(self, bin_1m: Bin):
        if self._position == 0:
            equity = self._capital
        else:
            unrealized = (self._entry_size * self.contract_size *
                          (bin_1m.close - self._entry_price) * self._position)
            equity = self._capital + unrealized
        self.equity_curve.append((bin_1m.timestamp, equity))

        # DD峰值更新 (动态仓位/回撤熔断/权益止损 任一个开启都需要)
        need_peak = (self.dd_dynamic_position_enable or self.dd_circuit_break_enable
                     or self.equity_stop_enable)
        if need_peak and equity > self._dd_peak_equity:
            self._dd_peak_equity = equity

        # ===== 回撤熔断 =====
        if self.dd_circuit_break_enable and self._dd_peak_equity > 0:
            drawdown = 1.0 - equity / self._dd_peak_equity
            if drawdown >= self.dd_circuit_break_thresh and bin_1m.timestamp >= self._dd_cb_cooldown_until:
                # 触发熔断 -> 进入冷却
                self._dd_cb_cooldown_until = bin_1m.timestamp + self.dd_circuit_break_cooldown_hours * 3600

        # ===== 全局权益止损: 回撤超阈值强制平仓 =====
        if self.equity_stop_enable and self._dd_peak_equity > 0 and self._position != 0:
            drawdown = 1.0 - equity / self._dd_peak_equity
            if drawdown >= self.equity_stop_dd:
                self._close_position(bin_1m.timestamp, bin_1m.close, "权益止损")
                self._equity_stop_cooldown_until = (bin_1m.timestamp +
                                                    self.equity_stop_cooldown_hours * 3600)

    # ---- 回测执行 ----
    def run(self, repo: DataRepository, strategy: Strategy, quiet: bool = False):
        self.repo = repo
        self.strategy = strategy
        strategy.repo = repo
        self._strategy_name = strategy.name
        bins_1m = repo.bins[1]

        if hasattr(strategy, 'reset_cache'):
            strategy.reset_cache()

        if not quiet:
            if self.pct_sl_enable and self.pct_sl_pct > 0:
                sl_desc = f"{self.pct_sl_pct*100:.1f}%"
            elif self.atr_sl_enable:
                sl_desc = f"ATR×{self.atr_sl_mult}"
            elif self.sl_mult > 0:
                sl_desc = f"{self.sl_mult}R"
            else:
                sl_desc = f"{self.sl_amount}U"
            print(f"策略 [{strategy.name}] 开始回测，共 {len(bins_1m)} 根1m K线")
            print(f"  本金: {self.initial_capital}U | 杠杆: {self.leverage}x | "
                  f"仓位: {self.position_pct*100}% | 止损: {sl_desc} | "
                  f"止盈: R×{self.tp_mult}")

        last_entry_ts = 0
        total_orders_placed = 0

        for i, bin_1m in enumerate(bins_1m):
            if bin_1m.timestamp < repo.start_ts:
                continue

            # ===== ATR更新 =====
            if self.atr_sl_enable and self._prev_close > 0:
                tr = max(
                    bin_1m.high - bin_1m.low,
                    abs(bin_1m.high - self._prev_close),
                    abs(bin_1m.low - self._prev_close)
                )
                self._tr_values.append(tr)
                if len(self._tr_values) > self.atr_period:
                    self._tr_values.pop(0)
                if len(self._tr_values) == self.atr_period:
                    atr = sum(self._tr_values) / len(self._tr_values)
                    self._atr_values.append(atr)
            self._prev_close = bin_1m.close

            if bin_1m.timestamp % 28800 == 0:
                self._apply_funding(bin_1m.timestamp, bin_1m.open)

            if bin_1m.timestamp % self.entry_interval == 0 and bin_1m.timestamp != last_entry_ts:
                last_entry_ts = bin_1m.timestamp
                if self._position == 0:
                    self.cancel_all_orders()
                    # ===== 风控冷却检查: 连续止损/回撤熔断 期间不挂单 =====
                    in_cooldown = False
                    ts = bin_1m.timestamp
                    if self._skip_next_entry:
                        self._skip_next_entry = False  # 消耗这个跳过标记
                        in_cooldown = True
                    if self.consecutive_sl_limit > 0 and self._sl_cooldown_until > 0 and ts < self._sl_cooldown_until:
                        in_cooldown = True
                    if self.dd_circuit_break_enable and self._dd_cb_cooldown_until > 0 and ts < self._dd_cb_cooldown_until:
                        in_cooldown = True
                    if self.equity_stop_enable and ts < self._equity_stop_cooldown_until:
                        in_cooldown = True
                    if not in_cooldown:
                        strategy.on_4h_open(self, bin_1m, i)
                        total_orders_placed += len(self._pending_orders)

            if self._position != 0:
                self._check_sl_tp(bin_1m)

            allow_order_fill = (self._position == 0)
            if allow_order_fill and self._pending_orders:
                self._check_orders(bin_1m)
                if self._position != 0:
                    self._check_sl_tp(bin_1m)

            self._record_equity(bin_1m)

        if self._position != 0:
            last = bins_1m[-1]
            self._close_position(last.timestamp, last.close, "收盘")
            self._record_equity(last)

        if not quiet:
            print(f"  共挂单 {total_orders_placed} 次, 成交 {len(self.trades)} 笔")
            print(f"回测完成: {len(self.trades)} 笔交易")
        return self.cal_cost_function()

    # ---- 绩效统计 ----
    def cal_cost_function(self) -> dict:
        trades = self.trades
        if not trades:
            return {
                "交易笔数": 0, "总盈亏": 0,
                "final_capital": self.initial_capital, "sharpe": 0.0,
                "max_drawdown": 0.0, "total_trades": 0,
                "long_trades": 0, "short_trades": 0, "win_rate": 0.0,
                "total_return": 0.0,
            }

        wins = [t for t in trades if t.is_win]
        losses = [t for t in trades if not t.is_win]

        total_pnl = sum(t.pnl for t in trades)
        total_funding_pnl = sum(t.funding_pnl for t in trades)
        total_net_pnl = total_pnl + total_funding_pnl
        total_fee = sum(t.fee for t in trades)
        total_gross_pnl = total_pnl + total_fee  # 毛盈亏 = 价格波动收益(不含任何费用)
        win_count = len(wins)
        loss_count = len(losses)
        total_trades = len(trades)

        win_rate = win_count / total_trades if total_trades > 0 else 0

        avg_win = sum(t.pnl + t.funding_pnl for t in wins) / win_count if win_count > 0 else 0
        avg_loss = abs(sum(t.pnl + t.funding_pnl for t in losses)) / loss_count if loss_count > 0 else 0
        profit_loss_ratio = avg_win / avg_loss if avg_loss > 0 else float("inf")

        max_drawdown = self._calc_max_drawdown()
        sharpe = self._calc_sharpe()
        total_return = (self._capital - self.initial_capital) / self.initial_capital

        # 按原因统计
        sl_count = sum(1 for t in trades if t.reason == "止损")
        tp_count = sum(1 for t in trades if t.reason == "止盈")
        close_count = sum(1 for t in trades if t.reason == "收盘")

        # 多空交易统计
        n_long = sum(1 for t in trades if t.direction == 1)
        n_short = sum(1 for t in trades if t.direction == -1)
        final_capital = self._capital
        max_dd_val = max_drawdown
        win_rate_val = win_rate
        sharpe_val = sharpe
        total_trades_val = total_trades

        return {
            "策略名称": self._strategy_name,
            "初始资金": self.initial_capital,
            "最终资金": round(final_capital, 2),
            "总收益率": f"{total_return * 100:.2f}%",
            "交易笔数": total_trades_val,
            "盈利笔数": win_count,
            "亏损笔数": loss_count,
            "胜率": f"{win_rate_val * 100:.2f}%",
            "止损平仓": sl_count,
            "止盈平仓": tp_count,
            "收盘平仓": close_count,
            "毛盈亏": round(total_gross_pnl, 2),
            "总手续费": round(total_fee, 2),
            "  交易盈亏": round(total_pnl, 2),
            "  资金费率": round(total_funding_pnl, 2),
            "总盈亏": round(total_net_pnl, 2),
            "平均盈利": round(avg_win, 2),
            "平均亏损": round(avg_loss, 2),
            "盈亏比": round(profit_loss_ratio, 2),
            "最大回撤": f"{max_dd_val * 100:.2f}%",
            "夏普比率": round(sharpe_val, 2),
            # 英文键名别名 (供测试脚本/优化脚本使用)
            "final_capital": final_capital,
            "sharpe": sharpe_val,
            "max_drawdown": max_dd_val,
            "total_trades": total_trades_val,
            "long_trades": n_long,
            "short_trades": n_short,
            "win_rate": win_rate_val,
            "total_return": total_return,
        }

    def _calc_max_drawdown(self) -> float:
        if not self.equity_curve:
            return 0
        peak = self.equity_curve[0][1]
        max_dd = 0.0
        for _, val in self.equity_curve:
            peak = max(peak, val)
            dd = (peak - val) / peak if peak > 0 else 0
            max_dd = max(max_dd, dd)
        return max_dd

    def _calc_sharpe(self) -> float:
        """日收益率夏普比率 (年化 sqrt(252))"""
        if len(self.equity_curve) < 2:
            return 0
        # 按北京日期分组, 取每日最后一根K线的权益
        daily_equity: dict = {}
        for ts, eq in self.equity_curve:
            dt = datetime.fromtimestamp(ts, tz=BJ_TZ).date()
            daily_equity[dt] = eq
        dates = sorted(daily_equity.keys())
        if len(dates) < 2:
            return 0
        daily_returns = []
        for i in range(1, len(dates)):
            prev = daily_equity[dates[i - 1]]
            curr = daily_equity[dates[i]]
            if prev > 0:
                daily_returns.append((curr - prev) / prev)
        if not daily_returns:
            return 0
        avg = sum(daily_returns) / len(daily_returns)
        std = math.sqrt(sum((r - avg) ** 2 for r in daily_returns) / len(daily_returns))
        return (avg / std) * math.sqrt(252) if std > 0 else 0

    def print_report(self, metrics: dict):
        print("\n" + "=" * 55)
        print("  回测绩效报告")
        print("=" * 55)
        for k, v in metrics.items():
            print(f"  {k:12s}: {v}")
        print("=" * 55)


# ======================================================================
#  VolatilityStrategy: 波动率记忆策略
# ======================================================================
class VolatilityStrategy(Strategy):
    """
    波动率记忆效应策略:
    - 每4h开盘计算 R(48h波幅)，在 open ± R*mult 挂限价单
    - 在 open - R*long_mult 挂限价多单
    - 在 open + R*short_mult 挂限价空单
    - 固定止损, 止盈 R*tp_mult
    - direction: "both"=多空都挂, "buy"=只做多, "sell"=只做空
    """

    def __init__(self,
                 long_mult: float = cfg.LONG_MULT,
                 short_mult: float = cfg.SHORT_MULT,
                 direction: str = cfg.DIRECTION,
                 use_rsi: bool = cfg.USE_RSI,
                 rsi_min: float = cfg.RSI_MIN,
                 rsi_max: float = cfg.RSI_MAX,
                 rsi_window: int = cfg.RSI_WINDOW,
                 use_short_rsi: bool = cfg.USE_SHORT_RSI,
                 short_rsi_min: float = cfg.SHORT_RSI_MIN,
                 short_rsi_max: float = cfg.SHORT_RSI_MAX,
                 short_adx_threshold: float = cfg.SHORT_ADX_THRESHOLD,
                 r_min: float = cfg.R_MIN,
                 r_max: float = cfg.R_MAX,
                 use_adx: bool = cfg.USE_ADX,
                 adx_threshold: float = cfg.ADX_THRESHOLD,
                 adx_window: int = cfg.ADX_WINDOW,
                 adx_min_threshold: float = cfg.ADX_MIN_THRESHOLD,
                 ma_slope_long_filter: bool = cfg.MA_SLOPE_LONG_FILTER,
                 ma_slope_long_thresh: float = cfg.MA_SLOPE_LONG_THRESH,
                 use_ma: bool = cfg.USE_MA,
                 ma_short: int = cfg.MA_SHORT,
                 ma_long: int = cfg.MA_LONG,
                 ma_regime: int = cfg.MA_REGIME,
                 ma_filter_only_in_trend: bool = getattr(cfg, 'MA_FILTER_ONLY_IN_TREND', False),
                 short_use_trend_filter: bool = cfg.SHORT_USE_TREND_FILTER,
                 short_only_below_ma: bool = getattr(cfg, 'SHORT_ONLY_BELOW_MA', False),
                 short_filter_ma_short: int = getattr(cfg, 'SHORT_FILTER_MA_SHORT', 20),
                 short_filter_ma_long: int = getattr(cfg, 'SHORT_FILTER_MA_LONG', 60),
                 short_require_di_bear: bool = cfg.SHORT_REQUIRE_DI_BEAR,
                 short_max_rebound: float = cfg.SHORT_MAX_REBOUND,
                 short_min_rebound: float = cfg.SHORT_MIN_REBOUND,
                 short_rebound_window: int = cfg.SHORT_REBOUND_WINDOW,
                 crash_short_enable: bool = cfg.CRASH_SHORT_ENABLE,
                 crash_short_di_margin: float = cfg.CRASH_SHORT_DI_MARGIN,
                 crash_min_drawdown: float = cfg.CRASH_MIN_DRAWDOWN,
                 crash_max_rebound_close: float = cfg.CRASH_MAX_REBOUND_CLOSE,
                 crash_short_rsi_min: float = cfg.CRASH_SHORT_RSI_MIN,
                 crash_short_rsi_max: float = cfg.CRASH_SHORT_RSI_MAX,
                 crash_short_mult: float = cfg.CRASH_SHORT_MULT,
                 crash_short_r_max: float = cfg.CRASH_SHORT_R_MAX,
                 crash_short_cooldown_days: int = cfg.CRASH_SHORT_COOLDOWN_DAYS,
                 strong_short_enable: bool = cfg.STRONG_SHORT_ENABLE,
                 strong_short_mult: float = cfg.STRONG_SHORT_MULT,
                 strong_short_adx_thresh: float = cfg.STRONG_SHORT_ADX_THRESH,
                 early_short_enable: bool = cfg.EARLY_SHORT_ENABLE,
                 early_short_adx_min: float = cfg.EARLY_SHORT_ADX_MIN,
                 early_short_di_margin: float = cfg.EARLY_SHORT_DI_MARGIN,
                 early_short_min_drawdown: float = cfg.EARLY_SHORT_MIN_DRAWDOWN,
                 early_short_min_rebound: float = cfg.EARLY_SHORT_MIN_REBOUND,
                 early_short_max_rebound: float = cfg.EARLY_SHORT_MAX_REBOUND,
                 early_short_rebound_window: int = cfg.EARLY_SHORT_REBOUND_WINDOW,
                 early_short_drawdown_window: int = cfg.EARLY_SHORT_DRAWDOWN_WINDOW,
                 early_short_rsi_min: float = cfg.EARLY_SHORT_RSI_MIN,
                 early_short_rsi_max: float = cfg.EARLY_SHORT_RSI_MAX,
                 early_short_mult: float = cfg.EARLY_SHORT_MULT,
                 early_short_r_max: float = cfg.EARLY_SHORT_R_MAX,
                 early_short_cooldown_days: int = cfg.EARLY_SHORT_COOLDOWN_DAYS,
                 extreme_chase_enable: bool = cfg.EXTREME_CHASE_ENABLE,
                 extreme_chase_adx_min: float = cfg.EXTREME_CHASE_ADX_MIN,
                 extreme_chase_di_margin: float = cfg.EXTREME_CHASE_DI_MARGIN,
                 extreme_chase_min_drawdown: float = cfg.EXTREME_CHASE_MIN_DRAWDOWN,
                 extreme_chase_mult: float = cfg.EXTREME_CHASE_MULT,
                 extreme_chase_max_rebound: float = cfg.EXTREME_CHASE_MAX_REBOUND,
                 extreme_chase_rebound_win: int = cfg.EXTREME_CHASE_REBOUND_WIN,
                 extreme_chase_max_bounce: float = cfg.EXTREME_CHASE_MAX_BOUNCE,
                 extreme_chase_rsi_min: float = cfg.EXTREME_CHASE_RSI_MIN,
                 extreme_chase_rsi_max: float = cfg.EXTREME_CHASE_RSI_MAX,
                 extreme_chase_r_max: float = cfg.EXTREME_CHASE_R_MAX,
                 extreme_chase_sl_mult: float = cfg.EXTREME_CHASE_SL_MULT,
                 extreme_chase_cooldown_days: int = cfg.EXTREME_CHASE_COOLDOWN_DAYS,
                 extreme_chase_rt_max_rebound: float = cfg.EXTREME_CHASE_RT_MAX_REBOUND,
                 use_fr_filter: bool = cfg.USE_FR_FILTER,
                 short_fr_min_thresh: float = cfg.SHORT_FR_MIN_THRESH,
                 long_fr_max_thresh: float = cfg.LONG_FR_MAX_THRESH,
                 breakeven_cooldown_hours: int = cfg.BREAKEVEN_COOLDOWN_HOURS,
                 # ===== 6个进阶过滤器 (默认从cfg取, 默认宽松=不过滤, 保证ETH完全不变) =====
                 rsi_use_4h: bool = cfg.RSI_USE_4H,
                 adx_max: float = cfg.ADX_MAX,
                 ndi_max_for_long: float = cfg.NDI_MAX_FOR_LONG,
                 pdi_max_for_short: float = cfg.PDI_MAX_FOR_SHORT,
                 ma_slope_max: float = cfg.MA_SLOPE_MAX,
                 rsi_extreme_skip_long: float = cfg.RSI_EXTREME_SKIP_LONG,
                 rsi_extreme_skip_short: float = cfg.RSI_EXTREME_SKIP_SHORT,
                 crash_extreme_fear_drop: float = cfg.CRASH_EXTREME_FEAR_DROP,
                 range_ratio_max: float = cfg.RANGE_RATIO_MAX,
                 trend_align_window: int = cfg.TREND_ALIGN_WINDOW,
                 rsi_window_schedule: dict = None,  # 动态RSI窗口: {(start_year, end_year): window}
                 rsi_window_by_adx: dict = None,  # 基于ADX的动态窗口: {adx_threshold: window}
                 breakout_mode: bool = False,  # True=趋势跟踪模式(突破限价单), False=均值回归模式
                 use_pct_r: bool = False,  # True=使用百分比R(基于价格), False=使用48h振幅R
                 pct_r_value: float = 0.02,  # 百分比R值(默认2%)
                 auto_breakout_bear: bool = False,  # True=熊市自动切换趋势跟踪做空
                 short_breakout_mult: float = 0.30,  # 熊市跌破挂单距离
                 bear_short_mult: float = 0.30,  # 熊市自适应SHORT_MULT
                 bear_r_min: float = 50.0,  # 熊市自适应R_MIN
                 bear_tp_mult: float = 2.0,  # 熊市自适应TP_MULT
                 bear_adx_threshold: float = 20.0,  # 熊市自适应ADX阈值
                 bear_position_scale: float = 1.0,  # 熊市仓位缩放
                 # ===== LSR 大户多空比过滤器 =====
                 use_lsr_filter: bool = cfg.USE_LSR_FILTER,
                 lsr_long_skip_below: float = cfg.LSR_LONG_SKIP_BELOW,
                 lsr_short_skip_above: float = cfg.LSR_SHORT_SKIP_ABOVE,
                 lsr_delta_hours: int = cfg.LSR_DELTA_HOURS,
                 lsr_delta_long_skip_below: float = cfg.LSR_DELTA_LONG_SKIP_BELOW,
                 lsr_delta_short_skip_above: float = cfg.LSR_DELTA_SHORT_SKIP_ABOVE,
                 require_complete_r_history: bool = False):
        super().__init__({"long_mult": long_mult, "short_mult": short_mult,
                          "direction": direction,
                          "use_rsi": use_rsi, "use_adx": use_adx, "use_ma": use_ma})
        self.long_mult = long_mult
        self.short_mult = short_mult
        self.direction = direction
        self.breakout_mode = breakout_mode
        self.use_pct_r = use_pct_r
        self.pct_r_value = pct_r_value
        self.require_complete_r_history = require_complete_r_history
        self.auto_breakout_bear = auto_breakout_bear
        self.short_breakout_mult = short_breakout_mult
        self.short_only_below_ma = short_only_below_ma
        self.short_filter_ma_short = short_filter_ma_short
        self.short_filter_ma_long = short_filter_ma_long
        self._short_filter_ma_cache = None  # 预计算的(MS, ML)序列元组
        self.bear_short_mult = bear_short_mult
        self.bear_r_min = bear_r_min
        self.bear_tp_mult = bear_tp_mult
        self.bear_adx_threshold = bear_adx_threshold
        self.bear_position_scale = bear_position_scale
        # ===== LSR filter =====
        self.use_lsr_filter = use_lsr_filter
        self.lsr_long_skip_below = lsr_long_skip_below
        self.lsr_short_skip_above = lsr_short_skip_above
        self.lsr_delta_hours = lsr_delta_hours
        self.lsr_delta_long_skip_below = lsr_delta_long_skip_below
        self.lsr_delta_short_skip_above = lsr_delta_short_skip_above
        self.use_rsi = use_rsi
        self.rsi_min = rsi_min
        self.rsi_max = rsi_max
        self.rsi_window = rsi_window
        self.use_short_rsi = use_short_rsi
        self.short_rsi_min = short_rsi_min
        self.short_rsi_max = short_rsi_max
        self.short_adx_threshold = short_adx_threshold
        self.r_min = r_min
        self.r_max = r_max
        self.use_adx = use_adx
        self.adx_threshold = adx_threshold
        self.adx_window = adx_window
        self.adx_min_threshold = adx_min_threshold
        self.ma_slope_long_filter = ma_slope_long_filter
        self.ma_slope_long_thresh = ma_slope_long_thresh
        self.use_ma = use_ma
        self.ma_short = ma_short
        self.ma_long = ma_long
        self.ma_regime = ma_regime
        self.ma_filter_only_in_trend = ma_filter_only_in_trend
        self.short_use_trend_filter = short_use_trend_filter
        self.short_require_di_bear = short_require_di_bear
        self.short_max_rebound = short_max_rebound
        self.short_min_rebound = short_min_rebound
        self.short_rebound_window = short_rebound_window
        self.crash_short_enable = crash_short_enable
        self.crash_short_di_margin = crash_short_di_margin
        self.crash_min_drawdown = crash_min_drawdown
        self.crash_max_rebound_close = crash_max_rebound_close
        self.crash_short_rsi_min = crash_short_rsi_min
        self.crash_short_rsi_max = crash_short_rsi_max
        self.crash_short_mult = crash_short_mult
        self.crash_short_r_max = crash_short_r_max
        self.crash_short_cooldown_days = crash_short_cooldown_days
        self.strong_short_enable = strong_short_enable
        self.strong_short_mult = strong_short_mult
        self.strong_short_adx_thresh = strong_short_adx_thresh
        self.early_short_enable = early_short_enable
        self.early_short_adx_min = early_short_adx_min
        self.early_short_di_margin = early_short_di_margin
        self.early_short_min_drawdown = early_short_min_drawdown
        self.early_short_min_rebound = early_short_min_rebound
        self.early_short_max_rebound = early_short_max_rebound
        self.early_short_rebound_window = early_short_rebound_window
        self.early_short_drawdown_window = early_short_drawdown_window
        self.early_short_rsi_min = early_short_rsi_min
        self.early_short_rsi_max = early_short_rsi_max
        self.early_short_mult = early_short_mult
        self.early_short_r_max = early_short_r_max
        self.early_short_cooldown_days = early_short_cooldown_days
        self.extreme_chase_enable = extreme_chase_enable
        self.extreme_chase_adx_min = extreme_chase_adx_min
        self.extreme_chase_di_margin = extreme_chase_di_margin
        self.extreme_chase_min_drawdown = extreme_chase_min_drawdown
        self.extreme_chase_mult = extreme_chase_mult
        self.extreme_chase_max_rebound = extreme_chase_max_rebound
        self.extreme_chase_rebound_win = extreme_chase_rebound_win
        self.extreme_chase_max_bounce = extreme_chase_max_bounce
        self.extreme_chase_rsi_min = extreme_chase_rsi_min
        self.extreme_chase_rsi_max = extreme_chase_rsi_max
        self.extreme_chase_r_max = extreme_chase_r_max
        self.extreme_chase_sl_mult = extreme_chase_sl_mult
        self.extreme_chase_cooldown_days = extreme_chase_cooldown_days
        self.extreme_chase_rt_max_rebound = extreme_chase_rt_max_rebound
        self.use_fr_filter = use_fr_filter
        self.short_fr_min_thresh = short_fr_min_thresh
        self.long_fr_max_thresh = long_fr_max_thresh
        self.breakeven_cooldown_hours = breakeven_cooldown_hours
        # ===== 6个进阶过滤器 (默认宽松=不过滤) =====
        self.rsi_use_4h = rsi_use_4h
        self.adx_max = adx_max
        self.ndi_max_for_long = ndi_max_for_long
        self.pdi_max_for_short = pdi_max_for_short
        self.ma_slope_max = ma_slope_max
        self.rsi_extreme_skip_long = rsi_extreme_skip_long
        self.rsi_extreme_skip_short = rsi_extreme_skip_short
        self.crash_extreme_fear_drop = crash_extreme_fear_drop
        self.range_ratio_max = range_ratio_max
        self.trend_align_window = trend_align_window
        self._ma50_slope_cache = None
        self._adx_cache = None
        self._pdi_cache = None
        self._ndi_cache = None
        self._ma_cache = None
        self._ma_regime_cache = None
        self._ma_fast_cache = None
        self._rsi_cache = None
        self._rsi_4h_cache = None     # 4h周期RSI缓存
        self._range_cache = None      # 横盘range_ratio缓存
        self._rebound_cache = None
        self._early_rebound_cache = None
        self._rebound_close_cache = None
        self._chase_rebound_cache = None
        self._chase_bounce_cache = None
        self._drawdown_cache = None
        self._current_short_mult = self.short_mult
        self._last_early_short_exit_ts = 0
        self._last_crash_short_exit_ts = 0
        self._last_chase_exit_ts = 0
        self._last_be_exit_ts = 0
        self._crash_short_mode = False
        self._is_extreme_chase = False
        # ===== 动态RSI窗口 =====
        self.rsi_window_schedule = rsi_window_schedule  # {(start_year, end_year): window}
        self.rsi_window_by_adx = rsi_window_by_adx  # {adx_threshold: window}
        self._rsi_window_caches = {}  # {window: [rsi_values]}
        self._rsi_4h_window_caches = {}  # {window: [rsi_values]}

    def on_trade_closed(self, trade: "Trade"):
        if trade.is_early_short and trade.direction == -1:
            self._last_early_short_exit_ts = trade.exit_time
        if trade.is_crash_short and trade.direction == -1:
            self._last_crash_short_exit_ts = trade.exit_time
        if trade.is_extreme_chase and trade.direction == -1:
            self._last_chase_exit_ts = trade.exit_time
            self._last_early_short_exit_ts = trade.exit_time
        if trade.reason in ("保本", "追踪止盈"):
            self._last_be_exit_ts = trade.exit_time

    def reset_cache(self):
        self._adx_cache = None
        self._pdi_cache = None
        self._ndi_cache = None
        self._ma_cache = None
        self._ma_regime_cache = None
        self._ma_fast_cache = None
        self._ma50_slope_cache = None
        self._rsi_cache = None
        self._rsi_4h_cache = None
        self._rsi_window_caches = {}
        self._rsi_4h_window_caches = {}
        self._range_cache = None
        self._rebound_cache = None
        self._early_rebound_cache = None
        self._rebound_close_cache = None
        self._chase_rebound_cache = None
        self._chase_bounce_cache = None
        self._drawdown_cache = None
        self._current_short_mult = self.short_mult
        self._last_early_short_exit_ts = 0
        self._last_crash_short_exit_ts = 0
        self._last_chase_exit_ts = 0
        self._last_be_exit_ts = 0
        self._crash_short_mode = False
        self._is_extreme_chase = False

    def _get_effective_direction(self, ts: int) -> str:
        return self.direction

    @staticmethod
    def _calc_rsi(bins, idx: int, window: int = RSI_WINDOW_DEFAULT) -> float:
        """计算 idx 处的 RSI(window)，使用最近 window 根K线的收盘价（通用，支持任意周期）"""
        closes = [b.close for b in bins[idx - window:idx + 1]]
        diffs = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
        gains = [max(d, 0) for d in diffs]
        losses = [max(-d, 0) for d in diffs]
        avg_gain = sum(gains) / len(gains)
        avg_loss = sum(losses) / len(losses)
        if avg_loss == 0:
            return 100.0 if avg_gain > 0 else 50.0
        rs = avg_gain / avg_loss
        return 100.0 - 100.0 / (1.0 + rs)

    @staticmethod
    def _precompute_adx(daily_bins, window: int = 14):
        """预计算 ADX(window)、+DI、-DI 序列（Wilder's 平滑），返回 (adx, pdi, ndi)"""
        n = len(daily_bins)
        if n < window * 2 + 1:
            return [50.0] * n, [25.0] * n, [25.0] * n

        tr_s = [0.0] * n
        pdm_s = [0.0] * n
        ndm_s = [0.0] * n
        adx = [50.0] * n
        pdi = [25.0] * n
        ndi = [25.0] * n

        tr_sum = pdm_sum = ndm_sum = 0.0
        for i in range(1, window + 1):
            hi, lo = daily_bins[i].high, daily_bins[i].low
            c_prev = daily_bins[i - 1].close
            h_prev = daily_bins[i - 1].high
            l_prev = daily_bins[i - 1].low
            tr = max(hi - lo, abs(hi - c_prev), abs(lo - c_prev))
            up = hi - h_prev
            down = l_prev - lo
            tr_sum += tr
            pdm_sum += up if up > down and up > 0 else 0
            ndm_sum += down if down > up and down > 0 else 0

        tr_s[window] = tr_sum / window
        pdm_s[window] = pdm_sum / window
        ndm_s[window] = ndm_sum / window

        for i in range(window + 1, n):
            hi, lo = daily_bins[i].high, daily_bins[i].low
            c_prev = daily_bins[i - 1].close
            h_prev = daily_bins[i - 1].high
            l_prev = daily_bins[i - 1].low
            tr = max(hi - lo, abs(hi - c_prev), abs(lo - c_prev))
            up = hi - h_prev
            down = l_prev - lo
            pdm = up if up > down and up > 0 else 0
            ndm = down if down > up and down > 0 else 0
            tr_s[i] = tr_s[i - 1] + (tr - tr_s[i - 1]) / window
            pdm_s[i] = pdm_s[i - 1] + (pdm - pdm_s[i - 1]) / window
            ndm_s[i] = ndm_s[i - 1] + (ndm - ndm_s[i - 1]) / window

        dx = [0.0] * n
        for i in range(window, n):
            if tr_s[i] > 0:
                _pdi = 100.0 * pdm_s[i] / tr_s[i]
                _ndi = 100.0 * ndm_s[i] / tr_s[i]
                pdi[i] = _pdi
                ndi[i] = _ndi
                denom = _pdi + _ndi
                if denom > 0:
                    dx[i] = 100.0 * abs(_pdi - _ndi) / denom

        dx_sum = sum(dx[window:2 * window])
        adx[2 * window - 1] = dx_sum / window
        for i in range(2 * window, n):
            adx[i] = adx[i - 1] + (dx[i] - adx[i - 1]) / window

        return adx, pdi, ndi

    @staticmethod
    def _precompute_ma(daily_bins, short_period: int, long_period: int):
        """预计算日线 MA_short 和 MA_long 序列 (SMA)，返回 (ma_short, ma_long)"""
        n = len(daily_bins)
        ma_short = [0.0] * n
        ma_long = [0.0] * n
        closes = [b.close for b in daily_bins]

        for i in range(n):
            if i >= short_period - 1:
                ma_short[i] = sum(closes[i - short_period + 1:i + 1]) / short_period
            if i >= long_period - 1:
                ma_long[i] = sum(closes[i - long_period + 1:i + 1]) / long_period
        return ma_short, ma_long

    @staticmethod
    def _precompute_rebound(daily_bins, window: int = 10):
        """预计算每日从近N日最低点的反弹幅度(%)，用于普通空单反弹过滤
        使用最低价low计算，保持原有策略行为"""
        n = len(daily_bins)
        rebound = [0.0] * n
        for i in range(window, n):
            lows = [daily_bins[j].low for j in range(i - window, i + 1)]
            recent_low = min(lows)
            if recent_low > 0:
                rebound[i] = (daily_bins[i].close - recent_low) / recent_low * 100
        return rebound

    @staticmethod
    def _precompute_drawdown(daily_bins, window: int = 20):
        """预计算每日从近N日最高点的回撤幅度(%)，用于确认下跌趋势"""
        n = len(daily_bins)
        drawdown = [0.0] * n
        for i in range(window, n):
            highs = [daily_bins[j].high for j in range(i - window, i + 1)]
            recent_high = max(highs)
            if recent_high > 0:
                drawdown[i] = (recent_high - daily_bins[i].close) / recent_high * 100
        return drawdown

    @staticmethod
    def _precompute_rebound_from_close(daily_bins, window: int = 10):
        """预计算每日从近N日收盘价最低点的反弹幅度(%)，用收盘价避免下影线插针干扰"""
        n = len(daily_bins)
        rebound = [0.0] * n
        for i in range(window, n):
            closes = [daily_bins[j].close for j in range(i - window, i + 1)]
            recent_low_close = min(closes)
            if recent_low_close > 0:
                rebound[i] = (daily_bins[i].close - recent_low_close) / recent_low_close * 100
        return rebound

    @staticmethod
    def _precompute_max_daily_bounce(daily_bins, window: int = 3):
        """预计算近N日内单日最大涨幅(%)，用于检测近期是否有大阳线反弹"""
        n = len(daily_bins)
        max_bounce = [0.0] * n
        for i in range(1, n):
            start = max(1, i - window + 1)
            bounces = []
            for j in range(start, i + 1):
                prev_close = daily_bins[j - 1].close
                if prev_close > 0:
                    chg = (daily_bins[j].close - prev_close) / prev_close * 100
                    bounces.append(chg)
            if bounces:
                max_bounce[i] = max(bounces)
        return max_bounce

    @staticmethod
    def _precompute_ma50_slope(daily_bins, ma_short: int = 50, lookback: int = 5):
        """预计算MA50斜率(近N日变化率%)，用于判断MA50是否拐头向下"""
        n = len(daily_bins)
        slope = [0.0] * n
        closes = [b.close for b in daily_bins]
        if n < ma_short + lookback:
            return slope
        ma_vals = []
        for i in range(n):
            if i >= ma_short - 1:
                ma_v = sum(closes[i - ma_short + 1:i + 1]) / ma_short
                ma_vals.append(ma_v)
            else:
                ma_vals.append(0)
        for i in range(ma_short - 1 + lookback, n):
            if ma_vals[i - lookback] > 0:
                slope[i] = (ma_vals[i] - ma_vals[i - lookback]) / ma_vals[i - lookback] * 100
        return slope

    @staticmethod
    def _precompute_rsi(daily_bins, window: int = 14):
        """预计算日线 RSI(SMA-based Cutler's version), 返回 rsi 数组"""
        n = len(daily_bins)
        rsi_arr = [50.0] * n
        if n < window + 1:
            return rsi_arr
        closes = [b.close for b in daily_bins]
        for i in range(window, n):
            chunk = closes[i - window:i + 1]
            gains = []
            losses = []
            for j in range(1, len(chunk)):
                d = chunk[j] - chunk[j - 1]
                if d > 0:
                    gains.append(d)
                    losses.append(0.0)
                else:
                    gains.append(0.0)
                    losses.append(-d)
            avg_gain = sum(gains) / len(gains)
            avg_loss = sum(losses) / len(losses)
            if avg_loss == 0:
                rsi_arr[i] = 100.0 if avg_gain > 0 else 50.0
            else:
                rs = avg_gain / avg_loss
                rsi_arr[i] = 100.0 - 100.0 / (1.0 + rs)
        return rsi_arr

    def _get_dynamic_rsi(self, timestamp: int, daily_bins: list, idx_daily: int,
                         bins_4h: list = None, idx_4h: int = None,
                         adx_value: float = None) -> float:
        """根据时间戳和ADX值获取动态RSI值（支持多窗口切换）"""
        # 确定当前使用的窗口
        current_window = self.rsi_window  # 默认
        
        # 1. 优先使用基于ADX的动态窗口
        if self.rsi_window_by_adx and adx_value is not None:
            # 按ADX阈值排序，选择第一个满足条件的窗口
            for threshold, window in sorted(self.rsi_window_by_adx.items()):
                if adx_value >= threshold:
                    current_window = window
                    break
            else:
                # 如果没有任何阈值满足，使用最小窗口
                current_window = min(self.rsi_window_by_adx.values())
        
        # 2. 如果没有ADX配置，使用基于年份的动态窗口
        elif self.rsi_window_schedule:
            from datetime import datetime
            dt = datetime.fromtimestamp(timestamp)
            year = dt.year
            for (start_year, end_year), window in self.rsi_window_schedule.items():
                if start_year <= year <= end_year:
                    current_window = window
                    break

        # 3. 根据确定的窗口获取/计算RSI
        if self.rsi_use_4h and bins_4h is not None:
            if current_window not in self._rsi_4h_window_caches:
                self._rsi_4h_window_caches[current_window] = self._precompute_rsi(bins_4h, current_window)
            cache = self._rsi_4h_window_caches[current_window]
            if idx_4h is not None and 0 <= idx_4h < len(cache):
                return cache[idx_4h]
        else:
            if current_window not in self._rsi_window_caches:
                self._rsi_window_caches[current_window] = self._precompute_rsi(daily_bins, current_window)
            cache = self._rsi_window_caches[current_window]
            if idx_daily >= current_window and idx_daily < len(cache):
                return cache[idx_daily]
        return 50.0

    def on_4h_open(self, engine: BacktestEngine, bin_1m: Bin, idx_1m: int):
        bins_1m = self.repo.bins[1]

        # 初始化空单挂单距离(默认普通距离)
        self._current_short_mult = self.short_mult
        early_short_ok = False
        self._crash_short_mode = False
        self._is_extreme_chase = False

        # 需要至少 48h 的历史数据
        if idx_1m < R_WINDOW:
            return

        # 保本/追踪止盈冷却期: 出场后N小时内不再开新仓
        if self._last_be_exit_ts > 0 and self.breakeven_cooldown_hours > 0:
            hours_since = (bin_1m.timestamp - self._last_be_exit_ts) / 3600.0
            if hours_since < self.breakeven_cooldown_hours:
                return

        # R计算: 支持两种模式
        low_48h = 0
        if self.use_pct_r:
            # 百分比R: 基于当前价格的百分比
            r = bin_1m.open * self.pct_r_value
        else:
            # 传统R: 最近48小时最高 - 最低
            window_48h = bins_1m[idx_1m - R_WINDOW:idx_1m]
            # Always anchor R to elapsed time. Full minute coverage is an
            # optional research stress policy, not a silently imposed filter.
            if self.require_complete_r_history and (window_48h[0].timestamp != bin_1m.timestamp - R_WINDOW * 60
                    or window_48h[-1].timestamp != bin_1m.timestamp - 60):
                return
            if not getattr(self.repo, 'legacy_r_window', False):
                window_48h = [b for b in window_48h if b.timestamp >= bin_1m.timestamp - R_WINDOW * 60]
            if not window_48h:
                return
            high_48h = max(b.high for b in window_48h)
            low_48h = min(b.low for b in window_48h)
            r = high_48h - low_48h

        # R太小直接过滤(无论什么情况R都不能太小)
        # 熊市自适应: 用min(r_min, bear_r_min)避免熊市中R被过早过滤
        r_min_effective = self.r_min
        if self.bear_r_min > 0:
            r_min_effective = min(self.r_min, self.bear_r_min)
        if r < r_min_effective:
            return

        # 获取日线索引（RSI 和 ADX 共用）
        daily_bins = self.repo.bins[1440]
        if not daily_bins:
            return
        current_day_start = bin_1m.timestamp - (bin_1m.timestamp % 86400)
        prev_day_ts = current_day_start - 86400
        if getattr(self.repo, 'legacy_data_timing', False):
            idx_daily = (prev_day_ts - daily_bins[0].timestamp) // 86400
        else:
            idx_daily = closed_bar_index(daily_bins, bin_1m.timestamp, 86400)
        if idx_daily < 0:
            return

        # ===== 恐慌暴跌过滤: 前一天单日跌幅超过 crash_extreme_fear_drop% 时跳过 =====
        # 极端恐慌下(如FTX/LUNA暴跌次日), 信号质量极差, 宁可错过
        if (self.crash_extreme_fear_drop < 900 and idx_daily >= 1
                and 0 <= idx_daily - 1 < len(daily_bins)):
            c_td = daily_bins[idx_daily].close
            c_ytd = daily_bins[idx_daily - 1].close
            if c_ytd > 0:
                drop_pct = (c_ytd - c_td) / c_ytd * 100.0
                if drop_pct >= self.crash_extreme_fear_drop:
                    return

        # 大户多空比过滤
        effective_dir = self._get_effective_direction(bin_1m.timestamp)

        # ===== 横盘震荡过滤: 近 trend_align_window 根日线 (最高-最低)/收盘价 < range_ratio_max → 横盘跳过 =====
        # 横盘期 R 太小/均值回归失效, 胜率低, 宁可不做
        if self.range_ratio_max < 900:
            win_start = max(0, idx_daily - self.trend_align_window + 1)
            if idx_daily >= 5 and idx_daily < len(daily_bins):
                seg = daily_bins[win_start:idx_daily + 1]
                if len(seg) >= 10:
                    h_win = max(b.high for b in seg)
                    l_win = min(b.low for b in seg)
                    c_now = daily_bins[idx_daily].close
                    if c_now > 0:
                        rr = (h_win - l_win) / c_now
                        if rr < self.range_ratio_max:
                            return

        # MA 趋势过滤: MA50 vs MA200 (金叉/死叉)
        #   MA50 > MA200 (金叉) → 牛市, 只做多 (顺势买跌)
        #   MA50 < MA200 (死叉) → 熊市, 只做空 (顺势卖涨)
        #   空单额外趋势确认: -DI > +DI(空头主导) + 局部反弹受限
        #   条件性MA过滤 (ma_filter_only_in_trend):
        #     - ADX > adx_threshold (趋势行情): 启用MA方向过滤, 只做顺势
        #     - ADX ≤ adx_threshold (震荡行情): 关闭MA过滤, 多空都做反转
        ma_slow = 0.0
        ma_fast = 0.0
        if self.use_ma:
            # 条件性MA过滤: 只在趋势行情中启用
            skip_ma_filter = False
            if self.ma_filter_only_in_trend:
                if self._adx_cache is None:
                    adx_a, pdi_a, ndi_a = self._precompute_adx(daily_bins, self.adx_window)
                    self._adx_cache = adx_a
                    self._pdi_cache = pdi_a
                    self._ndi_cache = ndi_a
                if idx_daily < len(self._adx_cache):
                    adx_val = self._adx_cache[idx_daily]
                    # 震荡行情 (ADX ≤ 阈值): 跳过MA过滤, 继续做反转
                    if adx_val <= self.adx_threshold:
                        skip_ma_filter = True

            if not skip_ma_filter:
                if self._ma_regime_cache is None:
                    self._ma_fast_cache, self._ma_regime_cache = self._precompute_ma(
                        daily_bins, self.ma_short, self.ma_regime)
                ma_slow = self._ma_regime_cache[idx_daily] if idx_daily >= self.ma_regime - 1 else 0
                ma_fast = self._ma_fast_cache[idx_daily] if idx_daily >= self.ma_short - 1 else 0
            if ma_slow > 0 and ma_fast > 0:
                if ma_fast > ma_slow:
                    # 牛市: 默认只做多，但检查"牛转熊早期空单"条件
                    # 早期空单设计原则:
                    #   1. 不追自由落体——必须等反弹后再空(去掉极端暴跌直接空的逻辑)
                    #   2. 冷却期——上次早期空单平仓后N天内不再开
                    #   3. 反弹幅度要够——不是刚暴跌就追，等真正反弹
                    #   4. 所有条件必须同时满足，宁可错过也不做错
                    early_short_ok = False
                    self._crash_short_mode = False
                    self._is_extreme_chase = False
                    if self.early_short_enable:
                        # 分别检查普通早期空单和极端追空的冷却期
                        early_cooldown_ok = True
                        chase_cooldown_ok = True
                        if self._last_early_short_exit_ts > 0:
                            days_since = (bin_1m.timestamp - self._last_early_short_exit_ts) / 86400.0
                            if days_since < self.early_short_cooldown_days:
                                early_cooldown_ok = False
                        if self._last_chase_exit_ts > 0:
                            days_since_chase = (bin_1m.timestamp - self._last_chase_exit_ts) / 86400.0
                            if days_since_chase < self.extreme_chase_cooldown_days:
                                chase_cooldown_ok = False
                        
                        if early_cooldown_ok or chase_cooldown_ok:
                            if self._adx_cache is None:
                                adx_a, pdi_a, ndi_a = self._precompute_adx(daily_bins, self.adx_window)
                                self._adx_cache = adx_a
                                self._pdi_cache = pdi_a
                                self._ndi_cache = ndi_a
                            if self._drawdown_cache is None:
                                self._drawdown_cache = self._precompute_drawdown(
                                    daily_bins, self.early_short_drawdown_window)
                            if self._rsi_cache is None:
                                self._rsi_cache = self._precompute_rsi(daily_bins, self.rsi_window)
                            if self._early_rebound_cache is None:
                                self._early_rebound_cache = self._precompute_rebound_from_close(
                                    daily_bins, self.early_short_rebound_window)
                            if self._chase_rebound_cache is None:
                                self._chase_rebound_cache = self._precompute_rebound_from_close(
                                    daily_bins, self.extreme_chase_rebound_win)
                            if self._chase_bounce_cache is None:
                                self._chase_bounce_cache = self._precompute_max_daily_bounce(
                                    daily_bins, self.extreme_chase_rebound_win)
                            pdi_v = self._pdi_cache[idx_daily] if idx_daily < len(self._pdi_cache) else 25
                            ndi_v = self._ndi_cache[idx_daily] if idx_daily < len(self._ndi_cache) else 25
                            adx_v = self._adx_cache[idx_daily] if idx_daily < len(self._adx_cache) else 0
                            dd_v = self._drawdown_cache[idx_daily] if idx_daily < len(self._drawdown_cache) else 0
                            price = daily_bins[idx_daily].close if 0 <= idx_daily < len(daily_bins) else 0
                            rsi_v = self._rsi_cache[idx_daily] if idx_daily < len(self._rsi_cache) else 50
                            early_reb_v = self._early_rebound_cache[idx_daily] if idx_daily < len(self._early_rebound_cache) else 0
                            chase_reb_v = self._chase_rebound_cache[idx_daily] if idx_daily < len(self._chase_rebound_cache) else 0
                            chase_bounce_v = self._chase_bounce_cache[idx_daily] if idx_daily < len(self._chase_bounce_cache) else 0
                            di_margin = ndi_v - pdi_v
                            
                            prev_close = daily_bins[idx_daily - 1].close if idx_daily > 0 else price
                            is_down_day = price <= prev_close
                            
                            chase_ok = (chase_cooldown_ok and
                                        self.extreme_chase_enable and
                                        adx_v >= self.extreme_chase_adx_min and
                                        di_margin >= self.extreme_chase_di_margin and
                                        price < ma_fast and
                                        ndi_v > pdi_v and
                                        dd_v >= self.extreme_chase_min_drawdown and
                                        chase_reb_v <= self.extreme_chase_max_rebound and
                                        chase_bounce_v <= self.extreme_chase_max_bounce and
                                        is_down_day and
                                        self.extreme_chase_rsi_min <= rsi_v <= self.extreme_chase_rsi_max)
                            
                            if chase_ok:
                                rt_rebound_pct = (bin_1m.open - low_48h) / low_48h * 100 if low_48h > 0 else 999
                                if rt_rebound_pct > self.extreme_chase_rt_max_rebound:
                                    chase_ok = False
                                else:
                                    self._is_extreme_chase = True
                                    early_short_ok = True
                                    self._current_short_mult = self.extreme_chase_mult
                            elif early_cooldown_ok:
                                # 普通早期空单: ADX≥30 + DI差≥20 + 回撤≥15% + RSI[40,62] + 反弹[2,15]%
                                base_ok = (adx_v >= self.early_short_adx_min and
                                           di_margin >= self.early_short_di_margin and
                                           price < ma_fast and
                                           ndi_v > pdi_v and
                                           dd_v >= self.early_short_min_drawdown and
                                           self.early_short_rsi_min <= rsi_v <= self.early_short_rsi_max)
                                
                                if base_ok and (self.early_short_min_rebound <= early_reb_v <= self.early_short_max_rebound):
                                    early_short_ok = True
                                    self._current_short_mult = self.early_short_mult
                    
                    if early_short_ok:
                        # 牛转熊早期: 允许做空(不做多)
                        if effective_dir == "buy":
                            return
                        effective_dir = "sell"
                    else:
                        # 正常牛市: 只做多
                        if effective_dir == "sell":
                            return
                        effective_dir = "buy"
                elif ma_fast < ma_slow:
                    if effective_dir == "buy":
                        return
                    
                    # 空单基础质量过滤(三模式):
                    # A.普通空单(原逻辑): -DI>+DI + low-based反弹≤max_rebound (在低点附近空)
                    # A2.逢高做空(short_min_rebound>0): 反弹≥min_rebound才空,放宽DI过滤
                    #    反弹时+DI可能暂时>-DI,但MA50<MA200仍为熊市,逢高做空更安全
                    # B.崩盘空单: DI差≥15 + 回撤≥15% + close-based反弹≤3% + RSI[38,48]
                    #   只在真正自由落体的崩盘行情中触发(如2025年12月RSI=40-44的深熊)
                    self._crash_short_mode = False
                    if self.short_use_trend_filter:
                        if self._adx_cache is None:
                            adx_a, pdi_a, ndi_a = self._precompute_adx(daily_bins, self.adx_window)
                            self._adx_cache = adx_a
                            self._pdi_cache = pdi_a
                            self._ndi_cache = ndi_a
                        if self._rebound_cache is None:
                            self._rebound_cache = self._precompute_rebound(
                                daily_bins, self.short_rebound_window)
                        if self._drawdown_cache is None:
                            self._drawdown_cache = self._precompute_drawdown(
                                daily_bins, self.early_short_drawdown_window)
                        pdi_v = self._pdi_cache[idx_daily] if idx_daily < len(self._pdi_cache) else 25
                        ndi_v = self._ndi_cache[idx_daily] if idx_daily < len(self._ndi_cache) else 25
                        reb_v = self._rebound_cache[idx_daily] if idx_daily < len(self._rebound_cache) else 0
                        dd_v = self._drawdown_cache[idx_daily] if idx_daily < len(self._drawdown_cache) else 0

                        di_margin = ndi_v - pdi_v

                        # 逢高做空模式: 需要反弹后才做空(不在底部空,等反弹后逢高空)
                        # 保留DI过滤(-DI>+DI确认空头主导),但放宽反弹要求
                        if self.short_min_rebound > 0:
                            if self.short_require_di_bear and ndi_v <= pdi_v:
                                return
                            normal_ok = (reb_v >= self.short_min_rebound and reb_v <= self.short_max_rebound)
                        elif self.short_require_di_bear and ndi_v <= pdi_v:
                            return
                        else:
                            normal_ok = (reb_v <= self.short_max_rebound)

                        crash_ok = False
                        if self.crash_short_enable and di_margin >= self.crash_short_di_margin and dd_v >= self.crash_min_drawdown:
                            cooldown_ok = True
                            if self._last_crash_short_exit_ts > 0:
                                days_since = (bin_1m.timestamp - self._last_crash_short_exit_ts) / 86400
                                if days_since < self.crash_short_cooldown_days:
                                    cooldown_ok = False
                            if cooldown_ok:
                                if self._rebound_close_cache is None:
                                    self._rebound_close_cache = self._precompute_rebound_from_close(
                                        daily_bins, self.short_rebound_window)
                                reb_c = self._rebound_close_cache[idx_daily] if idx_daily < len(self._rebound_close_cache) else 0
                                if reb_c <= self.crash_max_rebound_close:
                                    crash_ok = True
                        
                        if not normal_ok and not crash_ok:
                            return
                        self._crash_short_mode = crash_ok
                    
                    # 计算空单挂单距离
                    if self._crash_short_mode:
                        self._current_short_mult = self.crash_short_mult
                    elif self.strong_short_enable and self._adx_cache is not None and idx_daily < len(self._adx_cache):
                        adx_v = self._adx_cache[idx_daily]
                        if adx_v >= self.strong_short_adx_thresh:
                            self._current_short_mult = self.strong_short_mult
                        else:
                            self._current_short_mult = self.short_mult
                    else:
                        self._current_short_mult = self.short_mult
                    
                    # ===== 熊市自适应覆盖 =====
                    # 熊市(MA50<MA200)时, 用更激进的参数: 更小的SHORT_MULT和R_MIN
                    bear_mode = ma_fast < ma_slow
                    if bear_mode and self.bear_short_mult > 0:
                        self._current_short_mult = self.bear_short_mult
                    # 熊市TP自适应: 用bear_tp_mult代替short_tp_mult
                    if bear_mode and self.bear_tp_mult > 0:
                        self.short_tp_mult = self.bear_tp_mult
                    
                    effective_dir = "sell"

        allow_buy = effective_dir in ("both", "buy")
        allow_sell = effective_dir in ("both", "sell")
        is_early_short = early_short_ok

        # R 波幅上限检查(根据交易类型应用不同上限)
        #   普通交易: R ∈ [r_min, r_max] (=250)
        #   崩盘空单: R ∈ [r_min, crash_short_r_max] (=800)
        #   极端追空: R ∈ [r_min, extreme_chase_r_max] (=800, 金叉期大暴跌)
        #   普通早期空单: R ∈ [r_min, early_short_r_max] (=800)
        if self._is_extreme_chase:
            r_max_to_use = self.extreme_chase_r_max
        elif is_early_short:
            r_max_to_use = self.early_short_r_max
        elif self._crash_short_mode:
            r_max_to_use = self.crash_short_r_max
        else:
            r_max_to_use = self.r_max
        if r > r_max_to_use:
            return

        # ADX 趋势过滤
        #   多单: ADX > adx_threshold → 强趋势，均值回归买跌失效，跳过做多
        #   空单: ADX不拦截(熊市中ADX越高=下跌趋势越强=做空越安全)
        #   ADX_MIN_THRESHOLD: ADX低于此值时不交易(横盘期过滤)
        adx_val = 0.0
        if self.use_adx:
            if 0 <= idx_daily < len(daily_bins):
                if self._adx_cache is None:
                    adx_a, pdi_a, ndi_a = self._precompute_adx(daily_bins, self.adx_window)
                    self._adx_cache = adx_a
                    self._pdi_cache = pdi_a
                    self._ndi_cache = ndi_a
                if idx_daily < len(self._adx_cache):
                    adx_val = self._adx_cache[idx_daily]
                    # ADX最小值过滤: 横盘期不交易 (完全跳过, 与ETH原始基准一致)
                    if self.adx_min_threshold > 0 and adx_val < self.adx_min_threshold:
                        return
                    # ADX上限过滤: ADX过高=趋势末期延伸过度, 多空都跳过避免末期追入
                    if adx_val > self.adx_max:
                        return
                    # 多单ADX上限过滤 (原有ETH逻辑): ADX太高=趋势太猛=末期=不要追入
                    if allow_buy and adx_val > self.adx_threshold:
                        allow_buy = False
                    # ===== ±DI反向强势过滤 =====
                    # 多单时 -DI太高(空头强势) → 不做多
                    if (allow_buy and self.ndi_max_for_long < 900
                            and idx_daily < len(self._ndi_cache)):
                        ndi_v = self._ndi_cache[idx_daily]
                        if ndi_v > self.ndi_max_for_long:
                            allow_buy = False
                    # 空单时 +DI太高(多头强势) → 不做空 (早期空单/崩盘空单/极端追空已独立判断, 不拦截)
                    if (allow_sell and self.pdi_max_for_short < 900
                            and not is_early_short and not self._is_extreme_chase
                            and not self._crash_short_mode
                            and idx_daily < len(self._pdi_cache)):
                        pdi_v = self._pdi_cache[idx_daily]
                        if pdi_v > self.pdi_max_for_short:
                            allow_sell = False

        # MA50斜率过滤: MA斜率向下时禁止做多; MA斜率过高(暴涨陡峭)时也禁止做多(趋势末期追入)
        in_bull_market = ma_fast > ma_slow if ma_slow > 0 and ma_fast > 0 else False
        # MA斜率(下限+上限)缓存都需要
        slope_v = 0.0
        need_slope_cache = (self.ma_slope_long_filter and allow_buy) or (self.ma_slope_max < 900 and allow_buy)
        if need_slope_cache:
            if self._ma50_slope_cache is None:
                self._ma50_slope_cache = self._precompute_ma50_slope(daily_bins, self.ma_short)
            slope_v = self._ma50_slope_cache[idx_daily] if idx_daily < len(self._ma50_slope_cache) else 0
        # MA斜率向下时禁止做多 (原逻辑, 过滤下跌趋势中的做多)
        if self.ma_slope_long_filter and allow_buy and slope_v < self.ma_slope_long_thresh:
            allow_buy = False
        # ===== MA斜率上限: MA斜率过高(暴涨太陡)禁止做多, 避免末期追高 =====
        if self.ma_slope_max < 900 and allow_buy and slope_v > self.ma_slope_max:
            allow_buy = False

        # RSI 过滤: 多空独立区间，互不影响
        #   多单RSI(use_rsi): 牛市回调买跌，RSI从高位回落
        #   空单RSI(use_short_rsi): 熊市反弹卖涨，RSI从低位反弹
        #   早期空单/极端追空/崩盘空单: 已在MA判断中检查过独立RSI区间，此处跳过普通空单RSI检查
        #   ===== 动态RSI窗口支持 =====
        if self.use_rsi or self.use_short_rsi or self.rsi_extreme_skip_long < 900 or self.rsi_extreme_skip_short > 1:
            rsi_val = 50.0
            # ===== 准备4h数据 (如果需要) =====
            bins_4h_for_dynamic = None
            idx_4h_for_dynamic = None
            if self.rsi_use_4h or self.rsi_window_schedule:
                bins_4h_for_dynamic = self.repo.bins[240]
                if bins_4h_for_dynamic and len(bins_4h_for_dynamic) > 2:
                    if getattr(self.repo, 'legacy_data_timing', False):
                        idx_4h_for_dynamic = max(0, min(
                            (bin_1m.timestamp - bins_4h_for_dynamic[0].timestamp) // 14400,
                            len(bins_4h_for_dynamic) - 1) - 1)
                    else:
                        idx_4h_for_dynamic = closed_bar_index(bins_4h_for_dynamic, bin_1m.timestamp, 14400)

            # ===== 使用动态RSI获取方法 (传入ADX值用于动态窗口选择) =====
            rsi_val = self._get_dynamic_rsi(
                bin_1m.timestamp, daily_bins, idx_daily,
                bins_4h=bins_4h_for_dynamic, idx_4h=idx_4h_for_dynamic,
                adx_value=adx_val if self.rsi_window_by_adx else None
            )

            # 日线RSI模式下，如果窗口不够则禁止做多
            if not self.rsi_use_4h and not self.rsi_window_schedule:
                current_w = self.rsi_window
                if idx_daily < current_w:
                    allow_buy = False

            # ===== RSI 区间过滤 (多空独立) =====
            if self.use_rsi and allow_buy:
                if not (self.rsi_min <= rsi_val <= self.rsi_max):
                    allow_buy = False
            if self.use_short_rsi and allow_sell and not is_early_short and not self._is_extreme_chase:
                if self._crash_short_mode:
                    if not (self.crash_short_rsi_min <= rsi_val <= self.crash_short_rsi_max):
                        allow_sell = False
                else:
                    if not (self.short_rsi_min <= rsi_val <= self.short_rsi_max):
                        allow_sell = False
            # ===== RSI 极端跳过 (超极端值, 趋势尾声/反转点, 宁可不做) =====
            if allow_buy and self.rsi_extreme_skip_long < 900:
                if rsi_val >= self.rsi_extreme_skip_long:
                    allow_buy = False
            if allow_sell and self.rsi_extreme_skip_short > 1:
                if rsi_val <= self.rsi_extreme_skip_short:
                    allow_sell = False

        open_price = bin_1m.open
        ts = bin_1m.timestamp

        # 资金费率极端值过滤:
        #   FR极端负值(空头过度拥挤)→容易轧空→禁止做空
        #   FR极端正值(多头过度拥挤)→但强趋势中FR高=趋势强,不做过滤(long_fr_max_thresh默认极高)
        if self.use_fr_filter:
            current_fr = self.repo.get_funding_rate(ts)
            if allow_sell and current_fr < self.short_fr_min_thresh:
                allow_sell = False
            if allow_buy and current_fr > self.long_fr_max_thresh:
                allow_buy = False

        # ===== 🆕 大户多空比 (LSR) 过滤器 =====
        # 逻辑: 开单前检查 top_lsr_size (= top_long_size / top_short_size)
        #   - lsr > 1 → 大户偏多持仓; lsr < 1 → 大户偏空持仓
        #   - 过滤掉与大户方向相反的交易 (避免逆势被大户收割)
        # 保护: 不过滤 early_short / crash_short / extreme_chase (那些有独立入场条件)
        if self.use_lsr_filter:
            current_lsr = self.repo.get_lsr(ts)
            # get_lsr 返回 1.0 通常意味着没有 LSR 数据 → 跳过避免误过滤
            has_lsr = (current_lsr != 1.0 or len(self.repo._lsr_data) > 0)
            if has_lsr:
                # --- 水平阈值过滤 ---
                if allow_buy and current_lsr < self.lsr_long_skip_below:
                    allow_buy = False
                if (allow_sell and not is_early_short
                        and not self._crash_short_mode and not self._is_extreme_chase
                        and current_lsr > self.lsr_short_skip_above):
                    allow_sell = False
                # --- 变化率过滤 (大户正在往某侧加仓) ---
                if self.lsr_delta_hours > 0:
                    past_ts = ts - self.lsr_delta_hours * 3600
                    past_lsr = self.repo.get_lsr(past_ts)
                    delta = current_lsr - past_lsr
                    if allow_buy and delta < self.lsr_delta_long_skip_below:
                        allow_buy = False
                    if (allow_sell and not is_early_short
                            and not self._crash_short_mode and not self._is_extreme_chase
                            and delta > self.lsr_delta_short_skip_above):
                        allow_sell = False

        # ===== 🔥 新增: 只允许 MA_SHORT < MA_LONG (死叉) 时做空 (SHORT_ONLY_BELOW_MA) =====
        # 因子挖掘发现: SOL亏损做空 100% 在 MA20>MA60 金叉牛市
        # 只有 MA短 < MA长 (死叉/下跌趋势) 时才允空, 避免上涨趋势里逆势做空被打爆
        if allow_sell and self.short_only_below_ma:
            # 独立预计算 MA_SHORT / MA_LONG 序列 (不依赖 USE_MA 开关)
            if self._short_filter_ma_cache is None:
                n = len(daily_bins)
                closes_arr = [b.close for b in daily_bins]
                ms_series = [0.0] * n
                ml_series = [0.0] * n
                ms = self.short_filter_ma_short
                ml = self.short_filter_ma_long
                for i in range(n):
                    if i >= ms - 1:
                        ms_series[i] = sum(closes_arr[i - ms + 1:i + 1]) / ms
                    if i >= ml - 1:
                        ml_series[i] = sum(closes_arr[i - ml + 1:i + 1]) / ml
                self._short_filter_ma_cache = (ms_series, ml_series)
            ms_series, ml_series = self._short_filter_ma_cache
            idx_d = idx_daily if idx_daily < len(ms_series) else len(ms_series) - 1
            ms_v = ms_series[idx_d]
            ml_v = ml_series[idx_d]
            # MA短 > MA长 = 金叉牛市 → 禁止做空
            if ms_v > 0 and ml_v > 0 and ms_v > ml_v:
                allow_sell = False

        # 限价多单: open - R * long_mult (均值回归) 或 open + R * long_mult (趋势跟踪)
        if allow_buy:
            if self.breakout_mode:
                engine.place_limit_order(1, open_price + r * self.long_mult, r, ts, idx_1m,
                                         stop_order=True)
            else:
                engine.place_limit_order(1, open_price - r * self.long_mult, r, ts, idx_1m)

        # 限价空单: open + R * short_mult (均值回归) 或 open - R * short_mult (趋势跟踪)
        if allow_sell:
            sl_override = self.extreme_chase_sl_mult if self._is_extreme_chase else 0.0
            # ===== 熊市自动突破做空: auto_breakout_bear=True 且 MA50<MA200 =====
            # 趋势市场用breakdown而非均值回归, 跌破就卖
            use_breakout_short = (self.breakout_mode or
                                  (self.auto_breakout_bear and ma_fast < ma_slow))
            if use_breakout_short:
                # 使用 SHORT_BREAKOUT_MULT (更小的挂单距离, 贴价追空)
                effective_short_mult = self.short_breakout_mult if self.auto_breakout_bear else self._current_short_mult
                engine.place_limit_order(-1, open_price - r * effective_short_mult, r, ts, idx_1m,
                                         is_early_short=is_early_short and not self._is_extreme_chase,
                                         is_crash_short=self._crash_short_mode,
                                         is_extreme_chase=self._is_extreme_chase,
                                         sl_mult_override=sl_override,
                                         stop_order=True)
            else:
                engine.place_limit_order(-1, open_price + r * self._current_short_mult, r, ts, idx_1m,
                                         is_early_short=is_early_short and not self._is_extreme_chase,
                                         is_crash_short=self._crash_short_mode,
                                         is_extreme_chase=self._is_extreme_chase,
                                         sl_mult_override=sl_override)


# ======================================================================
if __name__ == "__main__":
    from datetime import datetime
    DATA_START = datetime(2020, 1, 1, 8, 0, tzinfo=BJ_TZ)
    DATA_END   = datetime(2026, 6, 30, 23, 59, tzinfo=BJ_TZ)
    
    start_ts = int(DATA_START.timestamp())
    end_ts   = int(DATA_END.timestamp())

    repo = DataRepository()
    repo.load(start_ts, end_ts)

    strategy = VolatilityStrategy()
    engine = BacktestEngine()

    metrics = engine.run(repo, strategy)
    engine.print_report(metrics)

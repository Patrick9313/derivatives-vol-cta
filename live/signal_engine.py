# -*- coding: utf-8 -*-
"""
实盘信号引擎 — 完全复刻回测 VolatilityStrategy.__call__() 的信号计算
核心目标：实盘挂单 = 回测中同一K线下的 place_limit_order()
包括：
  - 48h振幅 R = max(high_48h, close - min(low_48h, open_48h))
  - R ∈ [r_min, r_max] 的严格过滤
  - 日内+日内+4h级别 ADX / +DI/-DI 计算
  - MA长短均线 (金叉牛/熊判断、斜率过滤)
  - RSI 日线或4H
  - FR过滤
  - SHORT_ONLY_BELOW_MA (SOL专项)
  - BreakoutMode 挂单方向
"""
import os, sys, math
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from typing import List, Optional, Tuple, Dict, Any
from data_pipe import LiveDataPipe, Bin

# --- 回测引擎的指标函数 (从 backtest.py 原样移植, 保持公式完全一致) ---

def sma(values: List[float], window: int) -> List[float]:
    n = len(values)
    out = [0.0] * n
    if window <= 0 or n < window:
        return out
    s = sum(values[:window])
    out[window - 1] = s / window
    for i in range(window, n):
        s += values[i] - values[i - window]
        out[i] = s / window
    return out

def ema(values: List[float], span: int) -> List[float]:
    """Wilder EMA 用于 DI 计算 (和 Talib ADX Wilder 方法一致)"""
    n = len(values)
    out = [0.0] * n
    if span <= 0 or n == 0:
        return out
    alpha = 1.0 / span
    out[0] = values[0]
    for i in range(1, n):
        out[i] = alpha * values[i] + (1 - alpha) * out[i - 1]
    return out

def compute_adx_pdi_ndi(bins_daily: List[Bin], window: int = 14) -> Tuple[List[float], List[float], List[float]]:
    """
    完全复刻 Wilder ADX: TR / +DM / -DM EMA(window) → DI+ / DI- → ADX
    """
    n = len(bins_daily)
    if n < 2:
        return ([], [], [])
    tr = [0.0] * n
    plus_dm = [0.0] * n
    minus_dm = [0.0] * n
    for i in range(1, n):
        prev = bins_daily[i-1]
        cur  = bins_daily[i]
        h, l, pc = cur.high, cur.low, prev.close
        # TR = max(h-l, |h-pc|, |l-pc|)
        tr[i] = max(h - l, abs(h - pc), abs(l - pc))
        up = h - prev.high
        dn = prev.low - l
        if up > dn and up > 0:
            plus_dm[i] = up
        if dn > up and dn > 0:
            minus_dm[i] = dn
    # Wilder EMA
    tr_s = ema(tr, window)
    pdm_s = ema(plus_dm, window)
    mdm_s = ema(minus_dm, window)
    pdi_list = [0.0] * n
    ndi_list = [0.0] * n
    dx_list = [0.0] * n
    for i in range(n):
        if tr_s[i] > 0:
            pdi_list[i] = (pdm_s[i] / tr_s[i]) * 100.0
            ndi_list[i] = (mdm_s[i] / tr_s[i]) * 100.0
            s_ = pdi_list[i] + ndi_list[i]
            dx_list[i] = (abs(pdi_list[i] - ndi_list[i]) / s_ * 100.0) if s_ > 0 else 0.0
    adx = ema(dx_list, window)
    return (adx, pdi_list, ndi_list)

def compute_rsi(closes: List[float], window: int = 14) -> List[float]:
    n = len(closes)
    if n <= window:
        return [50.0] * n
    gains = [0.0] * n
    losses = [0.0] * n
    for i in range(1, n):
        diff = closes[i] - closes[i-1]
        if diff > 0:
            gains[i] = diff
        elif diff < 0:
            losses[i] = -diff
    avg_g = sum(gains[1:window+1]) / window
    avg_l = sum(losses[1:window+1]) / window
    out = [50.0] * n
    if avg_g + avg_l > 0:
        rs = avg_g / avg_l if avg_l > 0 else 1e9
        out[window] = 100 - 100 / (1 + rs)
    for i in range(window + 1, n):
        avg_g = (avg_g * (window - 1) + gains[i]) / window
        avg_l = (avg_l * (window - 1) + losses[i]) / window
        rs = avg_g / avg_l if avg_l > 0 else 1e9
        out[i] = 100 - 100 / (1 + rs)
    return out

# ========== 48h R 值 (和回测 backtest.py L26+L1697-1701 严格一致) ==========
# backtest 定义基线:
#   R_WINDOW = 2880  (最近 2880 根 1m = 严格 48 小时)
#   window_48h = bins_1m[idx - R_WINDOW : idx]
#   r = max(b.high for b in window_48h) - min(b.low for b in window_48h)
#   —— 单分量 a, 严格 48h 滑窗, 不引入 "前天日线 open" 做锚 (会放大 R).
# 绝对约束 (用户明确不可改): BTC/ETH/SOL 三策略的 R_MIN / R_MAX 阈值 任何情况下都不允许修改.
R_WINDOW = 2880

def compute_R_48h_strict(bins_1m: List[Any]) -> float:
    """和回测完全一致的 严格 48h R 口径: 最近 2880 根 1m 的 max(high) - min(low)

    数据前提 (由 DB sync + 实时回写 保证): 最近 2880 根 1m timestamp 严格连续,
    相邻差 == 60s, 否则 R 的 48h 语义失真. 若不足 2880 根 返回 0.
    """
    if not bins_1m or len(bins_1m) < R_WINDOW:
        return 0.0
    tail = bins_1m[-R_WINDOW:]     # 不切片 创建新列表? 实测 Python slice list of 2880 非常快 (<1ms)
    h = tail[0].high
    l = tail[0].low
    for b in tail:
        bh = b.high; bl = b.low
        if bh > h: h = bh
        if bl < l: l = bl
    return h - l

# ========== 实盘信号引擎 ==========
class LiveSignalEngine:
    """
    给定一个品种的 DataPipe + 策略参数，计算每一时刻挂限价单的 [方向, 价格]。
    不做任何下单，只返回 "应该挂什么单" 的结构化结果。
    """
    def __init__(self, symbol: str, cfg, data_pipe: LiveDataPipe):
        self.symbol = symbol
        self.cfg = cfg
        self.pipe = data_pipe
        self._cache_daily_len = 0
        self._cache_4h_len = 0
        # 缓存指标，日周期长度变了再重算
        self._adx: Optional[List[float]] = None
        self._pdi: Optional[List[float]] = None
        self._ndi: Optional[List[float]] = None
        self._ma_short: Optional[List[float]] = None
        self._ma_long: Optional[List[float]] = None
        self._ma_regime: Optional[List[float]] = None
        self._ma_slope: Optional[List[float]] = None
        self._rsi_daily: Optional[List[float]] = None
        self._rsi_4h: Optional[List[float]] = None
        self._sf_ma_short: Optional[List[float]] = None   # SHORT_ONLY_BELOW_MA 独立MA
        self._sf_ma_long: Optional[List[float]] = None

    def _recompute_if_needed(self, daily_bins, bins_4h):
        # 日常指标缓存
        if len(daily_bins) != self._cache_daily_len:
            closes = [b.close for b in daily_bins]
            n = len(closes)
            # MA
            self._ma_short  = sma(closes, self.cfg.MA_SHORT)
            self._ma_long   = sma(closes, self.cfg.MA_LONG)
            self._ma_regime = sma(closes, self.cfg.MA_REGIME)
            # MA slope (一阶差分, 用 short 周期)
            if self.cfg.MA_SHORT and n >= self.cfg.MA_SHORT + 1:
                self._ma_slope = [0.0] * n
                for i in range(self.cfg.MA_SHORT, n):
                    ref = closes[i - self.cfg.MA_SHORT]
                    if ref > 0:
                        self._ma_slope[i] = (closes[i] - ref) / ref
                    else:
                        self._ma_slope[i] = 0.0
            else:
                self._ma_slope = [0.0] * n
            # ADX
            adx_w = self.cfg.ADX_WINDOW or 14
            self._adx, self._pdi, self._ndi = compute_adx_pdi_ndi(daily_bins, adx_w)
            # RSI(日)
            self._rsi_daily = compute_rsi(closes, self.cfg.RSI_WINDOW or 14)
            # SHORT_ONLY_BELOW_MA 独立MA
            if getattr(self.cfg, 'SHORT_ONLY_BELOW_MA', False):
                ms = getattr(self.cfg, 'SHORT_FILTER_MA_SHORT', 20)
                ml = getattr(self.cfg, 'SHORT_FILTER_MA_LONG', 60)
                self._sf_ma_short = sma(closes, ms)
                self._sf_ma_long = sma(closes, ml)
            else:
                self._sf_ma_short = self._sf_ma_long = None
            self._cache_daily_len = n

        if bins_4h and len(bins_4h) != self._cache_4h_len:
            closes_4h = [b.close for b in bins_4h]
            self._rsi_4h = compute_rsi(closes_4h, self.cfg.RSI_WINDOW or 14)
            self._cache_4h_len = len(bins_4h)

    def evaluate(self, now_ts: int) -> Dict[str, Any]:
        """
        返回当前应挂的订单列表 (零或一张多单+零或一张空单, 视方向配置)：
        {
          "symbol": "BTC",
          "open_ref": 最新1m open或last_close,
          "R": 48h振幅,
          "idx_daily": 日线索引,
          "orders": [
            {"direction": 1, "price": xxx, "R": R, "type": "limit_stop" if breakout else "limit"},
          ],
          "allow_buy": True, "allow_sell": False,
          "ADX": val, "RSI": val, "MA_short": ...,
          "skip_reasons": ["R out of range", ...]
        }
        """
        daily_bins = self.pipe.get_bins(1440)
        bins_4h    = self.pipe.get_bins(240)
        bins_1m    = self.pipe.get_bins(1)
        if not daily_bins or not bins_1m:
            return {"symbol": self.symbol, "orders": [], "skip_reasons": ["no data"]}

        self._recompute_if_needed(daily_bins, bins_4h)

        last_bin_1m = bins_1m[-1]
        open_ref = last_bin_1m.open
        last_close_1m = last_bin_1m.close

        # 日线索引 = today 00:00 bar = 以最近1440bar收盘作为index-1的结束（和回测一致）
        # 回测中 daily_bins[-1] = 昨天收盘/今天收盘，idx_daily = len-1，用昨天/今天的完整日进行过滤
        idx_daily = len(daily_bins) - 1

        # 48h R — 严格 和 回测 backtest.py 完全一致:
        #   最近 2880 根 1m 滑窗 max(high) - min(low), 单分量 a.
        # 数据前提: DB 连续到最新 minute, 最近 2880 根 diff={60},
        #   由 portfolio_engine._init_symbols 启动时 sync_db_from_gate + LiveDataPipe 实时回写 保障.
        R = compute_R_48h_strict(bins_1m)

        # MA牛熊
        ma_s = self._ma_short[idx_daily] if self._ma_short and idx_daily < len(self._ma_short) else 0.0
        ma_l = self._ma_long[idx_daily]  if self._ma_long  and idx_daily < len(self._ma_long)  else 0.0
        in_bull = (ma_s > ma_l) and ma_s > 0 and ma_l > 0

        # 方向
        cfg = self.cfg
        effective_dir = cfg.DIRECTION  # 'both' / 'buy' / 'sell'
        if cfg.USE_MA and cfg.MA_REGIME:
            ma_r = self._ma_regime[idx_daily] if (self._ma_regime and idx_daily < len(self._ma_regime)) else 0.0
            if ma_s > 0 and ma_r > 0:
                if ma_s > ma_r:
                    if effective_dir == "both": effective_dir = "buy"
                else:
                    if effective_dir == "both": effective_dir = "sell"
        allow_buy = effective_dir in ("both", "buy")
        allow_sell = effective_dir in ("both", "sell")
        skip_reasons = []

        # R 过滤
        if R < cfg.R_MIN or R > cfg.R_MAX:
            skip_reasons.append(f"R out of range ({R:.3f} not in [{cfg.R_MIN}, {cfg.R_MAX}])")
            return {"symbol": self.symbol, "orders": [], "skip_reasons": skip_reasons, "R": R,
                    "idx_daily": idx_daily, "open_ref": open_ref, "in_bull": in_bull}

        # ADX
        adx_v = 0.0
        if cfg.USE_ADX:
            if self._adx and idx_daily < len(self._adx):
                adx_v = self._adx[idx_daily]
            if cfg.ADX_MIN_THRESHOLD and adx_v < cfg.ADX_MIN_THRESHOLD:
                skip_reasons.append(f"ADX<min ({adx_v:.1f} < {cfg.ADX_MIN_THRESHOLD})")
                return {"symbol": self.symbol, "orders": [], "skip_reasons": skip_reasons,
                        "R": R, "ADX": adx_v, "open_ref": open_ref, "idx_daily": idx_daily}
            if cfg.ADX_MAX and adx_v > cfg.ADX_MAX:
                skip_reasons.append(f"ADX>max ({adx_v:.1f} > {cfg.ADX_MAX})")
                return {"symbol": self.symbol, "orders": [], "skip_reasons": skip_reasons,
                        "R": R, "ADX": adx_v, "open_ref": open_ref, "idx_daily": idx_daily}
            if allow_buy and adx_v > cfg.ADX_THRESHOLD:
                allow_buy = False
                skip_reasons.append("多单ADX>阈值禁买")
            # NDI_MAX_FOR_LONG / PDI_MAX_FOR_SHORT
            if allow_buy and getattr(cfg, 'NDI_MAX_FOR_LONG', 999) < 900:
                if self._ndi and idx_daily < len(self._ndi) and self._ndi[idx_daily] > cfg.NDI_MAX_FOR_LONG:
                    allow_buy = False
                    skip_reasons.append("多单-NDI>max")
            if allow_sell and getattr(cfg, 'PDI_MAX_FOR_SHORT', 999) < 900:
                if self._pdi and idx_daily < len(self._pdi) and self._pdi[idx_daily] > cfg.PDI_MAX_FOR_SHORT:
                    allow_sell = False
                    skip_reasons.append("空单+PDI>max")

        # MA斜率过滤
        slope_v = 0.0
        if self._ma_slope and idx_daily < len(self._ma_slope):
            slope_v = self._ma_slope[idx_daily]
        if getattr(cfg, 'MA_SLOPE_LONG_FILTER', False) and allow_buy:
            thresh = getattr(cfg, 'MA_SLOPE_LONG_THRESH', 0)
            if slope_v < thresh:
                allow_buy = False
                skip_reasons.append("多单MA斜率<下限")
        slopemax = getattr(cfg, 'MA_SLOPE_MAX', 999)
        if slopemax < 900 and allow_buy and slope_v > slopemax:
            allow_buy = False
            skip_reasons.append("多单MA斜率>上限")

        # RSI
        rsi_v = 50.0
        if cfg.RSI_USE_4H and self._rsi_4h:
            rsi_v = self._rsi_4h[-1] if self._rsi_4h else 50.0
        elif self._rsi_daily:
            rsi_v = self._rsi_daily[idx_daily] if idx_daily < len(self._rsi_daily) else 50.0
        if cfg.USE_RSI and allow_buy:
            if not (cfg.RSI_MIN <= rsi_v <= cfg.RSI_MAX):
                allow_buy = False
                skip_reasons.append(f"RSI禁买({rsi_v:.1f}不在[{cfg.RSI_MIN},{cfg.RSI_MAX}])")
        if cfg.USE_SHORT_RSI and allow_sell:
            if not (cfg.SHORT_RSI_MIN <= rsi_v <= cfg.SHORT_RSI_MAX):
                allow_sell = False
                skip_reasons.append(f"RSI禁卖({rsi_v:.1f}不在[{cfg.SHORT_RSI_MIN},{cfg.SHORT_RSI_MAX}])")
        rsi_esl = getattr(cfg, 'RSI_EXTREME_SKIP_LONG', 999)
        if allow_buy and rsi_esl < 900 and rsi_v >= rsi_esl:
            allow_buy = False
            skip_reasons.append("RSI极端跳过买")
        rsi_ess = getattr(cfg, 'RSI_EXTREME_SKIP_SHORT', 0)
        if allow_sell and rsi_ess > 1 and rsi_v <= rsi_ess:
            allow_sell = False
            skip_reasons.append("RSI极端跳过卖")

        # FR过滤
        if cfg.USE_FR_FILTER:
            fr = self.pipe.get_funding_rate(now_ts)
            if allow_sell and fr < cfg.SHORT_FR_MIN_THRESH:
                allow_sell = False
                skip_reasons.append(f"FR<下限({fr:.4f}<{cfg.SHORT_FR_MIN_THRESH:.4f})禁卖")
            if allow_buy and fr > cfg.LONG_FR_MAX_THRESH:
                allow_buy = False
                skip_reasons.append(f"FR>上限({fr:.4f}>{cfg.LONG_FR_MAX_THRESH:.4f})禁买")

        # ==================================================================
        #  🔥 大户持仓多空比 (LSR) 过滤器  (完全复刻回测 backtest.py L2131-L2158)
        #  数据: self.pipe.get_lsr(ts) → <=ts 最近的 top_lsr_size = top_long/top_short
        #  无数据时 get_lsr 返回 1.0 (中性) → has_lsr 跳过 → 不误过滤
        # ==================================================================
        use_lsr_filter = getattr(cfg, 'USE_LSR_FILTER', False)
        if use_lsr_filter:
            current_lsr = self.pipe.get_lsr(now_ts)
            has_lsr_data = (current_lsr != 1.0) or len(getattr(self.pipe, '_lsr_data', []) or []) > 0
            if has_lsr_data:
                lsl  = getattr(cfg, 'LSR_LONG_SKIP_BELOW',  0.0)
                ssa  = getattr(cfg, 'LSR_SHORT_SKIP_ABOVE', 100.0)
                dh   = getattr(cfg, 'LSR_DELTA_HOURS', 0)
                ldls = getattr(cfg, 'LSR_DELTA_LONG_SKIP_BELOW', -100.0)
                ldsa = getattr(cfg, 'LSR_DELTA_SHORT_SKIP_ABOVE', 100.0)

                # 识别特殊空单模式 = early_short / crash_short / strong_short / extreme_chase
                # (它们有独立入场条件, 回测里 LSR 不过滤这些空单, 保持一致)
                any_special_short_on = (
                    getattr(cfg, 'EARLY_SHORT_ENABLE', False) or
                    getattr(cfg, 'CRASH_SHORT_ENABLE', False) or
                    getattr(cfg, 'STRONG_SHORT_ENABLE', False) or
                    getattr(cfg, 'EXTREME_CHASE_ENABLE', False)
                )
                # 注意: 实盘 evaluate() 不知道"这一刻是 early_short 还是 normal_short" → 保守约定:
                #  如果任何特殊空单模式被 CONFIG 级启用, 就永不通过 LSR 全局性禁空 (避免误伤特殊空单)
                #  只有当所有特殊空单模式都关时 (=只走普通做空挂单), 才允许 LSR 做空侧过滤
                can_filter_sell_direction = not any_special_short_on

                # --- 水平阈值 ---
                if allow_buy and lsl > 0 and current_lsr < lsl:
                    allow_buy = False
                    skip_reasons.append(f"LSR禁买(lsr={current_lsr:.3f}<{lsl:.3f}, 大户偏空)")
                if (allow_sell and can_filter_sell_direction
                        and ssa < 100.0 and current_lsr > ssa):
                    allow_sell = False
                    skip_reasons.append(f"LSR禁空(lsr={current_lsr:.3f}>{ssa:.3f}, 大户偏多)")

                # --- 变化率过滤 (大户正在往某侧加仓) ---
                if dh and dh > 0:
                    past_ts = now_ts - dh * 3600
                    past_lsr = self.pipe.get_lsr(past_ts)
                    delta = current_lsr - past_lsr
                    if allow_buy and ldls > -99 and delta < ldls:
                        allow_buy = False
                        skip_reasons.append(f"LSRΔ禁买(Δ{dh}h={delta:+.3f}<{ldls:+.3f}, 大户减多)")
                    if (allow_sell and can_filter_sell_direction
                            and ldsa < 99 and delta > ldsa):
                        allow_sell = False
                        skip_reasons.append(f"LSRΔ禁空(Δ{dh}h={delta:+.3f}>{ldsa:+.3f}, 大户加空减少)")

        # MA死叉才允空 (SOL专项)
        if allow_sell and getattr(cfg, 'SHORT_ONLY_BELOW_MA', False):
            sfi = self._sf_ma_short
            lfi = self._sf_ma_long
            if sfi and lfi and idx_daily < len(sfi) and idx_daily < len(lfi):
                msv, mlv = sfi[idx_daily], lfi[idx_daily]
                if msv > 0 and mlv > 0 and msv > mlv:   # 金叉 = 牛市 = 禁空
                    allow_sell = False
                    skip_reasons.append("金叉牛市禁空(SHORT_ONLY_BELOW_MA)")

        # 构造订单
        orders = []
        if allow_buy:
            if cfg.BREAKOUT_MODE:
                # 趋势跟踪 buy → 上涨挂 stop-limit: open + R*LONG_MULT
                buy_price = open_ref + R * cfg.LONG_MULT
                orders.append({"direction": 1, "price": buy_price, "R": R,
                               "type": "stop_limit", "trigger_above": True})
            else:
                # 均值回归 buy → 下跌挂 limit: open - R*LONG_MULT
                buy_price = open_ref - R * cfg.LONG_MULT
                orders.append({"direction": 1, "price": buy_price, "R": R,
                               "type": "limit", "trigger_above": False})

        if allow_sell:
            use_breakout = (cfg.BREAKOUT_MODE or
                            (getattr(cfg, 'AUTO_BREAKOUT_BEAR', False) and not in_bull))
            short_m_to_use = cfg.SHORT_BREAKOUT_MULT if (getattr(cfg, 'AUTO_BREAKOUT_BEAR', False)
                                                        and not in_bull) else cfg.SHORT_MULT
            if use_breakout:
                sell_price = open_ref - R * short_m_to_use
                orders.append({"direction": -1, "price": sell_price, "R": R,
                               "type": "stop_limit", "trigger_above": False})
            else:
                sell_price = open_ref + R * short_m_to_use
                orders.append({"direction": -1, "price": sell_price, "R": R,
                               "type": "limit", "trigger_above": True})

        return {
            "symbol": self.symbol,
            "open_ref": open_ref,
            "last_close": last_close_1m if 'last_close_1m' in dir() else open_ref,
            "R": R,
            "idx_daily": idx_daily,
            "MA_short": ma_s, "MA_long": ma_l, "in_bull": in_bull,
            "ADX": adx_v, "RSI": rsi_v, "MA_slope": slope_v,
            "allow_buy": allow_buy, "allow_sell": allow_sell,
            "orders": orders,
            "skip_reasons": skip_reasons,
            "breakout_mode": cfg.BREAKOUT_MODE,
            "entry_interval": cfg.ENTRY_INTERVAL,
        }

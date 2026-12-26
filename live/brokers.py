# -*- coding: utf-8 -*-
"""
交易Broker抽象 + 三种实现（策略层/组合层不需要改任何一行代码，只改 MODE 切换）

  PAPER_LOCAL   ← 本地模拟撮合 Broker (Zero-risk, 用真实行情+内部撮合+虚拟资金持久化)
                  → 零门槛，不需要任何Key，默认模式
  PAPER_TESTNET ← Gate官方合约Testnet Broker (零风险)
                  → 需要 https://模拟交易页 单独申请 Testnet API Key
  REAL          ← Gate真实合约 Broker (⚠️ 真实资金风险)
                  → 真实 API Key + 实盘账户

所有Broker对外接口完全一致：
  place_conditional_limit / cancel_all / close_position / query_position / query_account_equity
"""
import os, sys, json, time, math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Any
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
from config import RunMode, MODE, GATE_IO, PAPER_LOCAL_CFG, PATHS, TRADING, BJ_TZ, TESTNET_BASE_URL
from datetime import datetime
import threading

# ========== 结果结构 ==========
@dataclass
class OrderResult:
    ok: bool
    oid: str
    dry: bool
    payload: dict = field(default_factory=dict)
    error: Optional[str] = None

# ========== 抽象基类 ==========
class BaseBroker(ABC):
    MODE_LABEL: str = "ABSTRACT"

    @abstractmethod
    def place_conditional_limit(self, symbol, contract, direction, price, qty,
                                stop_trigger_price=None, reduce_only=False,
                                sl_price=None, tp_price=None) -> OrderResult: ...
    @abstractmethod
    def cancel_all(self, contract: str) -> bool: ...
    @abstractmethod
    def close_position(self, pos, contract, market=True) -> dict: ...
    @abstractmethod
    def query_position(self, contract, symbol): ...
    @abstractmethod
    def query_account_equity(self) -> float: ...
    # -------- 杠杆 / 持仓模式 (可选，PAPER_LOCAL 只需默认 no-op 真实现) --------
    def get_position_mode(self) -> str:
        """返回 'single' 或 'dual'。LocalBroker 默认 single 即可"""
        return "single"
    def set_position_mode(self, mode: str) -> bool:
        """mode='single' | 'dual'，返回 bool 表示成功"""
        return True
    def set_leverage(self, contract: str, leverage: int, margin_mode: str = "cross") -> bool:
        """contract: 合约名; leverage:1-100; margin_mode:'cross'|'isolated'"""
        return True

    # Tick 钩子: 本地撮合需要每次价格变动时撮合检查 (PAPER_TESTNET/REAL 返回空实现)
    def on_price_tick(self, symbol: str, mark_price: float, now_ts: int,
                      high: Optional[float] = None, low: Optional[float] = None):
        """价格更新钩子 (由组合引擎每tick调用)
        
        参数 (PAPER_LOCAL 撮合需要完整 OHLC range 才能模拟 wick 穿透 STOP 触发):
          - mark_price: 本 tick 参考价 (通常 = close / last_close), 用于持仓 mark-to-market
          - high: 本 1m bar 最高 (若传入, 用 [min(mark,low)..max(mark,high)] 整段区间扫描 STOP 穿透, 模拟影线成交)
          - low: 本 1m bar 最低
        经验修正 (User 观测 "价格扫过挂单价不成交" bug 根因):
          之前只传 mark=close, 1m 内高/低 wick (上下影线) 完全被忽略 → STOP 被穿了也看不见.
        """
        return None


# ════════════════════════════════════════════════════════════════════
# PAPER_LOCAL 本地模拟撮合 Broker (默认，零风险、不需要Key)
# 特性：
#   - 真正的限价单/止损限价单簿
#   - 价格穿越 → 带滑点成交
#   - 开仓后 TP/SL/保本止损/追踪止损完全按回测逻辑算
#   - 账户虚拟资金持久化到 JSON，重启不会亏空
# ════════════════════════════════════════════════════════════════════

@dataclass
class _PaperOrder:
    oid: str
    symbol: str
    direction: int   # +1 多 / -1 空
    price: float
    qty: float
    trigger_price: Optional[float]   # None: 普通限价单; 非None: STOP-LIMIT
    reduce_only: bool
    placed_ts: int

class LocalPaperBroker(BaseBroker):
    MODE_LABEL = "PAPER_LOCAL"

    def __init__(self):
        import os as _os
        os.makedirs(PATHS["account_dir"], exist_ok=True)
        self._account_path = os.path.join(PATHS["account_dir"], "paper_account.json")
        self._state_path   = os.path.join(PATHS["account_dir"], "paper_state.json")
        self._lock = threading.RLock()

        init_cap = PAPER_LOCAL_CFG["virtual_initial_capital"]
        if os.path.exists(self._account_path):
            try:
                with open(self._account_path, "r", encoding="utf-8") as f:
                    a = json.load(f)
                self._equity = float(a.get("equity", init_cap))
                self._cash = float(a.get("cash", self._equity))
                self._realized_pnl = float(a.get("realized_pnl", 0.0))
                self._fees_paid = float(a.get("fees_paid", 0.0))
            except Exception:
                self._reset_account(init_cap)
        else:
            self._reset_account(init_cap)

        # 订单/持仓/持久化state (重启后恢复持仓不太行-太复杂, 默认每次重启把持仓清掉.只保存账户权益曲线)
        self._orders: Dict[str, Dict[str, _PaperOrder]] = defaultdict(dict)  # symbol -> {oid -> order}
        self._positions: Dict[str, Any] = {}   # symbol -> Position (循环引用避免类型)
        self._last_oid = 0

    def _reset_account(self, cap):
        self._equity = cap
        self._cash = cap
        self._realized_pnl = 0.0
        self._fees_paid = 0.0
        self._save_account()

    def _save_account(self):
        try:
            with open(self._account_path, "w", encoding="utf-8") as f:
                json.dump({
                    "equity": self._equity,
                    "cash": self._cash,
                    "realized_pnl": self._realized_pnl,
                    "fees_paid": self._fees_paid,
                    "last_update": datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M:%S"),
                }, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _next_oid(self, sym: str) -> str:
        self._last_oid += 1
        return f"LOC-{sym}-{int(time.time())}-{self._last_oid}"

    # ----------- 公共接口 -----------
    def place_conditional_limit(self, symbol, contract, direction, price, qty,
                                stop_trigger_price=None, reduce_only=False,
                                sl_price=None, tp_price=None):
        oid = self._next_oid(symbol)
        po = _PaperOrder(
            oid=oid, symbol=symbol, direction=direction, price=price, qty=qty,
            trigger_price=stop_trigger_price, reduce_only=reduce_only, placed_ts=int(time.time())
        )
        self._lock.acquire()
        try:
            self._orders[symbol][oid] = po
        finally:
            self._lock.release()

        stop_str = f"  STOP@{stop_trigger_price:.4f}" if stop_trigger_price else ""
        ro_str = "  RO" if reduce_only else ""
        self._log(f"[挂单 {symbol}] {'多' if direction>0 else '空'} qty={qty:.2f} @{price:.4f}{stop_str}{ro_str}  oid={oid}")
        return OrderResult(ok=True, oid=oid, dry=False,
                           payload=dict(symbol=symbol, direction=direction, price=price,
                                        qty=qty, reduce_only=reduce_only))

    def cancel_all(self, contract: str) -> bool:
        # contract → symbol 反查
        sym = None
        for k, v in GATE_IO["contracts"].items():
            if v == contract:
                sym = k; break
        if sym is None:
            return True
        with self._lock:
            n = len(self._orders.get(sym, {}))
            self._orders[sym] = {}
        self._log(f"[撤单 {sym}] 共{n}笔")
        return True

    def close_position(self, pos, contract, market=True) -> dict:
        # 由 portfolio_engine 负责计算 pnl% 和更新持仓状态，这里只记录撮合 + 资金结算
        # ======================================
        # 🔴 【爆仓 BUG 修复-1】pnl_usdt 不要再次 × LEVERAGE
        #  数量口径: pos.qty = eq × weight × POSITION_PCT × scale × LEVERAGE
        #           → 已经是"杠杆后的 USDT 名义本金" (例如 100k × 1/3 × 1% × 200 = 66666.67)
        #  正确公式 (和回测 backtest.py L841 对齐 —— 回测: pnl = size × contract_size × (exit-entry) × direction):
        #    pnl_usdt = qty_USDT_nominal * (fill/entry - 1) * direction
        #  旧错误公式: 多乘了一个 lev=200 → PnL 被放大 ×200 (SOL SL 单笔 -144k → 把 100k 账户打爆)
        # ======================================
        with self._lock:
            sym = pos.symbol
            # 把这个symbol对应的reverse挂单全撤
            self._orders[sym] = {
                oid: o for oid, o in self._orders.get(sym, {}).items()
                if not (o.reduce_only and o.direction == -pos.direction)
            }
            # 从持仓里结算 (结算价=当前市价*滑点)
            mark = getattr(pos, "exit_mark", None) or pos.entry_price
            slip = 1 + (1 if pos.direction > 0 else -1) * PAPER_LOCAL_CFG["slippage_pct"]
            fill = mark * slip
            # ✅ 正确: qty 已是杠杆名义 (USDT面值张数), 直接 × (价格收益率×方向) —— 不要再乘 LEV
            pnl_usdt = pos.qty * ((fill / pos.entry_price - 1.0) * pos.direction)
            # 手续费
            fee = abs(pos.qty) * (GATE_IO["taker_fee"] if market else GATE_IO["maker_fee"])
            self._cash += pnl_usdt - fee
            self._realized_pnl += pnl_usdt
            self._fees_paid += fee
            # 本 symbol 平仓后权益=现金 (另一持仓的 unrealized 由 query_account_equity 统一加)
            self._equity = self._cash
            self._save_account()
        self._log(f"[模拟平仓 {pos.symbol}] {'多' if pos.direction>0 else '空'} qty={pos.qty:.2f} "
                  f"entry={pos.entry_price:.4f} fill={fill:.4f} pnl={pnl_usdt:+,.2f}USDT  fee={fee:.4f}")
        return {"ok": True, "dry": False, "price": fill, "pnl": pnl_usdt, "fee": fee}

    def query_position(self, contract, symbol):
        return self._positions.get(symbol)

    def set_position_ref(self, symbol, pos):
        """Portfolio 在本地下单成交/查询后，用这个让PaperBroker知道持仓以计算权益"""
        self._positions[symbol] = pos

    def set_position_mark_ref(self, symbol: str, mark_price: float):
        """Portfolio tick 时把最新 close 推过来, 供 unrealized 估值用 (避免本文件 import data_pipe 循环)"""
        ref = getattr(self, "_position_marks", None)
        if ref is None:
            self._position_marks = {}
        if mark_price and mark_price > 0:
            self._position_marks[symbol] = mark_price

    def query_account_equity(self) -> float:
        # ======================================
        # 🔴 【爆仓 BUG 修复-2】权益 = 现金 + Σ 持仓 未实现盈亏
        #  旧实现 L225-226: 只返 _cash → 250 分钟 HEARTBEAT eq 永远钉 100,000, DD=0,
        #                   20% 全局 DD 风控永不触发 → 直到 ×200 bug 一笔平仓 突然扣 -90% 才 90%DD 熔断.
        #  unrealized 口径 (与 close_position pnl 一致, 杠杆名义 qty 直接 × 收益率):
        #    upl_coin = qty * ((mark/entry - 1) * direction)  ← 不再 × LEV (同 Bug1 修复)
        # ======================================
        with self._lock:
            cash = self._cash
            upl = 0.0
            marks = getattr(self, "_position_marks", None) or {}
            for sym, pos in list(self._positions.items()):
                if pos is None or pos.entry_price is None or pos.entry_price <= 0:
                    continue
                mark = marks.get(sym)
                if mark is None or mark <= 0:
                    # 没 mark 时 兜底 用 entry (≈ 未实现 = 0)
                    mark = pos.entry_price
                upl += pos.qty * ((mark / pos.entry_price - 1.0) * pos.direction)
            return round(cash + upl, 4)

    # ----------- Tick 驱动撮合 -----------
    def on_price_tick(self, symbol: str, mark_price: float, now_ts: int,
                      high: Optional[float] = None, low: Optional[float] = None):
        """价格每次更新后撮合一次.

        核心修正 (User 实测 "wick 扫过 STOP 但不成交" 的根因 fix):
        之前撮合只看一个 mark=close 点, 1m bar 内的 wick (high/low 影线) 被完全忽略 →
        常见场景: 1m bar 收盘仍在 [sell_stop, buy_stop] 区间内, 但 wick 向上捅破了 buy_stop
        或向下砸穿了 sell_stop → 真实交易所会触发 STOP，我们的 mock 却没反应.

        修正算法 (单轮 tick 伪 WICK 扫描):
          - 本 tick 访问过的价格区间 = [lo, hi] = [min(mark,low), max(mark,high)]
          - 对每个订单:
              (A) STOP 触发: 若 [lo, hi] 和 STOP 触发条件有交集 → 视为"本分钟内曾有某一刻价格
                  触发过 STOP" (上穿买 STOP: hi >= trig; 下穿卖 STOP: lo <= trig)
              (B) 限价成交: 若 STOP 已触发(或纯没STOP的限价单), 再判 [lo,hi] 是否跨过 order.price
                  (买单成交: lo <= price; 卖单成交: hi >= price)
          - 成交价: 对于 stop-limit, 真实成交价是 limit price ±滑点;
                   如果是 pure limit (没有 STOP), 用市价侧穿过 limit 的第一笔价 = limit price ±滑点
                   (符合 Gate stop-limit "trigger→转 limit 挂→吃 limit 档" 的行为)
        """
        if TRADING.get("dry_run"):
            return
        if not (mark_price > 0):
            return
        # 构造完整 wick 范围 (未传 high/low 时 退化到 单点 close —— 和旧行为一致)
        lo = min(mark_price, low) if low is not None and low > 0 else mark_price
        hi = max(mark_price, high) if high is not None and high > 0 else mark_price
        if lo <= 0 or hi < lo:
            lo = hi = mark_price
        orders = list(self._orders.get(symbol, {}).values())
        for o in orders:
            # 已被并发 pop 的单跳过
            if not self._orders.get(symbol, {}).get(o.oid):
                continue
            filled = False
            # Step 1: stop trigger (wick 区间相交即视为本分钟有触发)
            if o.trigger_price is not None:
                trigger_hit = False
                if o.direction > 0:
                    # buy stop 触发: 本 tick 内 价格曾 >= trigger
                    trigger_hit = (hi >= o.trigger_price)
                else:
                    # sell stop 触发: 本 tick 内 价格曾 <= trigger
                    trigger_hit = (lo <= o.trigger_price)
                if not trigger_hit:
                    continue  # STOP 没触发, 本订单直接跳过
            # Step 2: 限价到价 (同样 用 wick 区间跨 来判 是否在本分钟触到过 limit 档)
            if o.direction > 0:
                # 限价买: 价格 <= o.price 才吃得到 maker 档 → wick 低点 <= price 即有吃到
                filled = (lo <= o.price)
            else:
                # 限价卖: 价格 >= o.price → wick 高点 >= price 即有吃到
                filled = (hi >= o.price)
            if not filled:
                continue
            # 加滑点 (成交价方向: 买入 略高于限价; 卖出 略低于限价)
            slip = 1 + (1 if o.direction > 0 else -1) * PAPER_LOCAL_CFG["slippage_pct"]
            fill_price = o.price * slip
            # 移除
            with self._lock:
                self._orders.get(symbol, {}).pop(o.oid, None)
            # 通知外部回调 (portfolio 的 _paper_on_fill 会把 pending pos 转正)
            cb = getattr(self, "_on_fill_cb", None)
            if cb:
                cb(symbol, o, fill_price, now_ts)
            self._log(f"[撮合 {symbol}] oid={o.oid} "
                      f"{'多' if o.direction>0 else '空'} @{fill_price:.4f} qty={o.qty:.2f}"
                      f"{' RO' if o.reduce_only else ''}"
                      f" (wick=[{lo:.2f}~{hi:.2f}], STOP={o.trigger_price or '-'}, LIMIT={o.price:.2f})")

    # ---------- 工具 ----------
    def _log(self, msg):
        now = datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")
        print(f"[{now}] {msg}", flush=True)


# ════════════════════════════════════════════════════════════════════
# GateApi 通用 Broker (PAPER_TESTNET 和 REAL 走同一套代码，不同的 Configuration.host + API凭据)
# ════════════════════════════════════════════════════════════════════

class GateApiBroker(BaseBroker):
    def __init__(self, mode: RunMode, _override_cred: dict = None, _fallback_to_real: bool = False):
        if mode == RunMode.REAL:
            cred = GATE_IO["real"]
            self.MODE_LABEL = "REAL (⚠️实盘)"
        elif mode == RunMode.PAPER_TESTNET:
            cred = _override_cred if _override_cred else GATE_IO["testnet"]
            self.MODE_LABEL = ("PAPER_TESTNET (复用REAL Key·不保证能通)"
                               if _fallback_to_real else "PAPER_TESTNET (模拟盘)")
        else:
            raise ValueError(f"GateApiBroker不支持 {mode}")

        self._settle = GATE_IO["settle"]
        self._mode = mode
        api_key = cred["api_key"]
        api_secret = cred["api_secret"]
        base_url = cred["base_url"]
        self._fallback_to_real = _fallback_to_real  # 给 query_account_equity 额外提示用

        self._last_oid = 0
        self._sim_dry = (not api_key) or TRADING.get("dry_run", True)
        self._sim_orders: Dict[str, dict] = {}
        self._sim_positions: Dict[str, Any] = {}

        try:
            from gate_api import ApiClient, Configuration, FuturesApi
            # SDK v7: Configuration(host) 必须是完整 base URL，不要拆 netloc/base_path
            #   REAL:   https://api.gateio.ws/api/v4
            #   TESTNET: https://api-testnet.gateapi.io/api/v4
            cfg = Configuration(host=base_url or "https://api.gateio.ws/api/v4",
                                key=api_key, secret=api_secret)
            self._gate = FuturesApi(ApiClient(cfg))
        except Exception as e:
            self._gate = None
            self._sim_dry = True
            print(f"[{self.MODE_LABEL}] gate-api 初始化失败, 强制进入dry-run模拟: {e}")

    # ---------------- 公共接口 ----------------
    def place_conditional_limit(self, symbol, contract, direction, price, qty,
                                stop_trigger_price=None, reduce_only=False,
                                sl_price=None, tp_price=None):
        # Gate 期货下单方向/合约字段 (参考 API v4.106.130 文档 POST /futures/{settle}/orders):
        #   - size:  交易数量(张)，"正数为买入，负数为卖出。平仓委托则设置为 0"
        #   - price: 委托价；价格为0 并且 tif=ioc，代表市价委托
        #   - reduce_only: 只减仓
        #   - close: True 时执行平仓，size 必须为 0
        #   - auto_size: dual模式平 "close_long" 或 "close_short"，同时 size=0
        #   - tif: "gtc" (默认) / "ioc" (市价单)
        #   - text: 自定义信息 (SDK 没有 client_order_id 字段)
        side_sign = 1 if direction > 0 else -1
        size_int = abs(int(round(qty))) if abs(qty) >= 1 else 0
        # 当 qty < 1 张时，按文档要求传"正数买入/负数卖出"字符串(支持小数) — 但必须>=最小下单size，否则Gate会拒
        size_str = str(qty * side_sign) if size_int == 0 else str(int(side_sign * size_int))

        self._last_oid += 1
        oid = f"t-GT-{self._mode.value}-{int(time.time())}-{self._last_oid}"  # 必须 t- 前缀(文档要求)
        payload = dict(
            contract=contract,
            size=size_str, price=str(price),
            tif="gtc", reduce_only=reduce_only,
            text=oid,
            stop_price=str(stop_trigger_price) if stop_trigger_price else None,
        )
        if self._sim_dry or self._gate is None:
            self._sim_orders[oid] = {"direction": direction, "price": price, "qty": qty, "contract": contract}
            print(f"[DRY-Gate|{self.MODE_LABEL}] {'buy' if direction>0 else 'sell'} {abs(qty):.2f}@{price:.4f}"
                  f"{' STOP=' + str(stop_trigger_price) if stop_trigger_price else ''}"
                  f"{' RO' if reduce_only else ''}  oid={oid}")
            return OrderResult(ok=True, oid=oid, dry=True, payload=payload)
        # 真实下单 (SDK v7 gate-api 正确的方法和模型)
        try:
            import gate_api as _g
            if stop_trigger_price is not None:
                # stop-limit 条件单 → FuturesPriceTriggeredOrder(trigger=FuturesPriceTrigger, initial=FuturesInitialOrder)
                #   rule=1 "价格>=触发价 触发 (买)"; rule=2 "价格<=触发价 触发 (卖)"
                trig = _g.FuturesPriceTrigger(
                    strategy_type=0,
                    price_type=0,   # 0 最新成交价
                    price=str(stop_trigger_price),
                    rule=(1 if direction > 0 else 2),
                    expiration=86400,   # 24h 超时取消
                )
                init = _g.FuturesInitialOrder(
                    contract=contract,
                    price=str(price),
                    amount=str(abs(qty)),
                    tif="gtc",
                    text=oid,
                    reduce_only=reduce_only,
                    # is_reduce_only 是只读响应字段, 不要在请求里设置
                )
                pt_order = _g.FuturesPriceTriggeredOrder(trigger=trig, initial=init)
                r = self._gate.create_price_triggered_order(settle=self._settle,
                                                            futures_price_triggered_order=pt_order)
                oid_out = str(getattr(r, "id", getattr(r, "id_string", oid)))
                return OrderResult(ok=True, oid=oid_out, dry=False)
            # 普通限价单 → FuturesOrder 对象
            f_order = _g.FuturesOrder(
                contract=contract,
                size=size_str,          # 正数买入 负数卖出 (字符串形式, 支持小数 — WS需X-Gate-Size-Decimal)
                price=str(price),
                tif="gtc",              # GoodTillCancel
                text=oid,               # 用户自定义 ID, 必须t-开头
                reduce_only=reduce_only,
                # Gate 内置 TP/SL (下单时一起带, 无需额外条件单)
                # 注意: tpsl_sl_bbo_type / tpsl_tp_bbo_type 不传, Gate 用默认 (mark price)
                tpsl_sl_trigger_price=str(sl_price) if sl_price and sl_price > 0 else None,
                tpsl_tp_trigger_price=str(tp_price) if tp_price and tp_price > 0 else None,
            )
            r = self._gate.create_futures_order(settle=self._settle, futures_order=f_order)
            oid_out = str(getattr(r, "id", oid))
            return OrderResult(ok=True, oid=oid_out, dry=False)
        except Exception as e:
            print(f"[Gate下单失败 {symbol}] {e}")
            return OrderResult(ok=False, oid=oid, dry=False, error=str(e))

    def cancel_all(self, contract: str) -> bool:
        if self._sim_dry or self._gate is None:
            self._sim_orders = {
                oid: o for oid, o in self._sim_orders.items() if o.get("contract") != contract
            }
            return True
        try:
            # SDK v7: cancel_futures_orders(settle, contract=..., side=...) → 撤销该合约所有 open 订单
            kwargs = {}
            if contract: kwargs["contract"] = contract
            self._gate.cancel_futures_orders(settle=self._settle, **kwargs)
            return True
        except Exception as e:
            print(f"[Gate撤单异常 {contract}] {e}")
            return False

    def close_position(self, pos, contract, market=True) -> dict:
        # 文档: 平仓操作有两种可靠姿势:
        #  A) close=true + size="0" —— 简单直接，适合单仓模式
        #  B) reduce_only=true + 反向 size —— 明确按反向张数平仓
        # 我们走 A+B 组合保证一定能平: 先 close=true (全平), size=0, tif=ioc (市价)
        print(f"[Gate平仓 {pos.symbol}] {'多' if pos.direction>0 else '空'} {pos.qty:.2f}张 "
              + ("@市价" if market else "@限价"))
        if self._sim_dry or self._gate is None:
            self._sim_positions.pop(pos.symbol, None)
            return {"ok": True, "dry": True, "price": pos.entry_price, "pnl": 0}
        try:
            import gate_api as _g
            close_order = _g.FuturesOrder(
                contract=contract,
                size="0",            # close=True 时 size 必须=0
                close=True,
                tif=("ioc" if market else "gtc"),
                # 市价模式下: price=0 + tif=ioc -> 文档明确这是"市价单"
                price=("0" if market else str(pos.entry_price)),
                text=f"t-CLOSE-{pos.symbol}-{int(time.time())}",
                reduce_only=True,
            )
            r = self._gate.create_futures_order(settle=self._settle, futures_order=close_order)
            return {"ok": True, "dry": False, "oid": str(getattr(r, "id", "")), "price": 0, "pnl": 0}
        except Exception as e:
            print(f"[Gate平仓失败 {pos.symbol}] {e}")
            return {"ok": False, "error": str(e)}

    def query_position(self, contract, symbol):
        if self._sim_dry or self._gate is None:
            return self._sim_positions.get(symbol)
        try:
            # SDK v7.2.100 list_positions() 的 kwargs 里不允许传 contract，要本地过滤
            ps = self._gate.list_positions(settle=self._settle)
            for p in ps or []:
                if str(getattr(p, "contract", None)) != contract:
                    continue
                sz = float(getattr(p, "size", 0) or 0)
                if abs(sz) < 1e-9:
                    continue
                return {
                    "symbol": symbol,
                    "direction": (1 if sz > 0 else -1),
                    "qty": abs(sz),
                    "entry_price": float(getattr(p, "entry_price", 0) or 0),
                }
            return None
        except Exception as e:
            print(f"[Gate持仓查询 {symbol}] {e}")
            return None

    # ---------------- 杠杆 & 持仓模式 ----------------
    def get_position_mode(self) -> str:
        """返回账户当前持仓模式: 'single' 或 'dual'。
        无持仓时返回当前默认(用 account.position_mode 或 dual 判断)"""
        if self._sim_dry or self._gate is None:
            return "single"
        try:
            acc = self._gate.list_futures_accounts(settle=self._settle)
            if hasattr(acc, "position_mode") and acc.position_mode:
                return str(acc.position_mode)
            if hasattr(acc, "in_dual_mode"):
                return "dual" if acc.in_dual_mode else "single"
            if hasattr(acc, "enable_new_dual_mode"):
                return "dual" if acc.enable_new_dual_mode else "single"
            # fallback: 扫一下 list_positions 看 mode=dual_xxx 是否存在
            ps = self._gate.list_positions(settle=self._settle) or []
            for p in ps:
                m = str(getattr(p, "mode", "") or "")
                if "dual" in m:
                    return "dual"
            return "single"
        except Exception as e:
            print(f"[Gate get_position_mode 失败] {e}")
            return "single"

    def set_position_mode(self, mode: str) -> bool:
        """设置持仓模式: mode='single' (单向持仓) 或 'dual' (双向持仓, 默认)。
        有持仓时会被 Gate 拒绝，只能在 0 仓位时切。
        """
        mode = str(mode).lower().strip()
        assert mode in ("single", "dual"), f"mode 必须 single|dual, 给的是 {mode}"
        if self._sim_dry or self._gate is None:
            print(f"[DRY set_position_mode] -> {mode}")
            return True
        try:
            self._gate.set_position_mode(settle=self._settle, position_mode=mode)
            print(f"[Gate set_position_mode OK] {mode}")
            return True
        except Exception as e:
            print(f"[Gate set_position_mode FAILED {mode}] {e}")
            return False

    def set_leverage(self, contract: str, leverage: int, margin_mode: str = "cross") -> bool:
        """设置杠杆
        - margin_mode='cross' (全仓, 默认): leverage=目标倍数, 后台走 cross_leverage_limit (Experience 1543172)
          注意: 全仓模式下 SDK update_position_leverage 只接受 leverage 参数字符串,
                必须同步给 cross_leverage_limit(通过 Position 对象 setter)。
                我们用两层保险: 1) update_position_leverage(lev_str) 之后;
                2) update_position_cross_mode({contract, mode:'cross', leverage: lev_str})
        - margin_mode='isolated' (逐仓): 直接 set leverage=str(leverage)
        返回 True 表示成功
        """
        lev_str = str(int(leverage))
        margin_mode = str(margin_mode).lower()
        assert margin_mode in ("cross", "isolated"), f"margin_mode 必须 cross|isolated, 给的 {margin_mode}"
        assert 1 <= int(leverage) <= 100, f"leverage 必须 1~100, 给的 {leverage}"
        if self._sim_dry or self._gate is None:
            print(f"[DRY set_leverage] {contract} x{lev_str} {margin_mode}")
            return True
        try:
            import gate_api as _g
            if margin_mode == "isolated":
                # 逐仓: 直接 update_position_leverage → leverage 就是实际张数
                self._gate.update_position_leverage(
                    settle=self._settle, contract=contract, leverage=lev_str
                )
                print(f"[Gate set_leverage OK isolated] {contract} x{lev_str}")
                return True
            # cross 全仓模式:
            #   Gate 文档: cross 模式下 leverage 参数需要传 "0" + cross_leverage_limit=目标倍数
            #   但 SDK v7 update_position_leverage 只接受 3 个参数(settle, contract, leverage)
            #   所以 cross 的正确做法是调用 update_position_cross_mode(FuturesPositionCrossMode)
            cross_mode = _g.FuturesPositionCrossMode(
                contract=contract,
                mode="cross",
                leverage=lev_str,          # 实际杠杆倍数
                cross_leverage_limit=lev_str,
            )
            self._gate.update_position_cross_mode(
                settle=self._settle, futures_position_cross_mode=cross_mode
            )
            # 保险起见, 再单独 update_position_leverage(有些版本的API交叉兼容)
            try:
                self._gate.update_position_leverage(
                    settle=self._settle, contract=contract, leverage=lev_str
                )
            except Exception:
                pass
            print(f"[Gate set_leverage OK cross] {contract} x{lev_str}")
            return True
        except Exception as e:
            print(f"[Gate set_leverage FAILED {contract} x{lev_str} {margin_mode}] {e}")
            return False

    def query_account_equity(self) -> float:
        """返回账户 USDT 总权益 (cross_margin_balance，包含未实现盈亏)"""
        if self._sim_dry or self._gate is None:
            return 0.0
        try:
            acc = self._gate.list_futures_accounts(settle=self._settle)
            # SDK v7 FuturesAccount 有 cross_margin_balance / _cross_margin_balance
            for attr in ("cross_margin_balance", "_cross_margin_balance",
                         "margin_balance", "_margin_balance",
                         "equity", "_equity"):
                v = getattr(acc, attr, None)
                if v is not None:
                    return float(v)
            return 0.0
        except Exception as e:
            print(f"[Gate余额查询失败] {e}")
            return 0.0


# ════════════════════════════════════════════════════════════════════
# Broker 工厂：按 MODE 自动返回对应实现
# ════════════════════════════════════════════════════════════════════

def build_broker(mode: RunMode) -> BaseBroker:
    # PAPER_LOCAL：默认模式，安全
    if mode == RunMode.PAPER_LOCAL:
        return LocalPaperBroker()

    # PAPER_TESTNET：官方模拟盘。
    #   - Gate.io 明确要求 Testnet 必须单独申请 Key（Gate 官网 → 衍生品 → 模拟交易(Testnet) → API 管理）
    #   - 如果你说"实盘Key已经开了所有功能"，那可能只是实盘权限，TESTNET host 连接时 Gate 返回 INVALID_KEY 401
    #   - 为了兼容你说的情况：如果 testnet Key 空，尝试复用 REAL 的 Key/Secret + WARN 提示用户
    if mode == RunMode.PAPER_TESTNET:
        tn_key    = GATE_IO["testnet"]["api_key"]
        tn_secret = GATE_IO["testnet"]["api_secret"]
        fallback_to_real = False
        if not tn_key or not tn_secret:
            rk = GATE_IO["real"].get("api_key")
            rs = GATE_IO["real"].get("api_secret")
            if rk and rs:
                print("[WARN] PAPER_TESTNET 未配置独立 Testnet Key，正在尝试复用 REAL Key...")
                print("       Gate 官方说明：TESTNET Key 需单独从『衍生品 → 模拟交易(Testnet) → API 管理』申请")
                print("       若 Gate 返回 401 INVALID_KEY，请按以上入口完成独立申请后填入")
                tn_key, tn_secret = rk, rs
                fallback_to_real = True
            else:
                print("[WARN] PAPER_TESTNET 既未配置独立 Testnet Key，又没有 REAL Key，将强制 dry-run 不发单")
                print("     → 前往 Gate.io 网页: 衍生品 → 模拟交易(Testnet) → 申请API后填入 config.GATE_IO['testnet']")
        # 用 testnet 的 base_url + 最终确定的 Key 构造 Broker
        return GateApiBroker(RunMode.PAPER_TESTNET,
                             _override_cred={"api_key": tn_key, "api_secret": tn_secret,
                                             "base_url":   TESTNET_BASE_URL},
                             _fallback_to_real=fallback_to_real)

    # REAL：真实盘，必须二次警告
    if mode == RunMode.REAL:
        if not GATE_IO["real"]["api_key"]:
            raise RuntimeError("REAL模式请先在 config.GATE_IO['real'] 填入真实API凭据")
        return GateApiBroker(RunMode.REAL)

    raise ValueError(f"未知 MODE={mode}")

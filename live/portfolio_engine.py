# -*- coding: utf-8 -*-
"""
实盘组合调度 + 下单 + 风控 + 持仓管理 (三模式通用)
核心职责：
1. 每个品种运行独立 DataPipe + SignalEngine
2. 每根1m bar 收盘后评估信号，生成限价挂单（entry_interval 控制挂单频率）
3. 组合级别：头寸大小按 equity × weight × position_pct × leverage 计算
4. 持仓跟踪：SL / TP / 保本止损 / 动态仓位缩放 / 追踪止损
5. 实盘风控：硬熔断、DD动态缩放、连亏冷却、账户级强平

⚠️ MODE切换由 config.MODE 控制：
    PAPER_LOCAL      ← 默认，本地模拟撮合，零风险
    PAPER_TESTNET    ← Gate官方模拟盘，需填 Testnet Key
    REAL             ← 真实盘，需填真实Key
"""
import os, sys, time, threading, json, math, traceback
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field, asdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from config import (BJ_TZ, GATE_IO, PORTFOLIO, TRADING, RISK, PATHS, ALERTS, STRATEGY_VERSIONS, MODE, RunMode)
from data_pipe import LiveDataPipe, Bin, preload_from_db
from signal_engine import LiveSignalEngine
from brokers import build_broker, OrderResult, LocalPaperBroker
from core.backtest_gui import get_config

# ============ 告警模块 软加载 (用户说"别搞太复杂") ============
# 没装飞书 / 没填 webhook / alerts.py 本身异常 → 全部退化为 no-op, 不影响主流程
# 外面传进来的 on_xxx 快捷封装 统一用 _fire("事件名", *args, **kwargs), 不直接 import 符号
_ALERTS_OK = False
try:
    from alerts import (send_alert, AlertLevel, on_risk_dd_cb, on_manual_close,
                        on_manual_close_all, on_reconcile_event, on_consec_sl_cool,
                        on_engine_start, on_engine_stop)
    _ALERTS_OK = True
except Exception:
    _ALERTS_OK = False
    # 全部降级为 no-op lambda 占位 (保证下方 12 埋点名字存在, 不会 NameError)
    class _Noop:
        def __call__(self, *a, **k): return False
    AlertLevel = type('A', (), {'INFO':'INFO','WARN':'WARN','CRITICAL':'CRITICAL'})()
    send_alert         = _Noop()
    on_risk_dd_cb      = _Noop()
    on_manual_close    = _Noop()
    on_manual_close_all= _Noop()
    on_reconcile_event = _Noop()
    on_consec_sl_cool  = _Noop()
    on_engine_start    = _Noop()
    on_engine_stop     = _Noop()

def _fire(fn, *a, **kw):
    """调用一个 on_xxx 快捷封装, 任何异常全吞, 不影响主链路 (用户不想被告警卡死)"""
    if not _ALERTS_OK:
        return False
    try:
        return fn(*a, **kw)
    except Exception:
        return False

# ========== 轻量日志 ==========
def log(msg: str):
    now = datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{now}] [{MODE.value}] {msg}"
    print(line, flush=True)
    log_dir = PATHS.get("log_dir")
    if log_dir:
        try:
            os.makedirs(log_dir, exist_ok=True)
            fpath = os.path.join(log_dir, f"{datetime.now(BJ_TZ).strftime('%Y%m%d')}.log")
            with open(fpath, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

# ========== 头寸对象 ==========
@dataclass
class Position:
    symbol: str
    direction: int
    qty: float
    entry_price: float
    sl_price: float
    tp_price: float
    entry_ts: int
    open_order_id: str
    R: float
    breakeven_trigger_r: float
    breakeven_offset: float
    breakeven_triggered: bool = False
    trail_dist_r: float = 0
    trail_enable: bool = False
    peak_pnl_pct: float = 0.0
    highest_price: float = 0.0
    lowest_price: float = 1e9
    funding_pnl: float = 0.0
    fees_paid: float = 0.0
    exit_mark: Optional[float] = None   # 最近一次mark (用于LocalPaperBroker结算)

# ========== 组合调度主类 ==========
class LivePortfolio:
    def __init__(self):
        os.makedirs(PATHS["state_dir"], exist_ok=True)
        os.makedirs(PATHS["trade_log_dir"], exist_ok=True)
        self.cfg_per_symbol: Dict[str, Any] = {}
        self.pipes: Dict[str, LiveDataPipe] = {}
        self.signals: Dict[str, LiveSignalEngine] = {}
        self.positions: Dict[str, Optional[Position]] = {s: None for s in PORTFOLIO["symbols"]}
        # ===== pending_orders 按 oid 索引 (之前按 sym 索引 → BTC/SOL 一次挂多+空 2 张时, 后一张覆盖前一张 →
        #   成交回调 on_fill 找不到对应 pending 的 position, GUI "当前持仓" 不更新, 这是根因之一) =====
        self.pending_orders: Dict[str, Dict[str, Any]] = {}   # key: oid (str)
        # 辅助: 每个 sym 当前的挂单oids (用于 GUI 面板展示"⏳挂单中"的最近1条 — 一般只有1方向成交 另一方向仍挂 所以多oid时 展示首张)
        self._pending_oids_per_sym: Dict[str, List[str]] = {s: [] for s in PORTFOLIO["symbols"]}
        self.last_signal_ts: Dict[str, int] = {}
        self.consec_sl_count: Dict[str, int] = {s: 0 for s in PORTFOLIO["symbols"]}
        self.consec_sl_cooldown_until: Dict[str, int] = {s: 0 for s in PORTFOLIO["symbols"]}
        # 手动平仓冷却: 手动平仓后 30 分钟内自动化不重新开仓 (避免"平完立即重开")
        self.manual_cooldown_until: Dict[str, int] = {s: 0 for s in PORTFOLIO["symbols"]}
        self.MANUAL_CLOSE_COOLDOWN_SECONDS = 30 * 60
        self.dd_cb_cooldown_until = 0
        self._stop = threading.Event()
        # ===== UI 实时同步钩子 (GUI 注册后, log_trade / 状态变更 会回调推送) =====
        #   on_trade(trade_dict): 每有开/平仓 log_trade 时触发
        #   on_state_change(): 持仓/挂单 状态变化时触发 (GUI 无需等到下一个 10s equity tick)
        self._ui_callbacks: Dict[str, list] = {"on_trade": [], "on_state_change": []}

        # ‼️ 按 MODE 自动选择 Broker 实现 (必须先造 broker, 再拿它的初始权益初始化 peak 基线 — 旧 bug: 顺序反了)
        self.broker = build_broker(MODE)
        # PAPER_LOCAL → 撮合引擎回调：订单到价成交后把position同步过来
        if isinstance(self.broker, LocalPaperBroker):
            self.broker._on_fill_cb = self._paper_on_fill

        # ======================================
        # 🔴 【爆仓 BUG 修复-4】peak_equity / start_equity 初始值 要与 broker.query_account_equity 初始返回一致
        #  旧实现 1: 一律 = PORTFOLIO["real_capital"] = 10,000 (硬编码 10k, 但 PAPER_LOCAL = 100k → 基线错位)
        #  旧实现 2: init_eq = self.broker 写在了 self.broker = build_broker(...) 之前 → AttributeError (这次启动 crash 的直接原因)
        # ======================================
        init_eq = self.broker.query_account_equity()
        if init_eq <= 0:
            init_eq = (PAPER_LOCAL_CFG.get("virtual_initial_capital")
                       if isinstance(self.broker, LocalPaperBroker)
                       else PORTFOLIO["real_capital"])
        self.peak_equity = float(init_eq)
        self.start_equity = float(init_eq)

        self._init_symbols()

    # ---------- 初始化 ----------
    def _init_symbols(self):
        data_dir = PATHS.get("data_dir", "")
        # 根据 MODE 选择 data_pipe 的 REST host (PUBLIC 接口，不需要凭据，所以 PAPER_LOCAL 也 OK)
        if MODE == RunMode.PAPER_TESTNET:
            pipe_host = (GATE_IO.get("testnet") or {}).get("base_url")
        else:
            # PAPER_LOCAL / REAL 都用 real base_url (从实盘 Gate 拉公开行情源)
            pipe_host = (GATE_IO.get("real") or {}).get("base_url") or GATE_IO.get("base_url")

        # ====== 启动前先把三个 klines.db 从 Gate REST 补齐到最新 minute ======
        for sym_key, contract in GATE_IO["contracts"].items():
            if sym_key not in PORTFOLIO["symbols"]:
                continue
            db_path = os.path.join(data_dir, sym_key.lower() + "_usdt", "klines.db")
            try:
                from data_pipe import sync_db_from_gate
                r = sync_db_from_gate(sym_key, contract, db_path=db_path, verbose=False)
                if r.get("inserted", 0) > 0 or r.get("gap_min", 999) > 2:
                    print(f"[{MODE.value}] [{sym_key}] DB 补齐: inserted={r.get('inserted')} pages={r.get('pages')} gap={r.get('gap_min')}min → last={r.get('db_last_after')}")
            except Exception as e:
                print(f"[{MODE.value}] [{sym_key}] DB 补齐失败(非致命): {e}")

        # ====== 🆕 启动前同步一次 LSR 大户多空比 (增量) ======
        # Gate 免费 API (公开 / 无需 KEY), 失败不影响交易 (仅丢失LSR过滤功能)
        print(f"\n[{MODE.value}] ====== 同步 LSR 大户持仓多空比 (增量) ======")
        _fetch_lsr_ok = False
        try:
            fetch_script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fetch_lsr_gateio_v2.py")
            if os.path.exists(fetch_script):
                import subprocess
                # 双保险: ① env 强制 PYTHONIOENCODING=utf-8 让子进程 stdout 本身就输出 utf-8
                #         ② text + encoding=utf-8 + errors=replace 父进程解码侧不抛
                _env = os.environ.copy()
                _env["PYTHONIOENCODING"] = "utf-8:replace"
                _env["PYTHONUTF8"] = "1"
                cp = subprocess.run(
                    [sys.executable, fetch_script, "incremental"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=300,
                    cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    env=_env,
                )
                _fetch_lsr_ok = (cp.returncode == 0)
                _out = (cp.stdout or "").strip()[-800:]
                _err = (cp.stderr or "").strip()[-600:]
                print(f"[LSR sync] exit={cp.returncode}  stdout_last1k: {_out}"[:1200])
                if _err:
                    print(f"[LSR sync] stderr_last1k: {_err}"[:1000])
            else:
                print(f"[LSR sync] 跳过: 找不到 {fetch_script}")
        except Exception as e:
            print(f"[LSR sync] 执行失败(非致命): {e}")

        for sym_key, contract in GATE_IO["contracts"].items():
            if sym_key not in PORTFOLIO["symbols"]:
                continue
            cfg = get_config(sym_key)
            self.cfg_per_symbol[sym_key] = cfg
            db_path = os.path.join(data_dir, sym_key.lower() + "_usdt", "klines.db")
            preload = preload_from_db(sym_key, db_path)
            pipe = LiveDataPipe(sym_key, contract, preload_bins=preload, db_path=db_path)
            pipe.start_polling(host_url=pipe_host)
            # 如果 LSR 同步成功, 显式 refresh 一次 (把刚写进去的数据装到内存)
            if _fetch_lsr_ok:
                try: pipe.refresh_lsr_from_db()
                except Exception: pass
            self.pipes[sym_key] = pipe
            self.signals[sym_key] = LiveSignalEngine(sym_key, cfg, pipe)
            lsr_on = getattr(cfg, 'USE_LSR_FILTER', False)
            log(f"[初始化 {sym_key}] Config v={STRATEGY_VERSIONS.get(sym_key,'?')}  "
                f"Breakout={cfg.BREAKOUT_MODE} POS={cfg.POSITION_PCT*100:.1f}% "
                f"L={cfg.LONG_MULT} S={cfg.SHORT_MULT} SL={cfg.SL_MULT} TP={cfg.TP_MULT}  "
                f"LSR={'开' if lsr_on else '关'}")

    # ---------- 主循环 ----------
    def run_forever(self, interval_sec: float = 5.0):
        log("[启动] 组合实盘系统")
        log(f"[启动] BROKER = {self.broker.MODE_LABEL}")
        log(f"[启动] 品种={PORTFOLIO['symbols']} 权重={PORTFOLIO['weights']} "
            f"scale={PORTFOLIO['scale_factor']} global_dry_run={TRADING.get('dry_run')}")
        if MODE == RunMode.REAL:
            log("[启动] ⚠️⚠️⚠️  REAL 模式 = 真实资金交易！如不是本意请立即Ctrl+C退出改 config.MODE")
        try:
            on_engine_start(self.broker.MODE_LABEL, self.current_equity())
        except Exception:
            pass
        last_hb = 0
        _last_lsr_db_refresh = int(time.time())   # 最近一次从DB读LSR到内存 (每小时)
        _last_lsr_api_sync    = int(time.time())   # 最近一次调 fetch_lsr_gateio_v2 incremental (每6小时)
        _LSR_API_SYNC_INTERVAL = 6 * 3600          # Gate API 限制180天, 每6小时增量跑一次完全够
        _LSR_DB_REFRESH_INTERVAL = 3600            # 内存刷新更快 (在 API 没跑时, 也能把 DB 里刚写入的新行吃到内存)
        fetch_script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fetch_lsr_gateio_v2.py")

        while not self._stop.is_set():
            try:
                now = int(time.time())

                # === 每小时 refresh LSR 内存 (避免 incremental 脚本在外部写入了新行, 本进程还不知道) ===
                if now - _last_lsr_db_refresh >= _LSR_DB_REFRESH_INTERVAL:
                    _last_lsr_db_refresh = now
                    for s, p in self.pipes.items():
                        try: p.refresh_lsr_from_db()
                        except Exception as e: print(f"[{s}] LSR DB刷新失败(非致命): {e}")
                    log(f"[LSR] 内存刷新完成 ({len(PORTFOLIO['symbols'])} 品种)")

                # === 每 6 小时调一次 LSR incremental ===
                if (now - _last_lsr_api_sync >= _LSR_API_SYNC_INTERVAL
                        and os.path.exists(fetch_script)):
                    _last_lsr_api_sync = now
                    try:
                        import subprocess
                        _env = os.environ.copy()
                        _env["PYTHONIOENCODING"] = "utf-8:replace"
                        _env["PYTHONUTF8"] = "1"
                        cp = subprocess.run(
                            [sys.executable, fetch_script, "incremental"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=600,
                            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            env=_env,
                        )
                        ok = (cp.returncode == 0)
                        log(f"[LSR] 6h增量同步 exit={cp.returncode} ok={ok}")
                        _out = (cp.stdout or "").strip()
                        if _out:
                            log(f"[LSR] stdout: {_out[-400:]}")
                        if ok:
                            # 拉成功立刻把新行读进内存
                            for s, p in self.pipes.items():
                                try: p.refresh_lsr_from_db()
                                except Exception: pass
                    except Exception as e:
                        log(f"[LSR] 6h增量同步失败(非致命): {e}")

                if not self._global_risk_gate(now):
                    time.sleep(5)
                    continue
                for sym in PORTFOLIO["symbols"]:
                    self._tick_symbol(sym, now)
                # Tick撮合 (LocalPaperBroker用)
                # User 实测 bug 修正: 之前只传 last_close → 1m wick 穿 STOP 看不见 (影线扫过不成交)
                #   现在传 (close, high, low) 本分钟极值, 撮合引擎 用 [lo..hi] 整段区间扫描 STOP 触发/到价.
                if isinstance(self.broker, LocalPaperBroker):
                    for sym in PORTFOLIO["symbols"]:
                        ohlc = self.pipes[sym].last_ohlc()
                        mark, high, low, _ = ohlc
                        if mark > 0:
                            # ======================================
                            # 🔴 【爆仓 BUG 修复-2 配套】每 tick 把最新 mark 推给 broker,
                            #   供 query_account_equity 计算 unrealized (否则 cash-only → eq 永远钉死)
                            # ======================================
                            self.broker.set_position_mark_ref(sym, mark)
                            self.broker.on_price_tick(sym, mark, now, high=high, low=low)

                if now - last_hb >= TRADING.get("heartbeat_interval_seconds", 60):
                    last_hb = now
                    self._heartbeat(now)
            except Exception as e:
                log(f"[主循环异常] {e}")
                traceback.print_exc()
            for _ in range(int(interval_sec * 2)):
                if self._stop.is_set():
                    break
                time.sleep(0.5)

    # ---------- 单品种 tick ----------
    def _tick_symbol(self, sym: str, now: int):
        cfg = self.cfg_per_symbol[sym]
        pipe = self.pipes[sym]
        se = self.signals[sym]
        contract = GATE_IO["contracts"][sym]

        self._refresh_position(sym, contract)

        if self.positions[sym] is not None:
            mark = pipe.last_close()
            # ======================================
            # 🔴 【回测对齐 遗漏-1】SL/TP 判定 必须用 1m bar 的 high/low + gap-open 保守规则,
            #   而不是 只看 mark=close (否则 wick 穿 SL 没触, 或 gap open 穿 SL 用更差 open 成交 没体现)
            #   对齐 回测 backtest.py L699-731 (SL) / L752-758 (TP)
            # ======================================
            try:
                _, _h, _l, _o = self.pipes[sym].last_ohlc()
                bar_high = _h if _h and _h > 0 else mark
                bar_low  = _l if _l and _l > 0 else mark
                bar_open = _o if _o and _o > 0 else mark
            except Exception:
                bar_high = bar_low = bar_open = mark
            self._check_tp_sl_be(sym, mark, now,
                                 bar_high=bar_high, bar_low=bar_low, bar_open=bar_open)

        if now < self.consec_sl_cooldown_until.get(sym, 0):
            return
        if now < self.manual_cooldown_until.get(sym, 0):
            # 手动平仓冷却: 不开新仓 (TP/SL 仍正常工作, 因为上面 _check_tp_sl_be 在 return 之前就执行了)
            return
        entry_interval = cfg.ENTRY_INTERVAL
        # ============================================================
        # ✅ 对齐 回测 backtest.py:L986: timestamp % 14400 == 0
        #   即 只在 Unix epoch 4h 栅格（北京 08/12/16/20/00/04 点）才触发信号
        #   这样 实盘 每次 用的 open_ref 就是 回测 当时那根 4h-check 的 1m open
        # ============================================================
        if now % entry_interval != 0:
            # 不精确对齐：等最接近的下一个 epoch 栅格点（每秒 tick 总会 命中）
            # 但直接 now % interval 会因为 tick 间隔 2s 可能跳过 14400 的倍数
            # → 改用 "now >= 下一个栅格点" 判定
            next_grid = ((now // entry_interval) + 1) * entry_interval
            if now < next_grid:
                return
        # 额外防止 同一栅格 重复触发 (live tick 每 2s 跑一次)
        if self.last_signal_ts.get(sym, 0) >= (now // entry_interval) * entry_interval:
            return
        self.last_signal_ts[sym] = now

        result = se.evaluate(now)
        self.last_signal_ts[sym] = now
        orders = result.get("orders", [])
        if not orders:
            return
        eq = self.current_equity()
        scale = self._dd_position_scale(eq)
        weight = PORTFOLIO["weights"][PORTFOLIO["symbols"].index(sym)]
        total_alloc_usd = eq * weight * PORTFOLIO["scale_factor"]
        per_trade_risk_usd = total_alloc_usd * cfg.POSITION_PCT * scale
        position_qty = max(per_trade_risk_usd * cfg.LEVERAGE, 0.01)
        max_hard = eq * RISK.get("max_position_pct_per_symbol", 0.02) * cfg.LEVERAGE
        if position_qty > max_hard:
            log(f"[风控 {sym}] 下单量 {position_qty:.2f} > 硬上限 {max_hard:.2f}, 裁剪")
            position_qty = max_hard

        if self.positions[sym] is not None:
            return
        for o in orders:
            self._place_entry(sym, contract, o, position_qty, eq, now)

    # ---------- 开仓挂单 ----------
    def _place_entry(self, sym, contract, order_sig, qty, equity, now_ts):
        cfg = self.cfg_per_symbol[sym]
        direction = order_sig["direction"]
        price = round(order_sig["price"], 6)
        R = order_sig["R"]
        is_stop = order_sig.get("type") == "stop_limit"
        stop_trigger = price if is_stop else None

        # 🔧 FIX: 先创建临时 Position 算 SL/TP, 让 Gate 下单时就带内置 TP/SL
        pos = Position(
            symbol=sym, direction=direction, qty=qty, entry_price=price,
            sl_price=0, tp_price=0, entry_ts=now_ts, open_order_id="", R=R,
            breakeven_trigger_r=cfg.BREAKEVEN_TRIGGER_R,
            breakeven_offset=cfg.BREAKEVEN_OFFSET,
            trail_enable=cfg.TRAIL_ENABLE,
            trail_dist_r=cfg.TRAIL_DIST_R,
        )
        self._calc_sl_tp(pos, price, direction, cfg)

        or_: OrderResult = self.broker.place_conditional_limit(
            sym, contract, direction, price, qty,
            stop_trigger_price=stop_trigger, reduce_only=False,
            sl_price=pos.sl_price if not is_stop else None,   # ⚠️ BK=True stop-limit 不能带, 成交后补挂
            tp_price=pos.tp_price if not is_stop else None,
        )
        if not or_.ok:
            return
        # pos 已在上面创建好, 只更新 open_order_id
        pos.open_order_id = or_.oid
        # 按 oid 索引, 允许多+空 2 单同时 pending (之前按 sym 索引会互相覆盖)
        oid_str = str(or_.oid)
        self.pending_orders[oid_str] = {
            "oid": or_.oid, "sym": sym, "price": price, "qty": qty,
            "direction": direction, "position": pos,
            "placed_ts": now_ts, "dry": or_.dry,
        }
        if oid_str not in self._pending_oids_per_sym[sym]:
            self._pending_oids_per_sym[sym].append(oid_str)

        if isinstance(self.broker, LocalPaperBroker):
            # PaperBroker已经把订单入了订单簿, 后面tick撮合会触发回调.
            self.broker.set_position_ref(sym, None)  # 先清旧的占位
        elif or_.dry:
            # Testnet/REAL broker 的 dry回退 → 直接模拟成交
            self._simulate_fill(sym, price, now_ts)

    def _calc_sl_tp(self, pos: Position, entry: float, direction: int, cfg):
        if direction == 1:
            sl_diff = pos.R * cfg.SL_MULT
            max_sl_drop = entry * getattr(cfg, 'SL_PRICE_CAP_PCT', 1.0)
            sl_diff = min(sl_diff, max_sl_drop)
            pos.sl_price = max(entry - sl_diff, entry * 0.001)
            pos.tp_price = entry + pos.R * cfg.TP_MULT
            pos.highest_price = entry
        else:
            sl_diff = pos.R * cfg.SL_MULT
            max_sl_rise = entry * getattr(cfg, 'SL_PRICE_CAP_PCT', 1.0)
            sl_diff = min(sl_diff, max_sl_rise)
            pos.sl_price = entry + sl_diff
            pos.tp_price = entry - pos.R * cfg.TP_MULT
            pos.lowest_price = entry

    # ---------- 持仓/止损检查 ----------
    def _check_tp_sl_be(self, sym: str, mark_price: float, now_ts: int,
                        bar_high=None, bar_low=None, bar_open=None):
        """SL/TP 判定 (严格对齐回测 backtest.py L684-789)

        保守成交规则 (回测完全一致 ↕):
          1) SL (最优先, 保守):
             多: SL < open → 本 bar.low ≤ SL → 以 SL 价止损
                  SL ≥ open → gap 低开, open 已经穿 SL → 以 更差 open 价成交
             空: SL > open → bar.high ≥ SL → SL 价
                  SL ≤ open → gap 高开 → 更差 open 价
          2) TP (极端有利 价):
             多: bar.high ≥ TP → TP 价成交
             空: bar.low  ≤ TP → TP 价成交
          3) 保本: 同回测 L761-773 → 触发距离 = R×BREAKEVEN_TRIGGER_R, 触发时 用 high(多)/low(空) 判定
          4) 追踪 stop: L776-789 → 只在保本已触发 后; 追踪 极值 high(多)/low(空) 推 SL
        """
        pos = self.positions[sym]
        if pos is None:
            return
        pos.exit_mark = mark_price
        cfg = self.cfg_per_symbol[sym]
        dir_ = pos.direction
        # 缺省 bar 极值: 退化到 mark (兼容旧调用)
        h = bar_high if bar_high and bar_high > 0 else mark_price
        l = bar_low  if bar_low  and bar_low  > 0 else mark_price
        o = bar_open if bar_open and bar_open > 0 else mark_price

        # ============ Step 1: SL (最优先 — 回测 L699-731) ============
        hit = False
        reason = ""
        exit_price = 0.0
        if dir_ == 1:
            pos.highest_price = max(pos.highest_price, h)  # 追踪极值: 用 bar 高点
            if pos.sl_price < o:
                # SL 在 open 下方 → 正常回落触 SL
                sl_hit = (l <= pos.sl_price)
                exit_price = pos.sl_price
            else:
                # SL ≥ open → 跳空低开 (gap open), open 已经穿 SL, 用更差 open 成交
                sl_hit = True
                exit_price = o
            if sl_hit:
                hit = True
                reason = "SL" if not pos.breakeven_triggered else "SL(保本)"
                # 保本 → SL 在 entry 之上 → 实际应算 "保本/追踪" (更合理标签, 同回测 L708-713)
                if pos.breakeven_triggered and pos.sl_price >= pos.entry_price * (1 + 0.0005):
                    reason = "追踪止盈"
                elif pos.breakeven_triggered:
                    reason = "保本"
        else:
            pos.lowest_price = min(pos.lowest_price, l)  # 追踪极值: 用 bar 低点
            if pos.sl_price > o:
                # SL 在 open 上方 → 反弹触 SL
                sl_hit = (h >= pos.sl_price)
                exit_price = pos.sl_price
            else:
                # SL ≤ open → gap 高开, 用 更差 open 成交
                sl_hit = True
                exit_price = o
            if sl_hit:
                hit = True
                reason = "SL" if not pos.breakeven_triggered else "SL(保本)"
                if pos.breakeven_triggered and pos.sl_price <= pos.entry_price * (1 - 0.0005):
                    reason = "追踪止盈"
                elif pos.breakeven_triggered:
                    reason = "保本"
        if hit:
            self._close_position(sym, reason, exit_price, now_ts)
            return

        # ============ Step 2: 保本触发 (BE) — 回测 L761-773 ============
        # 注意 保本触发 用 "最有利 价" 判 (多 high - entry ≥ 触发距离; 空 entry - low ≥ 触发距离)
        if dir_ == 1:
            delta_from_entry_fav = h - pos.entry_price
            if (cfg.BREAKEVEN_ENABLE and not pos.breakeven_triggered
                    and pos.R > 0 and cfg.BREAKEVEN_TRIGGER_R > 0):
                trigger_dist = pos.R * cfg.BREAKEVEN_TRIGGER_R
                if delta_from_entry_fav >= trigger_dist:
                    pos.breakeven_triggered = True
                    pos.sl_price = pos.entry_price * (1 + cfg.BREAKEVEN_OFFSET)
                    log(f"[保本触发 {sym}] 多  SL移到保本位 {pos.sl_price:.4f}")
            # ============ Step 3: 追踪 stop (保本后) — 回测 L776-789 ============
            if cfg.TRAIL_ENABLE and pos.breakeven_triggered and pos.R > 0:
                trail_dist = pos.R * cfg.TRAIL_DIST_R
                new_sl = pos.highest_price - trail_dist
                if new_sl > pos.sl_price and new_sl < pos.tp_price:
                    pos.sl_price = new_sl
            # ============ Step 4: TP — 回测 L752-758 ============
            if h >= pos.tp_price:
                self._close_position(sym, "TP", pos.tp_price, now_ts)
                return
        else:
            delta_from_entry_fav = pos.entry_price - l
            if (cfg.BREAKEVEN_ENABLE and not pos.breakeven_triggered
                    and pos.R > 0 and cfg.BREAKEVEN_TRIGGER_R > 0):
                trigger_dist = pos.R * cfg.BREAKEVEN_TRIGGER_R
                if delta_from_entry_fav >= trigger_dist:
                    pos.breakeven_triggered = True
                    pos.sl_price = pos.entry_price * (1 - cfg.BREAKEVEN_OFFSET)
                    log(f"[保本触发 {sym}] 空  SL移到保本位 {pos.sl_price:.4f}")
            if cfg.TRAIL_ENABLE and pos.breakeven_triggered and pos.R > 0:
                trail_dist = pos.R * cfg.TRAIL_DIST_R
                new_sl = pos.lowest_price + trail_dist
                if new_sl < pos.sl_price and new_sl > pos.tp_price:
                    pos.sl_price = new_sl
            if l <= pos.tp_price:
                self._close_position(sym, "TP", pos.tp_price, now_ts)
                return


    # ---------- 平仓 ----------
    def _close_position(self, sym: str, reason: str, mark_price: float, now_ts: int):
        pos = self.positions[sym]
        if pos is None:
            return
        pos.exit_mark = mark_price
        cfg = self.cfg_per_symbol[sym]
        pnl_pct = (mark_price - pos.entry_price) / pos.entry_price * pos.direction * cfg.LEVERAGE
        is_win = pnl_pct > 0
        log(f"[平仓 {sym}] {reason} entry={pos.entry_price:.4f} mark={mark_price:.4f} "
            f"pnl%={pnl_pct*100:+.2f}% win={is_win} qty={pos.qty:.2f}")
        self.broker.close_position(pos, GATE_IO["contracts"][sym], market=True)
        self._log_trade({
            "symbol": sym, "ts": now_ts,
            "dt": datetime.fromtimestamp(now_ts, tz=BJ_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "mode": MODE.value,
            "direction": "long" if pos.direction > 0 else "short",
            "entry_price": pos.entry_price, "exit_price": mark_price,
            "qty": pos.qty, "R": pos.R,
            "pnl_pct": pnl_pct, "reason": reason,
            "fees": pos.fees_paid, "funding_pnl": pos.funding_pnl,
            "is_win": is_win,
        })
        if is_win:
            self.consec_sl_count[sym] = 0
        else:
            self.consec_sl_count[sym] += 1
            limit = cfg.CONSECUTIVE_SL_LIMIT
            if limit > 0 and self.consec_sl_count[sym] >= limit:
                cooldown = cfg.CONSECUTIVE_SL_COOLDOWN_HOURS * 3600
                if cooldown <= 0:
                    cooldown = 14400
                self.consec_sl_cooldown_until[sym] = now_ts + cooldown
                cool_h = cooldown // 3600
                log(f"[连亏熔断 {sym}] {self.consec_sl_count[sym]}次止损，冷却{cool_h:.0f}小时")
                try:
                    on_consec_sl_cool(sym, self.consec_sl_count[sym], limit, cool_h)
                except Exception:
                    pass
        self.positions[sym] = None
        if isinstance(self.broker, LocalPaperBroker):
            self.broker.set_position_ref(sym, None)
        # GUI 立即刷新当前持仓 + 表格
        self._notify_state_change()

    # ---------- 工具方法 ----------
    def _refresh_position(self, sym: str, contract: str):
        """
        PAPER_LOCAL:   由撮合引擎回调 _paper_on_fill 直接写 positions，这里只需同步给 Broker 引用
        PAPER_TESTNET: 每 tick 从 Gate Testnet 查持仓
        REAL:          每 tick 从 Gate 真实查持仓
        """
        if isinstance(self.broker, LocalPaperBroker):
            return
        p = self.broker.query_position(contract, sym)
        if p is not None:
            # 返回 dict 或 Position
            if isinstance(p, dict):
                if self.positions[sym] is None:
                    # 🔧 首次检测到新持仓 → 撤 Gate 上所有入场挂单 (对齐回测 L646 cancel_all_orders)
                    # cancel_all 只撤 FuturesOrder, 不碰 FuturesPriceTriggeredOrder (SL/TP 条件单)
                    try: self.broker.cancel_all(contract)
                    except Exception as _e: log(f"[撤入场挂单 {sym}] {_e}")
                    self.positions[sym] = Position(
                        symbol=sym, direction=int(p["direction"]), qty=float(p["qty"]),
                        entry_price=float(p["entry_price"]),
                        sl_price=0, tp_price=0, entry_ts=int(time.time()),
                        open_order_id="", R=0,
                        breakeven_trigger_r=self.cfg_per_symbol[sym].BREAKEVEN_TRIGGER_R,
                        breakeven_offset=self.cfg_per_symbol[sym].BREAKEVEN_OFFSET,
                    )
            elif isinstance(p, Position):
                self.positions[sym] = p
            # 交易所已有真持仓 → 本 sym 的所有 pending 开仓挂单 都应清掉 (避免重复开仓)
            # 🔧 注意: 不要在持仓检测时调 broker.cancel_all — 会把程序自己刚挂的入场单撤掉!
            # cancel_all 只应在: 新4h栅格清旧单 / 入场成交后撤另一方向 / 平仓 时调用
            for oid in list(self._pending_oids_per_sym.get(sym, [])):
                self.pending_orders.pop(oid, None)
            self._pending_oids_per_sym[sym] = []
        elif self.positions.get(sym) is not None:
            log(f"[同步 {sym}] 交易所无持仓，本地清仓")
            self.positions[sym] = None

    def _paper_on_fill(self, sym: str, paper_order, fill_price: float, now_ts: int):
        """PAPER_LOCAL 撮合回调：订单到价成交
        参数 paper_order.oid = 下单时 LocalPaperBroker.place_conditional_limit 返回的 or_.oid (一一对应)
        用 oid 作为 key 查 pending (而不是按 sym 查), 因为 BTC/SOL 会同时挂 多+空 2 条 entry,
        之前按 sym 索引 → 后单覆盖前单 → 成交回调找不到 position → GUI "当前持仓" 不更新.
        """
        if getattr(paper_order, "reduce_only", False):
            return   # reduce-only (比如平仓单) 不需要更新持仓，_close_position已经处理
        oid = getattr(paper_order, "oid", None)
        oid_str = str(oid) if oid is not None else None
        pending = self.pending_orders.get(oid_str) if oid_str else None
        # 兜底: 若 oid 没命中, 但该 sym 还有 pending, 找方向一致的第一条 (兼容 意外情况)
        if pending is None:
            for o in list(self._pending_oids_per_sym.get(sym, [])):
                p = self.pending_orders.get(o)
                if p and p.get("direction") == getattr(paper_order, "direction", 0):
                    pending = p
                    oid_str = o
                    break
        if pending is None:
            return
        pos = pending["position"]
        pos.entry_price = fill_price
        pos.entry_ts = now_ts
        cfg = self.cfg_per_symbol[sym]
        self._calc_sl_tp(pos, fill_price, pos.direction, cfg)
        # 只有该 sym 当前没持仓 才去写 positions (避免同一 tick 先成交多后成交空 → 后成交覆盖)
        filled_accepted = False
        if self.positions[sym] is None:
            self.positions[sym] = pos
            self.broker.set_position_ref(sym, pos)
            filled_accepted = True
        else:
            log(f"[开仓 {sym}] ⚠️ {sym} 当前已有持仓 {self.positions[sym].direction}, 丢弃 {pos.direction} 方向成交 (应该是另一方向 pending 仍在挂, 等 cancel)")
        log(f"[开仓 {sym}] {'多' if pos.direction > 0 else '空'} qty={pos.qty:.2f} "
            f"@{pos.entry_price:.4f}  SL={pos.sl_price:.4f} TP={pos.tp_price:.4f} R={pos.R:.3f}")
        # 记录开仓日志
        trade_record = {
            "type": "OPEN", "symbol": sym, "ts": now_ts,
            "dt": datetime.fromtimestamp(now_ts, tz=BJ_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "mode": MODE.value,
            "direction": "long" if pos.direction > 0 else "short",
            "entry_price": pos.entry_price, "exit_price": None,
            "qty": pos.qty, "R": pos.R,
        }
        self._log_trade(trade_record)
        # 从 pending 移除 (含索引) — 不管 accepted 与否, 本 oid 成交了都要清
        self.pending_orders.pop(oid_str, None)
        try:
            self._pending_oids_per_sym[sym].remove(oid_str)
        except ValueError:
            pass
        # 关键修正 (UI 持仓显示 ⏳挂单中 不更新 bug 根因 fix):
        #   - 接受持仓 → 同一 sym 还挂着的 反向 STOP → 必须把 broker 撤掉的同时, 把 portfolio.pending_orders 侧也清掉!
        #     (之前只调 broker.cancel_all, portfolio 仍有残留 → GUI 每次 capture 都拿到这个旧 pending → "当前持仓"永远写 ⏳挂单中)
        if filled_accepted:
            for other_oid in list(self._pending_oids_per_sym.get(sym, [])):
                p = self.pending_orders.get(other_oid)
                if p and p.get("direction") * pos.direction < 0:
                    # 1) broker 侧撤 (已经可能 由外层调用过了, 但保险再撤一次 幂等)
                    try:
                        self.broker.cancel_all(GATE_IO["contracts"][sym])
                    except Exception:
                        pass
                    # 2) portfolio 侧同步清 (否则 GUI 以为还挂着)
                    self.pending_orders.pop(other_oid, None)
                    try:
                        self._pending_oids_per_sym[sym].remove(other_oid)
                    except ValueError:
                        pass
        self._notify_state_change()

    def _simulate_fill(self, sym: str, price: float, now_ts: int):
        """仅给 GateApiBroker(dry回退) 用的简化成交模拟 —— 按 sym 方向匹配第一条 pending"""
        po = None
        match_oid = None
        for o in list(self._pending_oids_per_sym.get(sym, [])):
            p = self.pending_orders.get(o)
            if p:
                po = p
                match_oid = o
                break
        if po is None:
            return
        self.pending_orders.pop(match_oid, None)
        try:
            self._pending_oids_per_sym[sym].remove(match_oid)
        except ValueError:
            pass
        pos = po["position"]
        pos.entry_price = price
        pos.entry_ts = now_ts
        cfg = self.cfg_per_symbol[sym]
        self._calc_sl_tp(pos, price, pos.direction, cfg)
        self.positions[sym] = pos
        log(f"[开仓(dry模拟成交) {sym}] {'多' if pos.direction>0 else '空'} qty={pos.qty:.2f} "
            f"@{pos.entry_price:.4f}  SL={pos.sl_price:.4f} TP={pos.tp_price:.4f} R={pos.R:.3f}")

    def _dd_position_scale(self, equity: float) -> float:
        if self.peak_equity <= 0:
            self.peak_equity = equity
        if equity > self.peak_equity:
            self.peak_equity = equity
        max_of_all = 0
        for sym in PORTFOLIO["symbols"]:
            cfg = self.cfg_per_symbol[sym]
            if not cfg.DD_DYNAMIC_POSITION_ENABLE:
                continue
            thresh = cfg.DD_DYNAMIC_POSITION_THRESH
            mscale = cfg.DD_DYNAMIC_POSITION_MIN_SCALE
            dd = (self.peak_equity - equity) / max(self.peak_equity, 1e-9)
            if dd < thresh:
                return 1.0
            scale = max(mscale, 1.0 - (dd - thresh) / thresh)
            max_of_all = max(max_of_all, scale)
        return max_of_all if max_of_all > 0 else 1.0

    def current_equity(self) -> float:
        eq = self.broker.query_account_equity()
        if eq <= 0:
            # fallback: 用 初始化时的一致基线 (不再混用 real_capital=10k / virtual=100k)
            return max(self.start_equity, 1.0)
        return eq

    # ---------- 组合级风控 ----------
    def _global_risk_gate(self, now_ts: int) -> bool:
        if now_ts < self.dd_cb_cooldown_until:
            return False
        eq = self.current_equity()
        if eq <= 0:
            return True
        if eq > self.peak_equity:
            self.peak_equity = eq
        dd = (self.peak_equity - eq) / max(self.peak_equity, 1e-9)
        if RISK.get("circuit_break_total_dd_pct", 1) and dd >= RISK["circuit_break_total_dd_pct"]:
            log(f"[风控熔断] 账户总DD={dd*100:.1f}% ≥ {RISK['circuit_break_total_dd_pct']*100}%，全平 + 暂停"
                f"{RISK.get('cooldown_minutes_after_cb', 120)}分钟")
            self._audit("RISK_DD_CIRCUIT_BREAK",
                        dd_pct=round(dd*100, 2),
                        equity=round(eq, 2), peak_equity=round(self.peak_equity, 2),
                        cooldown_min=RISK.get("cooldown_minutes_after_cb", 120))
            try:
                on_risk_dd_cb(round(dd*100, 2), eq, self.peak_equity,
                              RISK.get("cooldown_minutes_after_cb", 120))
            except Exception:
                pass
            self._emergency_close_all(reason="全局DD熔断")
            self.dd_cb_cooldown_until = now_ts + RISK.get("cooldown_minutes_after_cb", 120) * 60
            return False
        return True

    def _emergency_close_all(self, reason: str):
        now_ts = int(time.time())
        for sym in list(self.positions.keys()):
            # 先撤掉该symbol的所有挂单 (开仓挂单 + 其他)
            contract = GATE_IO["contracts"][sym]
            try:
                self.broker.cancel_all(contract)
            except Exception as e:
                log(f"[紧急全平 撤单失败 {sym}] {e}")
            # 清掉本地 pending 挂单 (避免 GUI 继续显示挂单)
            for oid in list(self._pending_oids_per_sym.get(sym, [])):
                self.pending_orders.pop(oid, None)
            self._pending_oids_per_sym[sym] = []

            pos = self.positions.get(sym)
            if pos is not None:
                try:
                    mark = self.pipes[sym].last_close() or pos.entry_price
                except Exception:
                    mark = pos.entry_price
                self._close_position(sym, reason, mark, now_ts)
            # 设置手动冷却, 防止自动化立即重开
            self.manual_cooldown_until[sym] = now_ts + self.MANUAL_CLOSE_COOLDOWN_SECONDS
        self._audit("EMERGENCY_CLOSE_ALL", reason=reason)
        log(f"[紧急全平] {reason} 完成, 所有币种进入{self.MANUAL_CLOSE_COOLDOWN_SECONDS//60}分钟手动冷却")
        self._notify_state_change()

    # ---------- 手动平仓 (GUI 调用) ----------
    def manual_close_position(self, sym: str, reason: str = "MANUAL_CLOSE") -> bool:
        """单币手动平仓: ①撤挂单 ②按最新市价平仓 ③写trade日志 ④开30分钟冷却.
        返回 True 表示执行了平仓动作 (或该币种无持仓), False 表示异常.
        """
        if sym not in self.positions:
            return False
        now_ts = int(time.time())
        contract = GATE_IO["contracts"].get(sym)
        if not contract:
            return False
        try:
            # 1) 先撤所有挂单 (开仓/平仓挂单都撤, 避免下一秒挂单成交重开)
            try:
                self.broker.cancel_all(contract)
            except Exception as e:
                log(f"[手动平仓 撤单失败 {sym}] {e}")
            for oid in list(self._pending_oids_per_sym.get(sym, [])):
                self.pending_orders.pop(oid, None)
            self._pending_oids_per_sym[sym] = []

            pos = self.positions.get(sym)
            if pos is None:
                log(f"[手动平仓 {sym}] 当前无持仓, 已清空挂单并进入冷却")
                self.manual_cooldown_until[sym] = now_ts + self.MANUAL_CLOSE_COOLDOWN_SECONDS
                self._audit("MANUAL_COOLONLY", sym=sym, reason=reason)
                self._notify_state_change()
                return True
            before = dict(
                sym=sym, dir=("多" if pos.direction > 0 else "空"),
                qty=round(float(pos.qty), 4), entry=round(float(pos.entry_price), 4),
                reason=reason,
            )
            # 2) 用当前最新 close 作为 mark → 走 _close_position (统一写 trade log + consec_sl + UI刷新)
            try:
                mark = self.pipes[sym].last_close() or pos.entry_price
            except Exception:
                mark = pos.entry_price
            self._close_position(sym, reason, mark, now_ts)
            # 3) 30分钟内 tick_symbol 不重新开仓
            self.manual_cooldown_until[sym] = now_ts + self.MANUAL_CLOSE_COOLDOWN_SECONDS
            until_dt = datetime.fromtimestamp(self.manual_cooldown_until[sym], tz=BJ_TZ).strftime("%H:%M:%S")
            before["exit_mark"] = round(float(mark), 4)
            before["cooldown_until"] = until_dt
            self._audit("MANUAL_CLOSE_POSITION", **before)
            try:
                on_manual_close(sym, before["dir"], before["qty"],
                                round(float(mark), 4), reason)
            except Exception:
                pass
            log(f"[手动平仓 {sym}] 完成, 冷却至 {until_dt} ({self.MANUAL_CLOSE_COOLDOWN_SECONDS//60}分钟)")
            self._notify_state_change()
            return True
        except Exception as e:
            log(f"[手动平仓 {sym}] 异常: {e}\n{traceback.format_exc()}")
            self._audit("MANUAL_CLOSE_POSITION_FAILED", sym=sym, error=str(e))
            return False

    def manual_close_all(self, reason: str = "MANUAL_CLOSE_ALL") -> int:
        """遍历所有币种调用 manual_close_position, 返回成功平仓的持仓数."""
        total = 0
        for sym in list(PORTFOLIO["symbols"]):
            pos = self.positions.get(sym)
            ok = self.manual_close_position(sym, reason=reason)
            if ok and pos is not None:
                total += 1
        self._audit("MANUAL_CLOSE_ALL", reason=reason, closed_count=total)
        try:
            on_manual_close_all(reason, total)
        except Exception:
            pass
        log(f"[手动全平] 完成, 共处理 {total} 个持仓")
        return total

    def get_manual_cooldown_remaining(self, sym: str) -> int:
        """返回某币种手动平仓剩余冷却秒数 (GUI可以显示倒计时)"""
        now_ts = int(time.time())
        return max(0, self.manual_cooldown_until.get(sym, 0) - now_ts)

    # ---------- 心跳与日志 ----------
    def _heartbeat(self, now_ts: int):
        eq = self.current_equity()
        positions = {k: v for k, v in self.positions.items() if v is not None}
        sig = {}
        for s in PORTFOLIO["symbols"]:
            r = self.signals[s].evaluate(now_ts)
            safe_c = r.get("last_close") or r.get("open_ref") or 0
            sig[s] = {
                "R": round(r.get("R", 0), 4),
                "orders": len(r.get("orders", [])),
                "allow_buy": r.get("allow_buy"), "allow_sell": r.get("allow_sell"),
                "skips": r.get("skip_reasons", []),
                "close": round(safe_c, 2),
                "ADX": round(r.get("ADX"), 1) if isinstance(r.get("ADX"), (int, float)) else 0,
                "RSI": round(r.get("RSI"), 1) if isinstance(r.get("RSI"), (int, float)) else 50,
            }
        # ============ 对账 (每心跳必跑) ============
        try:
            diff = self._reconcile(now_ts)
        except Exception as e:
            diff = {"ERROR": str(e)}
            log(f"[对账 EXCEPTION] {e}\n{traceback.format_exc()}")
        log(f"[HEARTBEAT] eq={eq:,.0f} peak={self.peak_equity:,.0f}  "
            f"持仓数={len(positions)}: " + ", ".join([
                f"{k}{'多' if v.direction>0 else '空'}{v.qty:.0f}@{v.entry_price:.1f}"
                for k, v in positions.items()
            ]))
        log(f"  signal: {json.dumps(sig, ensure_ascii=False)}")
        if diff:
            log(f"  reconcile diff: {json.dumps(diff, ensure_ascii=False, default=str)}")
        state = {
            "mode": MODE.value,
            "broker": self.broker.MODE_LABEL,
            "ts": now_ts, "dt": datetime.fromtimestamp(now_ts, tz=BJ_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "equity": eq, "peak_equity": self.peak_equity,
            "positions": {k: asdict(v) if v else None for k, v in self.positions.items()},
            "signals": sig,
            "consec_sl_count": self.consec_sl_count,
            "consec_sl_cooldown_until": self.consec_sl_cooldown_until,
            "dd_cb_cooldown_until": self.dd_cb_cooldown_until,
        }
        try:
            with open(os.path.join(PATHS["state_dir"], "state.json"), "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False, indent=2, default=str)
        except Exception:
            pass

    def _log_trade(self, t):
        """写开/平仓交易记录 (jsonl 落盘) + 通知 GUI 实时 push 到右上交易记录表
        —— 之前只写文件 state.trades 不塞, 右上表格永远空, 这就是你问的"交易记录 0 行" fix"""
        try:
            fpath = os.path.join(PATHS["trade_log_dir"],
                                 f"trades_{datetime.now(BJ_TZ).strftime('%Y%m')}.jsonl")
            with open(fpath, "a", encoding="utf-8") as f:
                f.write(json.dumps(t, ensure_ascii=False) + "\n")
        except Exception:
            pass
        # 通知 GUI 回调: 把最新一条 trade 塞 state.trades + 立即刷新表格
        for cb in list(self._ui_callbacks.get("on_trade", [])):
            try:
                cb(dict(t))
            except Exception:
                pass

    def _audit(self, action: str, **kwargs):
        """审计日志: 所有"人工动作 / 异常状态 / 风控触发" 独立落盘 不与普通 trade 或 log 混
        文件: <trade_log_dir>/audit_YYYYMM.jsonl  (与 trades 同目录)
        字段: ts, dt, mode, action, payload...
        """
        rec = {
            "ts": int(time.time()),
            "dt": datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "mode": MODE.value,
            "broker": self.broker.MODE_LABEL,
            "action": action,
        }
        rec.update(kwargs)
        try:
            fpath = os.path.join(PATHS["trade_log_dir"],
                                 f"audit_{datetime.now(BJ_TZ).strftime('%Y%m')}.jsonl")
            with open(fpath, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass
        log(f"[AUDIT {action}] " + json.dumps(kwargs, ensure_ascii=False))

    # ---------- 持仓对账: 本地 positions vs Broker(Gate/Paper) 真实持仓 ----------
    def _reconcile(self, now_ts: int) -> dict:
        """每心跳执行一次:
        返回 diff = {symbol: 差异描述 dict or None}
        规则:
          - 本地有 / Broker 无 → Kill local + AUDIT(RECON_MISSING_LOCAL)
                (可能是外部 App 手动平仓，若不清除会导致 unrealized / global DD 算错)
          - Broker 有 / 本地无 → 补成 Orphan position 并进入本地管理(SL/TP用保守估计)
                AUDIT(RECON_ORPHAN_RESCUED) + 立即报警
          - 两边都有 / 方向相反 → 极危险: AUDIT(RECON_OPPOSITE) + 全局冷却 30 分钟 + 报警
          - 两边都有 / qty差额 >5% → AUDIT(RECON_QTY_DRIFT) 记录 (高频小滑点允许)
        """
        diff = {}
        any_serious = False
        for sym in PORTFOLIO["symbols"]:
            contract = GATE_IO["contracts"][sym]
            local_pos = self.positions.get(sym)
            # 1) Broker query: PAPER_LOCAL → self.broker._positions[sym], REAL → Gate list_positions
            try:
                broker_pos = self.broker.query_position(contract, sym)
            except Exception as e:
                log(f"[对账 {sym}] broker.query_position 异常: {e}")
                diff[sym] = {"error": str(e)}
                continue

            # Normalize broker side to dict: {direction:+1/-1, qty: float, entry_price: float} or None
            broker_side = None
            if broker_pos is not None:
                try:
                    if isinstance(broker_pos, dict):
                        d_raw = broker_pos.get("direction", broker_pos.get("dir", 0))
                        q_raw = broker_pos.get("qty", broker_pos.get("size", 0))
                        e_raw = broker_pos.get("entry_price", broker_pos.get("entry", 0))
                    else:
                        # dataclass / SDK object (Gate FuturesPosition)
                        d_raw = getattr(broker_pos, "direction",
                                        getattr(broker_pos, "dir", 0))
                        q_raw = getattr(broker_pos, "qty",
                                        getattr(broker_pos, "size", 0))
                        e_raw = getattr(broker_pos, "entry_price",
                                        getattr(broker_pos, "entry",
                                                getattr(broker_pos, "entry_price_val", 0)))
                    try:
                        direction_int = int(d_raw)
                    except (TypeError, ValueError):
                        # Gate SDK: long → +1, short → -1
                        s = str(d_raw).lower()
                        if s in ("long", "buy"):
                            direction_int = +1
                        elif s in ("short", "sell"):
                            direction_int = -1
                        else:
                            direction_int = 0
                    qty_f = float(q_raw) if q_raw not in (None, "") else 0.0
                    entry_f = float(e_raw) if e_raw not in (None, "") else 0.0
                    if abs(qty_f) > 1e-9 and direction_int != 0 and entry_f > 0:
                        broker_side = {
                            "direction": +1 if direction_int > 0 else -1,
                            "qty": abs(qty_f),
                            "entry_price": entry_f,
                        }
                except Exception as e:
                    log(f"[对账 {sym}] broker 仓位格式解析失败: {e}")
                    diff[sym] = {"error": f"parse: {e}"}
                    continue

            local_side = None
            if local_pos is not None:
                if getattr(local_pos, "qty", 0) and getattr(local_pos, "entry_price", 0):
                    local_side = {
                        "direction": +1 if local_pos.direction > 0 else -1,
                        "qty": float(local_pos.qty),
                        "entry_price": float(local_pos.entry_price),
                    }

            diff_entry = {"local": local_side, "broker": broker_side}

            # ---- Case A: 两边都没持仓 → OK ----
            if not local_side and not broker_side:
                # 但如果 PaperBroker._positions 残留了 None 之外的东西，清一下
                if isinstance(self.broker, LocalPaperBroker) and self.broker._positions.get(sym):
                    self.broker.set_position_ref(sym, None)
                continue

            # ---- Case B: 本地有 / Broker 无 ----
            if local_side and not broker_side:
                log(f"[对账 {sym}] ⚠️ 本地有持仓但 Broker 无 → 丢弃本地 (可能是 App 手动平仓)")
                self.positions[sym] = None
                if isinstance(self.broker, LocalPaperBroker):
                    self.broker.set_position_ref(sym, None)
                # 取消本地该币挂单
                for oid in list(self._pending_oids_per_sym.get(sym, [])):
                    self.pending_orders.pop(oid, None)
                self._pending_oids_per_sym[sym] = []
                diff_entry["action"] = "DROP_LOCAL"
                self._audit("RECON_MISSING_LOCAL", sym=sym,
                            local_qty=local_side["qty"], local_dir=local_side["direction"])
                try:
                    on_reconcile_event("RECON_MISSING_LOCAL", sym, diff_entry)
                except Exception:
                    pass
                diff[sym] = diff_entry
                continue

            # ---- Case C: Broker 有 / 本地无 (Orphan 救援) ----
            if not local_side and broker_side:
                log(f"[对账 {sym}] ⚠️ Broker 有{broker_side['qty']:.2f}本地无 → 自动接管为 Orphan Managed")
                # 用最新 cfg 填保守 SL/TP: SL=0.2×entry, TP=2×entry (避免一直裸奔)
                cfg = self.cfg_per_symbol[sym]
                sl_mult = getattr(cfg, "SL_MULT", 0.2) or 0.2
                tp_mult = getattr(cfg, "TP_MULT", 2.0) or 2.0
                dir_i = broker_side["direction"]
                entry = broker_side["entry_price"]
                sl_p = entry * (1 - sl_mult * dir_i)
                tp_p = entry * (1 + tp_mult * dir_i)
                orphan = Position(
                    symbol=sym, direction=dir_i, qty=broker_side["qty"],
                    entry_price=entry, sl_price=sl_p, tp_price=tp_p,
                    entry_ts=int(time.time()),
                    open_order_id=f"RECON_ORPHAN_{sym}_{now_ts}",
                    R=getattr(cfg, "R_MIN", 100) or 100,
                    breakeven_trigger_r=getattr(cfg, "BREAKEVEN_TRIGGER_R", 0.8) or 0.8,
                    breakeven_offset=getattr(cfg, "BREAKEVEN_OFFSET", 0.001) or 0.001,
                )
                self.positions[sym] = orphan
                if isinstance(self.broker, LocalPaperBroker):
                    self.broker.set_position_ref(sym, orphan)
                # 该 sym 所有开仓挂单 取消 (避免再开新仓造成重复仓位)
                self.broker.cancel_all(contract)
                for oid in list(self._pending_oids_per_sym.get(sym, [])):
                    self.pending_orders.pop(oid, None)
                self._pending_oids_per_sym[sym] = []
                diff_entry["action"] = "ADOPT_ORPHAN"
                self._audit("RECON_ORPHAN_RESCUED", sym=sym,
                            broker_qty=broker_side["qty"], broker_dir=dir_i,
                            entry=entry, sl=sl_p, tp=tp_p)
                try:
                    on_reconcile_event("RECON_ORPHAN_RESCUED", sym, diff_entry)
                except Exception:
                    pass
                any_serious = True
                diff[sym] = diff_entry
                continue

            # ---- Case D: 两边都有 ----
            # D1: 方向相反
            if local_side["direction"] != broker_side["direction"]:
                log(f"[对账 {sym}] ❌方向相反: 本地{local_side['direction']} vs Broker{broker_side['direction']} → 全局冷却30分钟")
                self._audit("RECON_OPPOSITE", sym=sym, local=local_side, broker=broker_side)
                try:
                    on_reconcile_event("RECON_OPPOSITE", sym, diff_entry)
                except Exception:
                    pass
                self.dd_cb_cooldown_until = max(self.dd_cb_cooldown_until, now_ts + 30 * 60)
                any_serious = True
                diff_entry["action"] = "OPPOSITE → COOLDOWN"
                diff[sym] = diff_entry
                continue
            # D2: Qty 漂移
            lq = abs(local_side["qty"]); bq = abs(broker_side["qty"])
            delta = abs(lq - bq) / max(lq, 1e-9)
            if delta > 0.05:
                log(f"[对账 {sym}] ⚠️ Qty偏差>{delta*100:.1f}% (本地{lq:.2f} vs Broker{bq:.2f}) → 按 Broker 校正")
                # 按 Broker qty 覆盖 (真实世界里 qty=交易所的张数，才是清算的真源)
                local_pos.qty = bq
                diff_entry["action"] = f"ALIGN_QTY x{delta*100:.1f}%"
                self._audit("RECON_QTY_DRIFT", sym=sym,
                            local_qty=lq, broker_qty=bq, delta_pct=round(delta*100, 2))
                try:
                    on_reconcile_event("RECON_QTY_DRIFT", sym, diff_entry)
                except Exception:
                    pass
                diff[sym] = diff_entry
                continue
            # D3: OK 无差异 (允许 entry_price 误差 ≤0.5%)
        # 有严重差异 → 刷新状态 + GUI 报警行
        if any_serious:
            try:
                self._notify_state_change()
            except Exception:
                pass
        return diff

    def register_ui_callback(self, event: str, cb):
        """GUI 注册实时回调: event='on_trade' | 'on_state_change'"""
        self._ui_callbacks.setdefault(event, []).append(cb)

    def _notify_state_change(self):
        for cb in list(self._ui_callbacks.get("on_state_change", [])):
            try:
                cb()
            except Exception:
                pass

    def stop(self):
        self._stop.set()
        for p in self.pipes.values():
            p.stop()
        log("[停止] 系统已停止")
        try:
            on_engine_stop(self.broker.MODE_LABEL, self.current_equity())
        except Exception:
            pass

# ========== 启动入口 ==========
if __name__ == "__main__":
    try:
        p = LivePortfolio()
        p.run_forever(interval_sec=TRADING.get("order_check_interval_seconds", 2))
    except KeyboardInterrupt:
        log("[收到Ctrl+C] 退出")
    except Exception as e:
        log(f"[FATAL] {e}")
        traceback.print_exc()

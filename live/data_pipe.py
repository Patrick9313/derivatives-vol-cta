# -*- coding: utf-8 -*-
"""
实盘数据管道 — 负责 1m K线 + 资金费率 的实时获取与多周期聚合
完全复刻回测 DataRepository 的 bins{1,5,15,60,240,1440} 结构
保证信号在实盘与回测中的输入数据完全一致
"""
import time, threading, os, sys
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from config import BJ_TZ, GATE_IO, PATHS
# K线补库 & 实时回写
from kline_db_sync import DBBackfillWriter, sync_db_from_gate as _sync_db_from_gate
sync_db_from_gate = _sync_db_from_gate

try:
    from gate_api import ApiClient, Configuration, FuturesApi
    _GATE_READY = True
except ImportError:
    print("[WARN] gate_api 未安装。请 pip install gate-api。Dry-run 模式下可以先用 mock 源。")
    _GATE_READY = False

@dataclass
class Bin:
    timestamp: int
    open: float
    high: float
    low: float
    close: float
    volume: float

# 回测使用的周期 (分钟)
_AGG_PERIODS = [1, 5, 15, 60, 240, 1440]
_MIN_PERIOD_MAXLEN = {
    1:    60 * 24 * 7,         # 1m: 7天滚动缓存
    5:    60 * 24 * 7 * 3,     # 5m: 3周
    15:   60 * 24 * 15,        # 15m: 15天
    60:   24 * 60,             # 60m: 2月
    240:  6 * 120,             # 4h: 120天
    1440: 400,                 # 1d: 400天 (MA200+ADX 约需 250, 多留 150 缓冲)
}

def _floor_ts(ts: int, minutes: int) -> int:
    return ts - (ts % (minutes * 60))

class LiveDataPipe:
    """
    实时K线管线:
      1. 从 Gate.io 合约 REST / WS 拉 1m K线 (每整分钟+2s 更新)
      2. 实时聚合 5m/15m/1h/4h/1d bars
      3. 拉取最新资金费率 (FR 过滤用)
      4. 提供只读 bins 字典接口 (和回测 DataRepository 完全相同)
    """

    def __init__(self, symbol: str, contract: str, preload_bins: Optional[Dict[int, List[Bin]]] = None,
                 db_path: Optional[str] = None):
        self.symbol = symbol
        self.contract = contract
        self.bins: Dict[int, List[Bin]] = {p: [] for p in _AGG_PERIODS}
        self._partial_bins: Dict[int, Bin] = {}          # 每周期"进行中"的那根bar
        self._funding_rates: List[Tuple[int, float]] = []  # [(ts, rate)]
        self._lsr_data: List[Tuple[int, str, float, float, float]] = []  # [(timestamp, datetime, lsr_ratio, long_size, short_size)]
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_fr_ts = 0
        # ====== K 线回写 DB ======
        data_dir = PATHS.get("data_dir") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
        self.db_path = db_path or os.path.join(data_dir, f"{symbol.lower()}_usdt", "klines.db")
        self._db_writer: Optional[DBBackfillWriter] = None   # 第一次真正落库时初始化, 避免不写DB也创建新SQLite文件

        # ====== LSR 大户多空比预加载 (从 klines.db, 最近 200 天) ======
        self._load_lsr_from_db()

        if preload_bins:
            with self._lock:
                for p, bs in preload_bins.items():
                    self.bins[p] = list(bs[-_MIN_PERIOD_MAXLEN.get(p, len(bs)):])
            print(f"[{symbol}] preloaded: " + ", ".join([f"{p}m={len(self.bins.get(p, []))}" for p in _AGG_PERIODS]))
            # ── 关键修复: preload进来的日线可能停在几个月前(SQLite数据没更新),
            #    需要从 Gate REST 拉最近 N 天日线补齐 bins[1440] 尾部 + 重置 _partial_bins
            self._align_partial_and_backfill_daily()

    def _align_partial_and_backfill_daily(self):
        """对齐所有周期 _partial_bins 到当前时间起点 + 用 Gate REST 补齐日线尾部缺口"""
        now_ts = int(time.time())
        # ── Step 1: 用 Gate REST (public, 不需要鉴权) 拉最近 20 天日线补齐 bins[1440] ──
        # 关键: SQLite 日线可能停在几个月前, 必须从 Gate 拉最新日线进来,
        #       否则信号引擎 compute_R_48h 里 t0/t1 是老数据, 而 bin_1m 是新数据 → R 爆大
        try:
            if _GATE_READY and self.bins.get(1440):
                from gate_api import ApiClient, Configuration, FuturesApi
                cfg = Configuration(host=(GATE_IO.get("real") or {}).get("base_url", ""))
                api = FuturesApi(ApiClient(cfg))
                try:
                    dlist = api.list_futures_candlesticks(
                        settle=GATE_IO.get("settle", "usdt"),
                        contract=self.contract, interval="1d", limit=20,
                    )
                    if dlist:
                        new_daily = []
                        for k in dlist:
                            try:
                                t = int(k.t)
                                if t <= 0:
                                    continue
                                new_daily.append(Bin(t, float(k.o), float(k.h),
                                                     float(k.l), float(k.c), float(k.v)))
                            except Exception:
                                continue
                        if new_daily:
                            with self._lock:
                                existing = self.bins.get(1440) or []
                                merged = {b.timestamp: b for b in existing}
                                for b in new_daily:
                                    merged[b.timestamp] = b
                                self.bins[1440] = sorted(merged.values(), key=lambda b: b.timestamp)
                            print(f"[{self.symbol}] REST 补齐日线: +{len(new_daily)} bars → total {len(self.bins[1440])}")
                except Exception as e:
                    print(f"[{self.symbol}] REST 拉日线失败(非致命): {e}")
        except Exception:
            pass

        # ── Step 2: 重置所有周期 _partial_bins 的 timestamp 为"当前时间起点" ──
        # 避免 preload 进来的 _partial_bins[p].timestamp 停在几个月前,
        # 导致后续实时 1m bar 的 floored != partial.timestamp, 聚合完全失效
        # (注意: 不把 partial append 进 bins, 否则 OHLCV 全 0 会污染 MA/ADX/RSI 计算)
        with self._lock:
            for p in _AGG_PERIODS:
                floored_now = _floor_ts(now_ts, p)
                # 只有当 bins[p] 尾部的 timestamp 已经覆盖到当前 floored_now 附近时才需要重置
                last_ts = self.bins[p][-1].timestamp if self.bins[p] else 0
                # 如果当前 floored_now 比 bins[p][-1] 至少晚一个周期, 说明 _partial 是老的, 重置
                if floored_now > last_ts:
                    self._partial_bins[p] = Bin(floored_now, 0.0, 0.0, 0.0, 0.0, 0.0)
                elif p in self._partial_bins and self._partial_bins[p].timestamp != floored_now:
                    self._partial_bins[p] = Bin(floored_now, 0.0, 0.0, 0.0, 0.0, 0.0)

    # ========== 公共读接口 ==========
    def get_bins(self, period_min: int) -> List[Bin]:
        with self._lock:
            return list(self.bins.get(period_min, []))

    def get_funding_rate(self, ts: int) -> float:
        """返回 ts 之前最近的一次资金费率"""
        with self._lock:
            if not self._funding_rates:
                return 0.0
            # 用最近一条（FR每8小时更新一次，滞后几乎不影响）
            return self._funding_rates[-1][1]

    # ========== 大户持仓多空比 ==========
    def _load_lsr_from_db(self):
        """启动时把 klines.db 里最近 200 天的 LSR 数据加载到内存
        表结构: timestamp, datetime, top_lsr_size, top_long_size, top_short_size
        表名规则: ETH=lsr_data, BTC=BTCUSDT_lsr_data, SOL=SOLUSDT_lsr_data (Gate 存大写)
        修复: SQLite 表名大小写敏感 → 用模糊匹配找 LSR 表"""
        import sqlite3
        if not os.path.exists(self.db_path):
            return
        try:
            conn = sqlite3.connect(self.db_path)
            # 先查所有表名, 大小写不敏感匹配含 lsr 的表
            all_tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            target_lower = self.symbol.lower().replace("_", "") + "_lsr_data"
            lsr_table = None
            for t in all_tables:
                tl = t.lower()
                # 精确匹配小写版本 或 包含 lsr_data
                if tl == target_lower or (tl == "lsr_data" and self.symbol.lower() == "eth_usdt"):
                    lsr_table = t
                    break
            if lsr_table is None:
                # 最后兜底: 任何含 lsr 的表
                for t in all_tables:
                    if "lsr" in t.lower():
                        lsr_table = t
                        break
            if lsr_table is None:
                conn.close()
                return
            start_ts = int(time.time()) - 200 * 86400
            rows = conn.execute(
                f"SELECT timestamp, datetime, top_lsr_size, top_long_size, top_short_size "
                f"FROM [{lsr_table}] WHERE timestamp >= ? ORDER BY timestamp",
                (start_ts,)).fetchall()
            conn.close()
            with self._lock:
                self._lsr_data = list(rows)
            print(f"[{self.symbol}] LSR 预加载: {len(self._lsr_data)} 条 (表={lsr_table}, 最近 200 天)")
        except Exception as e:
            print(f"[{self.symbol}] LSR 加载警告(非致命): {e}")

    def refresh_lsr_from_db(self):
        """供外部调度 (比如每小时 fetch_lsr_gateio_v2 跑完 incremental 后) 调用一次,
        把最新 LSR 刷新到内存。等价于重新 _load_lsr_from_db()"""
        self._load_lsr_from_db()

    def get_lsr(self, ts: int) -> float:
        """和回测 DataRepository.get_lsr(ts) 完全一致:
        返回 <= ts 的最新 top_lsr_size (= top_long_size / top_short_size)。
        无数据时返回 1.0 (中性值, 不触发禁多/禁空)"""
        with self._lock:
            data = self._lsr_data
        if not data:
            return 1.0
        # 回测代码: 顺序遍历, lt <= ts 持续更新 latest, 一旦 > ts 就 break (lsr_data 按 timestamp 升序已保证)
        latest = 1.0
        for row in data:
            lt = row[0]
            top_lsr = row[2]
            if lt <= ts:
                latest = top_lsr
            else:
                break
        return latest

    def last_close(self) -> float:
        with self._lock:
            bs = self.bins.get(1)
            if not bs:
                return 0.0
            # 优先用partial bar的最新价格
            pb = self._partial_bins.get(1)
            if pb is not None:
                return pb.close
            return bs[-1].close

    def last_ohlc(self) -> tuple:
        """返回 (close, high, low, open) 最新 1m 的完整 OHLC.
        若 partial bar 进行中: high=max(closed_last.high, partial.high); low=min(closed_last.low, partial.low).
        用于 PAPER_LOCAL 撮合传 wick 范围, 修正"影线穿 STOP 却不触发不成交"的 mock bug.
        """
        with self._lock:
            bs = self.bins.get(1)
            if not bs:
                return (0.0, 0.0, 0.0, 0.0)
            last = bs[-1]
            pb = self._partial_bins.get(1)
            if pb is not None and pb.close > 0:
                # 进行中 bar 的 high/low 也并入进来, 覆盖本分钟走到过的极值
                c = float(pb.close)
                h = max(last.high, pb.high)
                l = min(last.low, pb.low)
                o = float(last.open)
                return (c, h, l, o)
            return (float(last.close), float(last.high), float(last.low), float(last.open))

    # ========== 逐bar更新 (来自 Gate API 或测试 mock) ==========
    def ingest_1m_bar(self, b: Bin, is_closed: bool = True):
        """
        注入一根1m bar。is_closed=False 表示"当前未完成bar"

        Experience 542825 语义:
          - 同一分钟多次推送 -> 更新 partial bar, 不落库
          - 收到分钟切换 (timestamp > last_flushed_ts) -> 把上一分钟最终 closed bar 写入 DB
        """
        with self._lock:
            if is_closed:
                if not self.bins[1] or b.timestamp > self.bins[1][-1].timestamp:
                    self.bins[1].append(b)
                    self._trim(1)
                    self._rollup_from_closed_1m(b)
                    # ====== K 线回写 DB ======
                    try:
                        if self._db_writer is None:
                            self._db_writer = DBBackfillWriter(self.symbol, db_path=self.db_path)
                        self._db_writer.on_closed_1m(b.timestamp, b.open, b.high, b.low, b.close, b.volume)
                    except Exception as e:
                        print(f"[{self.symbol}] 回写 DB 警告: {e}")
                # 初始化下一根 partial
                next_t = b.timestamp + 60
                self._partial_bins[1] = Bin(next_t, b.close, b.close, b.close, b.close, 0.0)
            else:
                # 更新未完成 bar
                self._partial_bins[1] = Bin(b.timestamp, b.open, b.high, b.low, b.close, b.volume)
                self._rollup_partial_1m(b)

    # ========== 多周期聚合 ==========
    def _rollup_from_closed_1m(self, b: Bin):
        """当1m bar收盘，对所有父周期决定推进/更新/新建"""
        for p in [5, 15, 60, 240, 1440]:
            floored = _floor_ts(b.timestamp, p)
            parent_closed_list = self.bins[p]
            # 已有 parent
            existing = self._partial_bins.get(p)
            if existing is None or floored != existing.timestamp:
                # 推进到新周期，旧的那个收盘入库
                if existing is not None and (not parent_closed_list or existing.timestamp > parent_closed_list[-1].timestamp):
                    parent_closed_list.append(existing)
                    self._trim(p)
                # 新开 partial
                self._partial_bins[p] = Bin(floored, b.open, b.high, b.low, b.close, b.volume)
            else:
                # 追加到当前 parent
                existing.high = max(existing.high, b.high)
                existing.low = min(existing.low, b.low)
                existing.close = b.close
                existing.volume += b.volume

    def _rollup_partial_1m(self, b: Bin):
        """未完成1m bar的tick级更新只更新父周期的OHLCV"""
        for p in [5, 15, 60, 240, 1440]:
            floored = _floor_ts(b.timestamp, p)
            pb = self._partial_bins.get(p)
            if pb is None:
                self._partial_bins[p] = Bin(floored, b.open, b.high, b.low, b.close, b.volume)
                continue
            if floored != pb.timestamp:
                continue  # 等_closed推进
            pb.high = max(pb.high, b.high)
            pb.low = min(pb.low, b.low)
            pb.close = b.close
            pb.volume += b.volume

    def _trim(self, p: int):
        mx = _MIN_PERIOD_MAXLEN.get(p, 10000)
        if len(self.bins[p]) > mx:
            del self.bins[p][:len(self.bins[p]) - mx]

    # ========== 主循环 (Gate.io REST 轮询，简单可靠) ==========
    def start_polling(self, interval_sec: float = 5.0, host_url: str = None):
        """每 interval_sec 秒拉一次 1m 最近2根 + 资金费率

        参数:
            host_url: 指定 Gate REST base_url (PAPER_LOCAL / REAL / TESTNET 宿主不同时传)
                      如果不传, 默认用 GATE_IO["real"]["base_url"] (public 接口不需要 Key)

        注意: list_futures_candlesticks 是公开接口，不需要签名，所以 PAPER_LOCAL 也能拉。
              传空的 key/secret 给 Configuration() 也是 OK 的；不要读不存在的 GATE_IO["api_key"]。
        """
        if not _GATE_READY:
            print(f"[{self.symbol}] gate_api 未安装，已跳过实时拉取 (mock-only 模式)")
            return None
        # 优先用调用方显式传的 host；否则回退到 real 的公共 base_url
        if not host_url:
            # GATE_IO 分层字典: real/testnet/paper_local, 不再是顶层"api_key"
            host_url = (GATE_IO.get("real") or {}).get("base_url")
            if not host_url:
                # 老兼容 (用户自定义配置时可能只放了 base_url)
                host_url = GATE_IO.get("base_url")
        # PAPER_LOCAL / 没有 testnet key 的场景: 空 key/secret 也 OK (public 接口)
        cfg_obj = Configuration(host=host_url)
        # 如果调用方能拿到 real key, 也可以填 (资金费率历史是 public, 其实也不需要)
        real_sec = GATE_IO.get("real") or {}
        if real_sec.get("api_key") and real_sec.get("api_secret"):
            cfg_obj.key = real_sec["api_key"]
            cfg_obj.secret = real_sec["api_secret"]
        self._futures_api = FuturesApi(ApiClient(cfg_obj))
        self._host_url = host_url
        self._interval_sec = interval_sec

        def _loop():
            settle = GATE_IO["settle"]
            last_ts = self.bins[1][-1].timestamp if self.bins[1] else 0
            while not self._stop.is_set():
                try:
                    klines = self._futures_api.list_futures_candlesticks(
                        settle=settle, contract=self.contract, interval="1m", limit=3
                    )
                    for k in klines[:-1]:  # 除最后一根都视为已收盘
                        ts_k = int(k.t)
                        if ts_k > last_ts:
                            self.ingest_1m_bar(Bin(ts_k, float(k.o), float(k.h), float(k.l), float(k.c), float(k.v)), True)
                            last_ts = ts_k
                    # 最后一根=未完成bar，用来刷新last_close
                    last_k = klines[-1]
                    self.ingest_1m_bar(Bin(int(last_k.t), float(last_k.o), float(last_k.h), float(last_k.l), float(last_k.c), float(last_k.v)), False)
                    # 资金费率
                    frs = self._futures_api.list_futures_funding_rate_history(
                        settle=settle, contract=self.contract, limit=1
                    )
                    if frs:
                        fr_t = int(frs[0].t)
                        if fr_t > self._last_fr_ts:
                            self._last_fr_ts = fr_t
                            with self._lock:
                                self._funding_rates.append((fr_t, float(frs[0].r)))
                                if len(self._funding_rates) > 1000:
                                    del self._funding_rates[:-1000]
                except Exception as e:
                    print(f"[{self.symbol}] 拉取异常: {e}")
                for _ in range(int(interval_sec * 10)):
                    if self._stop.is_set():
                        return
                    time.sleep(0.1)

        self._thread = threading.Thread(target=_loop, daemon=True, name=f"pipe-{self.symbol}")
        self._thread.start()
        return self._thread

    def stop(self):
        self._stop.set()

# ========== 历史数据预加载 (首次启动时从DB补齐bins) ==========
def _table_name(symbol: str) -> str:
    safe = symbol.lower().replace("_", "")
    if symbol.lower() == "eth_usdt":
        return "eth_usdt_1m"
    return f"{safe}_1m"

def preload_from_db(symbol: str, db_path: str, days: int = 300) -> Dict[int, List[Bin]]:
    """
    从 SQLite K线库加载最近N天历史，按周期聚合后返回 bins 字典。

    默认 days=300 已足够:
      - MA200 (日线) 需 200 根 → 300 天留 100 缓冲
      - ADX(14)+预热 ≈ 64 天
      - R(48h) = 2880 根 1m
      - 4h RSI ≈ 60 根 (10 天)

    实测 days=300 比 days=3000 快 9x (34s → 3.8s), 内存省 ~85%.
    """
    import sqlite3
    out = {p: [] for p in _AGG_PERIODS}
    if not os.path.exists(db_path):
        return out
    tbl = _table_name(symbol.lower() if "_" not in symbol else symbol)
    # 同时尝试 lower("xxxUSDT") + 带下划线格式
    tbl_alt = _table_name(symbol.lower() if "_" in symbol else f"{symbol.lower()}_usdt")
    cand_tables = [tbl, tbl_alt, "klines_1m"]
    real_tbl = None
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%_1m' LIMIT 10"
        )
        have = {r[0] for r in cur.fetchall()}
        for t in cand_tables:
            if t in have:
                real_tbl = t
                break
        if not real_tbl and have:
            real_tbl = next(iter(have))
        if not real_tbl:
            conn.close()
            print(f"[preload {symbol}] 警告：DB中没有找到 *_1m 表")
            return out
        rows = conn.execute(
            f"SELECT timestamp, open, high, low, close, volume FROM {real_tbl} ORDER BY timestamp DESC LIMIT ?",
            (days * 1440,)
        ).fetchall()
        conn.close()
        rows.reverse()
        out[1] = [Bin(r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])) for r in rows]
        # 聚合其他周期
        for p in [5, 15, 60, 240, 1440]:
            bucket = {}
            order = []
            for b in out[1]:
                ts = _floor_ts(b.timestamp, p)
                if ts not in bucket:
                    bucket[ts] = [b.open, b.high, b.low, b.close, b.volume]
                    order.append(ts)
                else:
                    x = bucket[ts]
                    x[1] = max(x[1], b.high)
                    x[2] = min(x[2], b.low)
                    x[3] = b.close
                    x[4] += b.volume
            out[p] = [Bin(ts, *bucket[ts]) for ts in order]
        print(f"[preload {symbol}] 1m={len(out[1])}, 1440m={len(out[1440])}")
    except Exception as e:
        print(f"[preload {symbol}] 加载失败: {e}")
    return out

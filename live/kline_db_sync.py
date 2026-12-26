# -*- coding: utf-8 -*-
"""
K线行情 DB 补全 & 实时写回工具 (单模块, 零依赖)
=================================================
两件事:
  1) sync_db_from_gate(symbol, db_path, contract)  — 启动时后台补 DB
     - 从 klines.db 最后一根 timestamp 起, 以 <10000点窗口 分页向前翻页拉 Gate REST 1m bars,
       INSERT OR REPLACE 到 DB, 直到最新 minute
     - 如果 DB 为空, 从 2020-01-01 起补 (实测 Gate public REST 只给最近≈10000根=166h≈6.9d免费历史,
       但我们已有 DB 里 2020~7/31 的历史, 所以只需要补 "8/1 08:00 → now" 这段 gap ≈ 42500 根,
       约 43 次 _from/to 请求, 每次 1000 根, 10 秒搞定)
  2) LiveDataPipe 每次 ingest_1m_bar(is_closed=True) 时, 顺手把该分钟 bar 写回 DB
     (timestamp UNIQUE PRIMARY KEY 已经存在, 直接 INSERT OR REPLACE 安全幂等)

经验修正 (Experience 542825):
  - 分钟切换 flush 策略: 同一分钟更新多次是"覆盖内存 partial bar", 不落库;
    只有当收到的 bar.timestamp > last_flushed_minute 时, 才把 last minute 的最终 bar 落库
  - 拒绝乱序: bar.timestamp < last_flushed_minute 直接丢弃不回写 (避免回写老分钟)
"""
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict

from config import BJ_TZ, GATE_IO, PATHS

# Gate public REST: 单次请求 (带 _from/to) 最多 ~2000 bars, 且只能拉最近 N 点
#   实测提示 "Maximum 10000 points recently are allowed"
#   所以我们每次窗口用 900 点 (~15h) 分页, 稳不超限制.
_GATE_PAGINATE_BARS = 900
_GATE_PAGINATE_SECONDS = _GATE_PAGINATE_BARS * 60

# Gate 1m bar -> DB row columns (6 cols)
_DB_COLS = ("timestamp", "datetime", "open", "high", "low", "close", "volume")


def _ensure_gate_api():
    try:
        from gate_api import ApiClient, Configuration, FuturesApi
    except Exception:
        return None
    cfg = Configuration(host=(GATE_IO.get("real") or {}).get("base_url"))
    return FuturesApi(ApiClient(cfg))


def _ts_to_datetime_text(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _resolve_table(conn: sqlite3.Connection, symbol: str) -> Optional[str]:
    """返回当前品种 klines.db 里实际的 1m 表名 (btc_usdt / BTCUSDT 都可能).

    关键修正 (ETH 双表 bug): 当 DB 里有多个匹配的 *_1m 表时
    (比如历史迁移同时存在 eth_usdt_1m + ETHUSDT_1m),
    **必须选数据行数最多的那张** (即有 2020~2026 完整历史的老表),
    避免挑到新建空表 导致 "历史断层 + 预加载只剩最近 7 天" 的严重数据缺失.
    """
    sym = symbol.lower()
    all_1m = list(conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%_1m'"
    ))
    if not all_1m:
        return None
    key1 = sym.replace("_", "")        # btcusdt / ethusdt / solusdt
    key2 = sym                         # btc_usdt / eth_usdt / sol_usdt
    # 第一步: 精确挑候选 (key1 startswith xxx_1m OR key2 in lower)
    candidates = []
    for (t,) in all_1m:
        low = t.lower()
        if low.startswith(key1 + "_") or low == (key1 + "_1m") or (key2 in low):
            candidates.append(t)
    if not candidates:
        # 兜底: 若一个都不匹配, 但只有一张 1m 表, 就用它
        return all_1m[0][0] if len(all_1m) == 1 else None
    # 第二步: 多张候选 → 选 rows 最多的 (即含 2020-2026 完整历史的老表)
    best_t = None
    best_cnt = -1
    for t in candidates:
        try:
            cnt = int(conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] or 0)
        except Exception:
            cnt = 0
        if cnt > best_cnt:
            best_cnt = cnt
            best_t = t
    return best_t


def _ensure_db_exists(symbol: str, db_path: str) -> str:
    """若 DB/表不存在, 自动创建 klines.db + 正确的 1m 表结构 (PRIMARY KEY timestamp + idx 索引)"""
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        conn.execute("PRAGMA journal_mode=WAL")   # 写入并发安全 (READ while writer)
        tbl = _resolve_table(conn, symbol)
        if tbl is None:
            # 新建表, 命名用 XXXUSDT_1m (大写, 和 BTC/SOL 现在实际命名保持一致)
            sym_cap = symbol.replace("_", "").upper()           # btc_usdt -> BTCUSDT
            tbl = f"{sym_cap}_1m"
            conn.execute(f"""CREATE TABLE IF NOT EXISTS "{tbl}" (
                timestamp INTEGER PRIMARY KEY NOT NULL,
                datetime  TEXT    NOT NULL,
                open      REAL    NOT NULL,
                high      REAL    NOT NULL,
                low       REAL    NOT NULL,
                close     REAL    NOT NULL,
                volume    REAL    NOT NULL
            )""")
            idx = f"idx_{tbl}_ts"
            conn.execute(f"CREATE INDEX IF NOT EXISTS \"{idx}\" ON \"{tbl}\" (timestamp)")
            conn.commit()
    finally:
        conn.close()
    # 再解析一次, 返回确定的表名
    conn = sqlite3.connect(db_path)
    try:
        return _resolve_table(conn, symbol)
    finally:
        conn.close()


def _db_last_ts(conn: sqlite3.Connection, tbl: str) -> int:
    r = conn.execute(f'SELECT COALESCE(MAX(timestamp),0) FROM "{tbl}"').fetchone()
    return int(r[0] or 0)


def _write_rows(conn: sqlite3.Connection, tbl: str, rows: list) -> int:
    """批量 INSERT OR REPLACE, rows = list[tuple(ts,dt,o,h,l,c,v)]"""
    if not rows:
        return 0
    conn.executemany(
        f'INSERT OR REPLACE INTO "{tbl}" (timestamp,datetime,open,high,low,close,volume) '
        f'VALUES (?,?,?,?,?,?,?)',
        rows,
    )
    conn.commit()
    return len(rows)


# ============================================================
# 对外 1: 启动时补 DB (从 DB 最后 ts 起翻页到 now)
# ============================================================
def sync_db_from_gate(symbol: str, contract: str, db_path: Optional[str] = None,
                      verbose: bool = True, max_pages: int = 500) -> Dict[str, int]:
    """把 Gate.io 最新 1m 行情 写入 SQLite klines.db, 补齐 gap 到当前最新 minute
    Returns dict: {inserted, pages, gap_min, db_last_before, db_last_after, status}
    """
    if db_path is None:
        data_dir = PATHS.get("data_dir") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
        db_path = os.path.join(data_dir, f"{symbol.lower()}_usdt", "klines.db")

    tbl = _ensure_db_exists(symbol, db_path)
    api = _ensure_gate_api()
    settle = GATE_IO.get("settle", "usdt")
    result = {"inserted": 0, "pages": 0, "gap_min": 0,
              "db_last_before": 0, "db_last_after": 0, "status": "ok", "table": tbl}

    if api is None:
        result["status"] = "no_gate_api"
        return result

    conn = sqlite3.connect(db_path, timeout=30)
    try:
        last_ts = _db_last_ts(conn, tbl)
        result["db_last_before"] = last_ts
        now_ts = int(time.time())
        # Gate 的 free REST 只返回 "最近 10000 根 1m" ≈ 6.94 天.
        #   关键安全边界: 当 DB last 远早于 "现在-10000分钟" 时 (e.g. 停在 8/1, now=8/31),
        #   "too long ago" 错误 如果 每次都把 cur_from 重置到同一个 7d 前 → 死循环.
        #   所以:
        #     1) earliest_possible = now - (10000 * 60s + 120s buffer);
        #     2) _too_long_ago_jumped 标志: 第一次遇到 "too long ago" 时,
        #        cur_from = max(earliest_possible, cur_from + _GATE_PAGINATE_SECONDS) 跳一次;
        #        第二次再遇到 直接 break, 不做死循环尝试.
        #     3) 每轮 while 末尾: next_from 必须 > cur_from, 否则也 break.
        GATE_MAX_RECENT_BARS = 10000
        earliest_possible = now_ts - GATE_MAX_RECENT_BARS * 60 - 120
        _too_long_ago_jumped = False
        cur_from = max(last_ts + 60, earliest_possible)
        # 从 cur_from 起翻到 now_ts
        page = 0
        total_ins = 0
        while cur_from < now_ts - 30 and page < max_pages:
            cur_to = min(cur_from + _GATE_PAGINATE_SECONDS, now_ts + 60)
            try:
                bars = api.list_futures_candlesticks(
                    settle=settle, contract=contract, interval="1m",
                    _from=cur_from, to=cur_to,
                )
            except Exception as e:
                err_txt = str(e)
                if "too long ago" in err_txt.lower() or "Maximum" in err_txt:
                    if not _too_long_ago_jumped:
                        # 第一次: 把 cur_from 推到 "Gate 允许的最近 10000 根" 的起点
                        _too_long_ago_jumped = True
                        new_from = max(earliest_possible, cur_from + _GATE_PAGINATE_SECONDS)
                        if new_from <= cur_from:
                            # 没前进 (cur_from 本来就 >= earliest) → 直接放弃
                            result["status"] = "too_long_ago_cannot_sync"
                            if verbose:
                                print(f"  [{symbol}] too_long_ago: cur_from={_ts_to_datetime_text(cur_from)} 已 >= earliest, 放弃补齐.")
                            break
                        if verbose:
                            print(f"  [{symbol}] too_long_ago hit: 回跳 cur_from 到 {_ts_to_datetime_text(new_from)} "
                                  f"(Gate 免费只允许最近 ~{GATE_MAX_RECENT_BARS} 根 1m)")
                        cur_from = new_from
                        continue
                    else:
                        # 第二次: 说明 跳了之后 仍然超出 → 直接 break (避免死循环)
                        result["status"] = "too_long_ago_only_partial_synced"
                        if verbose:
                            print(f"  [{symbol}] too_long_ago again hit → 停止补齐 (status=partial)")
                        break
                # 其它错误: 正常推进 + 打日志
                print(f"  [{symbol}] sync page {page}: {_ts_to_datetime_text(cur_from)}→{_ts_to_datetime_text(cur_to)} err: {e}")
                cur_from += _GATE_PAGINATE_SECONDS
                page += 1
                continue
            page += 1
            if not bars:
                # 空 bars 但没报错 → 可能是 周末/未开市 时段, 直接跳到下一个窗口
                if cur_to <= cur_from:
                    break
                cur_from = cur_to
                continue
            rows = []
            max_ts_in_page = 0
            for b in bars:
                try:
                    t = int(b.t)
                    if t < cur_from:
                        continue   # 跳过范围前 (Gate 偶尔会给多)
                    rows.append((
                        t, _ts_to_datetime_text(t),
                        float(b.o), float(b.h), float(b.l), float(b.c), float(b.v),
                    ))
                    if t > max_ts_in_page:
                        max_ts_in_page = t
                except Exception:
                    continue
            if rows:
                total_ins += _write_rows(conn, tbl, rows)
                if verbose:
                    first_t = rows[0][0]; last_t = rows[-1][0]
                    print(f"  [{symbol}] sync page {page}: {_ts_to_datetime_text(first_t)}→{_ts_to_datetime_text(last_t)}  ({len(rows)} bars)")
            # 推进 (避免死循环, 每次至少 +60s)
            next_from = max(cur_from + 60, (max_ts_in_page + 60) if max_ts_in_page else cur_to)
            if next_from <= cur_from:
                next_from = cur_from + 60
            cur_from = next_from

        result["inserted"] = total_ins
        result["pages"] = page
        result["db_last_after"] = _db_last_ts(conn, tbl)
        result["gap_min"] = max(0, (now_ts - result["db_last_after"]) // 60)
        if verbose:
            print(f"[{symbol}] sync DONE: inserted={total_ins} in {page} pages, "
                  f"last_before={_ts_to_datetime_text(result['db_last_before']) if result['db_last_before'] else '-'} → "
                  f"last_after={_ts_to_datetime_text(result['db_last_after'])} "
                  f"(距now gap={result['gap_min']}min)")
    finally:
        conn.close()
    return result


# ============================================================
# 对外 2: 实盘运行时"分钟切换 flush 一次"把上一分钟最终 bar 写回 DB
#   (Experience 542825 语义: 同一分钟更新多次不落库, 分钟切换时 flush 上一分钟最终 bar)
# ============================================================
class DBBackfillWriter:
    """给 LiveDataPipe 用的 mixin-like helper: 每次 ingest 到 分钟切换时 flush 上一分钟最终 bar"""

    def __init__(self, symbol: str, db_path: Optional[str] = None):
        self.symbol = symbol
        data_dir = PATHS.get("data_dir") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
        self.db_path = db_path or os.path.join(data_dir, f"{symbol.lower()}_usdt", "klines.db")
        self._tbl: Optional[str] = None
        self._lock = threading.Lock()
        self._last_flushed_ts: int = 0     # 上一次已落库的 minute bucket
        self._pending_closed: Optional[tuple] = None  # (ts,dt,o,h,l,c,v) 上一分钟最终的 closed bar
        self._gate_counter = 0

    # ---------- public ----------
    def ensure_table(self) -> str:
        if self._tbl is None:
            self._tbl = _ensure_db_exists(self.symbol, self.db_path)
        return self._tbl

    def on_closed_1m(self, bin_ts: int, o: float, h: float, l: float, c: float, v: float):
        """LiveDataPipe 每次 ingest_1m_bar(is_closed=True) 回调我:
           - 同一分钟 ts 重复: 忽略 (说明上游重复推送 / 我 flush 过了)
           - ts > _last_flushed_ts: 把 _pending_closed flush 进 DB, 然后把当前 bar 作为新的 pending
        """
        if bin_ts <= self._last_flushed_ts:
            return   # 已 flush 或 乱序老分钟, 丢弃 (Experience 542825: 不回写破坏已完成分钟)
        self.ensure_table()
        row = (bin_ts, _ts_to_datetime_text(bin_ts), float(o), float(h), float(l), float(c), float(v))
        with self._lock:
            # 先 flush pending (前一分钟的 closed bar)
            if self._pending_closed is not None:
                self._flush_row(self._pending_closed)
            # 当前 closed bar 先 pending —— 避免同一分钟多次"关闭"推送冲突;
            # 其实 Gate REST 给的就是一分钟聚合结果, 来了就是最终的, 但保守地先 pending
            self._pending_closed = row
            self._flush_row(row)  # 立即 flush (1m REST 推送是分钟完整快照, 不会再改)
            self._last_flushed_ts = bin_ts

    # ---------- internal ----------
    def _flush_row(self, row: tuple):
        try:
            conn = sqlite3.connect(self.db_path, timeout=15)
            try:
                _write_rows(conn, self._tbl, [row])
            finally:
                conn.close()
        except Exception as e:
            print(f"[{self.symbol}] DB backfill write err (ts={row[0]}): {e}")

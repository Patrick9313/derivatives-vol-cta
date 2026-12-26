"""
多品种 K线 SQLite 数据库模块
- 支持 ETH/USDT、BTC/USDT、SOL/USDT 等多种合约
- 建表 / 增删查改
- 从 Gate.io 公开数据源下载历史K线 / 资金费率并批量入库
"""

import os
import sqlite3
import gzip
import shutil
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Optional

BASE_URL = "https://download.gatedata.org"
COLUMNS = ["timestamp", "datetime", "open", "high", "low", "close", "volume"]
BJ_TZ = timezone(timedelta(hours=8))  # 北京时间 UTC+8

SUPPORTED_SYMBOLS = ["ETH_USDT", "BTC_USDT", "SOL_USDT", "XAU_USD"]

def get_db_path(symbol: str = "ETH_USDT") -> str:
    """获取指定品种的数据库路径"""
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    data_dir = os.path.join(project_root, "data", symbol.lower())
    os.makedirs(data_dir, exist_ok=True)
    return os.path.join(data_dir, "klines.db")

def get_table_names(symbol: str) -> dict:
    """获取指定品种的表名"""
    safe_symbol = symbol.lower().replace("_", "")
    return {
        "kline": f"eth_usdt_1m" if symbol.lower() == "eth_usdt" else f"{safe_symbol}_1m",
        "funding": "funding_rates" if symbol.lower() == "eth_usdt" else f"{safe_symbol}_funding_rates",
        "lsr": "lsr_data" if symbol.lower() == "eth_usdt" else f"{safe_symbol}_lsr_data",
    }


def _ts_to_str(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")


class KlineDB:
    def __init__(self, symbol: str = "ETH_USDT", db_path: str = None):
        self.symbol = symbol.upper()
        if db_path is None:
            db_path = get_db_path(self.symbol)
        self.db_path = db_path
        self.tables = get_table_names(self.symbol)
        self._init_tables()

    # ------------------------------------------------------------------
    #  建表
    # ------------------------------------------------------------------
    def _init_tables(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {self.tables["kline"]} (
                    timestamp  INTEGER PRIMARY KEY,
                    datetime   TEXT    NOT NULL,
                    open       REAL,
                    high       REAL,
                    low        REAL,
                    close      REAL,
                    volume     REAL
                )
            """)
            conn.execute(f"""
                CREATE INDEX IF NOT EXISTS idx_{self.tables["kline"]}_ts
                ON {self.tables["kline"]}(timestamp)
            """)
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {self.tables["funding"]} (
                    timestamp  INTEGER PRIMARY KEY,
                    datetime   TEXT    NOT NULL,
                    rate       REAL
                )
            """)
            conn.execute(f"""
                CREATE INDEX IF NOT EXISTS idx_{self.tables["funding"]}_ts
                ON {self.tables["funding"]}(timestamp)
            """)
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {self.tables["lsr"]} (
                    timestamp        INTEGER PRIMARY KEY,
                    datetime         TEXT    NOT NULL,
                    top_lsr_size     REAL,
                    top_long_size    REAL,
                    top_short_size   REAL
                )
            """)
            conn.execute(f"""
                CREATE INDEX IF NOT EXISTS idx_{self.tables["lsr"]}_ts
                ON {self.tables["lsr"]}(timestamp)
            """)
        self._migrate_add_datetime()
        self._migrate_lsr_table()

    def _migrate_lsr_table(self):
        """如果 lsr_data 表是旧结构（top_lsr_account），删除重建"""
        with sqlite3.connect(self.db_path) as conn:
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({self.tables['lsr']})").fetchall()]
            if "top_lsr_account" in cols:
                print("检测到旧版 lsr_data 表，删除重建...", flush=True)
                conn.execute(f"DROP TABLE IF EXISTS {self.tables['lsr']}")
                conn.execute(f"""
                    CREATE TABLE IF NOT EXISTS {self.tables['lsr']} (
                        timestamp        INTEGER PRIMARY KEY,
                        datetime         TEXT    NOT NULL,
                        top_lsr_size     REAL,
                        top_long_size    REAL,
                        top_short_size   REAL
                    )
                """)
                conn.execute(f"""
                    CREATE INDEX IF NOT EXISTS idx_{self.tables['lsr']}_ts
                    ON {self.tables['lsr']}(timestamp)
                """)

    def _migrate_add_datetime(self):
        with sqlite3.connect(self.db_path) as conn:
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({self.tables['kline']})")]
            if "datetime" not in cols or cols[1] != "datetime":
                self._rebuild_table(conn)

    def _rebuild_table(self, conn):
        print("重建表结构，统一列顺序...")
        has_data = conn.execute(
            f"SELECT COUNT(*) FROM {self.tables['kline']}").fetchone()[0] > 0
        if has_data:
            conn.execute(f"ALTER TABLE {self.tables['kline']} RENAME TO {self.tables['kline']}_old")
            conn.execute(f"""
                CREATE TABLE {self.tables['kline']} (
                    timestamp  INTEGER PRIMARY KEY,
                    datetime   TEXT    NOT NULL,
                    open       REAL,
                    high       REAL,
                    low        REAL,
                    close      REAL,
                    volume     REAL
                )
            """)
            conn.execute(f"""
                INSERT INTO {self.tables['kline']}
                SELECT timestamp, datetime, open, high, low, close, volume
                FROM {self.tables['kline']}_old
            """)
            conn.execute(f"DROP TABLE {self.tables['kline']}_old")
        else:
            conn.execute(f"DROP TABLE {self.tables['kline']}")
            conn.execute(f"""
                CREATE TABLE {self.tables['kline']} (
                    timestamp  INTEGER PRIMARY KEY,
                    datetime   TEXT    NOT NULL,
                    open       REAL,
                    high       REAL,
                    low        REAL,
                    close      REAL,
                    volume     REAL
                )
            """)
        conn.execute(f"""
            CREATE INDEX IF NOT EXISTS idx_{self.tables['kline']}_ts
            ON {self.tables['kline']}(timestamp)
        """)
        conn.commit()
        print("重建完成。")

    # ------------------------------------------------------------------
    #  K线 写入
    # ------------------------------------------------------------------
    def insert_one(self, ts: int, o: float, h: float, l: float,
                   c: float, v: float) -> bool:
        """插入单条K线，主键冲突则忽略"""
        dt_str = _ts_to_str(ts)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                f"INSERT OR IGNORE INTO {self.tables['kline']} "
                f"(timestamp, datetime, open, high, low, close, volume) "
                f"VALUES (?,?,?,?,?,?,?)",
                (ts, dt_str, o, h, l, c, v))
            return conn.total_changes > 0

    def insert_batch(self, rows: list[tuple]) -> int:
        """批量插入 [(ts, datetime, open, high, low, close, volume), ...]"""
        with sqlite3.connect(self.db_path) as conn:
            conn.executemany(
                f"INSERT OR IGNORE INTO {self.tables['kline']} "
                f"(timestamp, datetime, open, high, low, close, volume) "
                f"VALUES (?,?,?,?,?,?,?)",
                rows)
            return conn.total_changes

    # ------------------------------------------------------------------
    #  K线 查询
    # ------------------------------------------------------------------
    def get_latest_ts(self) -> Optional[int]:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                f"SELECT MAX(timestamp) FROM {self.tables['kline']}").fetchone()
            return row[0] if row[0] else None

    def get_range(self, start_ts: int, end_ts: int) -> list[tuple]:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(
                f"SELECT * FROM {self.tables['kline']} WHERE timestamp BETWEEN ? AND ? ORDER BY timestamp",
                (start_ts, end_ts)).fetchall()

    def count(self) -> int:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(
                f"SELECT COUNT(*) FROM {self.tables['kline']}").fetchone()[0]

    def get_all(self) -> list[tuple]:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(
                f"SELECT * FROM {self.tables['kline']} ORDER BY timestamp").fetchall()

    # ------------------------------------------------------------------
    #  资金费率
    # ------------------------------------------------------------------
    def insert_funding_rate(self, ts: int, rate: float) -> bool:
        dt_str = _ts_to_str(ts)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                f"INSERT OR IGNORE INTO {self.tables['funding']} (timestamp, datetime, rate) "
                f"VALUES (?,?,?)",
                (ts, dt_str, rate))
            return conn.total_changes > 0

    def insert_funding_rates_batch(self, rows: list[tuple]) -> int:
        """批量插入 [(ts, datetime, rate), ...]"""
        with sqlite3.connect(self.db_path) as conn:
            conn.executemany(
                f"INSERT OR IGNORE INTO {self.tables['funding']} (timestamp, datetime, rate) "
                f"VALUES (?,?,?)",
                rows)
            return conn.total_changes

    def get_funding_rate(self, ts: int) -> Optional[float]:
        """获取 <= ts 的最新资金费率"""
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                f"SELECT rate FROM {self.tables['funding']} WHERE timestamp <= ? "
                f"ORDER BY timestamp DESC LIMIT 1",
                (ts,)).fetchone()
            return row[0] if row else None

    def get_funding_rates(self, start_ts: int, end_ts: int) -> list[tuple]:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(
                f"SELECT * FROM {self.tables['funding']} WHERE timestamp BETWEEN ? AND ? "
                f"ORDER BY timestamp",
                (start_ts, end_ts)).fetchall()

    def get_latest_funding_rate(self) -> Optional[tuple]:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(
                f"SELECT * FROM {self.tables['funding']} ORDER BY timestamp DESC LIMIT 1").fetchone()

    def count_funding_rates(self) -> int:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(
                f"SELECT COUNT(*) FROM {self.tables['funding']}").fetchone()[0]

    # ------------------------------------------------------------------
    #  大户多空比
    # ------------------------------------------------------------------
    def insert_lsr(self, ts: int, top_lsr: float, long_size: float, short_size: float) -> bool:
        dt_str = _ts_to_str(ts)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                f"INSERT OR IGNORE INTO {self.tables['lsr']} "
                f"(timestamp, datetime, top_lsr_size, top_long_size, top_short_size) "
                f"VALUES (?,?,?,?,?)",
                (ts, dt_str, top_lsr, long_size, short_size))
            return conn.total_changes > 0

    def insert_lsr_batch(self, rows: list[tuple]) -> int:
        """批量插入 [(ts, datetime, top_lsr_size, top_long_size, top_short_size), ...]"""
        with sqlite3.connect(self.db_path) as conn:
            conn.executemany(
                f"INSERT OR IGNORE INTO {self.tables['lsr']} "
                f"(timestamp, datetime, top_lsr_size, top_long_size, top_short_size) "
                f"VALUES (?,?,?,?,?)",
                rows)
            return conn.total_changes

    def get_lsr(self, ts: int) -> Optional[tuple]:
        """获取 <= ts 的最新大户持仓多空比, 返回 (top_lsr_size, long_size, short_size)"""
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                f"SELECT top_lsr_size, top_long_size, top_short_size FROM {self.tables['lsr']} "
                f"WHERE timestamp <= ? ORDER BY timestamp DESC LIMIT 1",
                (ts,)).fetchone()
            return row if row else None

    def get_lsr_range(self, start_ts: int, end_ts: int) -> list[tuple]:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(
                f"SELECT * FROM {self.tables['lsr']} WHERE timestamp BETWEEN ? AND ? "
                f"ORDER BY timestamp",
                (start_ts, end_ts)).fetchall()

    def count_lsr(self) -> int:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(
                f"SELECT COUNT(*) FROM {self.tables['lsr']}").fetchone()[0]


# ======================================================================
#  历史数据下载（从 Gate.io 公开数据源）
# ======================================================================
def _download_file(url: str, save_dir: str) -> str:
    """下载 .csv.gz 文件，解压为 .csv，返回 csv 路径"""
    # 按 URL 路径创建子目录，避免不同类型文件同名冲突
    parts = url.split("/")
    save_dir = os.path.join(save_dir, parts[3], parts[4])
    os.makedirs(save_dir, exist_ok=True)
    fname = parts[-1]
    gz_path = os.path.join(save_dir, fname)
    csv_path = gz_path[:-len(".csv.gz")] + ".csv" if fname.endswith(".csv.gz") \
        else gz_path[:-len(".gz")] + ".csv"

    if os.path.exists(csv_path):
        print(f"  [跳过] 已存在 {csv_path}")
        return csv_path

    print(f"  ↓ {url}")
    try:
        urllib.request.urlretrieve(url, gz_path)
    except Exception as e:
        print(f"  [失败] {e}")
        return ""

    with gzip.open(gz_path, "rb") as f_in, open(csv_path, "wb") as f_out:
        shutil.copyfileobj(f_in, f_out)
    os.remove(gz_path)
    print(f"  [完成] {csv_path}")
    return csv_path


def _parse_csv(filepath: str) -> list[tuple]:
    """
    解析 Gate.io 公开数据 K线 CSV
    格式: timestamp,volume,close,high,low,open
    返回: [(ts, datetime, open, high, low, close, volume), ...]
    """
    rows = []
    with open(filepath, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            parts = line.split(",")
            if len(parts) != 6:
                continue
            t, v, c, h, l, o = parts
            ts = int(t)
            rows.append((ts, _ts_to_str(ts), float(o), float(h), float(l), float(c), float(v)))
    return rows


def _parse_funding_csv(filepath: str) -> list[tuple]:
    """
    解析 Gate.io 公开数据 资金费率 CSV
    格式: timestamp,rate
    返回: [(ts, datetime, rate), ...]
    """
    rows = []
    with open(filepath, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            parts = line.split(",")
            if len(parts) != 2:
                continue
            ts = int(parts[0])
            rate = float(parts[1])
            rows.append((ts, _ts_to_str(ts), rate))
    return rows


def download_history(db: KlineDB,
                     start_month: str = "202301",
                     end_month: str = None,
                     temp_dir: str = "./temp_download"):
    """
    从 Gate.io 下载指定品种永续合约历史 1分钟K线并入库。
    start_month / end_month 格式: 'YYYYMM'，如 '202301'
    """
    if end_month is None:
        end_month = start_month

    start = datetime.strptime(start_month, "%Y%m")
    end = datetime.strptime(end_month, "%Y%m")
    symbol = db.symbol

    dt = start
    while dt <= end:
        ym = dt.strftime("%Y%m")
        url = f"{BASE_URL}/futures_usdt/candlesticks_1m/{ym}/{symbol}-{ym}.csv.gz"
        csv_path = _download_file(url, temp_dir)
        if csv_path:
            rows = _parse_csv(csv_path)
            n = db.insert_batch(rows)
            print(f"  → 入库 {n} 条 (共 {len(rows)} 行)")
        dt = (dt.replace(day=1) + timedelta(days=32)).replace(day=1)

    print(f"\n{symbol} K线总计: {db.count()} 条")


def download_funding_rates(db: KlineDB,
                           start_month: str = "202301",
                           end_month: str = None,
                           temp_dir: str = "./temp_download"):
    """
    从 Gate.io 下载指定品种永续合约历史资金费率并入库。
    资金费率每 8 小时结算一次。
    """
    if end_month is None:
        end_month = start_month

    start = datetime.strptime(start_month, "%Y%m")
    end = datetime.strptime(end_month, "%Y%m")
    symbol = db.symbol

    dt = start
    while dt <= end:
        ym = dt.strftime("%Y%m")
        url = f"{BASE_URL}/futures_usdt/funding_applies/{ym}/{symbol}-{ym}.csv.gz"
        csv_path = _download_file(url, temp_dir)
        if csv_path:
            rows = _parse_funding_csv(csv_path)
            n = db.insert_funding_rates_batch(rows)
            print(f"  → 入库 {n} 条 (共 {len(rows)} 行)")
        dt = (dt.replace(day=1) + timedelta(days=32)).replace(day=1)

    print(f"{symbol} 资金费率总计: {db.count_funding_rates()} 条")


def download_lsr_history(db: KlineDB,
                         start_month: str = "202601",
                         end_month: str = None):
    """
    通过 gate_api 下载指定品种历史大户持仓多空比数据并入库（1小时间隔）。
    API限制: 最多回溯180天, 每次最多返回约100条。
    """
    from gate_api import FuturesApi, Configuration, ApiClient
    import time as _time

    if end_month is None:
        end_month = start_month

    start = datetime.strptime(start_month, "%Y%m")
    end = datetime.strptime(end_month, "%Y%m")
    symbol = db.symbol

    earliest = int((datetime.now(tz=BJ_TZ) - timedelta(days=180)).timestamp())
    from_ts = max(int(start.replace(tzinfo=BJ_TZ).timestamp()), earliest)
    to_ts = int((end.replace(day=1) + timedelta(days=32)).replace(day=1,
               tzinfo=BJ_TZ).timestamp())

    if from_ts >= to_ts:
        print("请求范围超出180天API限制，无可下载数据")
        return

    config = Configuration(host="https://api.gateio.ws/api/v4")
    with open(os.path.join(os.path.dirname(__file__), "API.txt")) as f:
        lines = f.read().strip().split("\n")
        config.key = lines[0].strip()
        config.secret = lines[1].strip()
    client = ApiClient(config)
    api = FuturesApi(client)

    print(f"下载 {symbol} LSR持仓数据: {datetime.fromtimestamp(from_ts, tz=BJ_TZ)} → "
          f"{datetime.fromtimestamp(to_ts, tz=BJ_TZ)}", flush=True)

    all_rows = []
    cursor = from_ts
    page = 0
    while cursor < to_ts:
        page += 1
        try:
            stats = api.list_contract_stats(
                "usdt", symbol, _from=cursor, interval="1h", limit=100)
        except Exception as e:
            print(f"  API错误: {e}, 等待5秒...", flush=True)
            _time.sleep(5)
            continue

        if not stats:
            break

        for s in stats:
            if s.time >= to_ts:
                break
            if s.top_lsr_size is not None:
                all_rows.append((s.time, _ts_to_str(s.time),
                                 s.top_lsr_size,
                                 s.top_long_size or 0,
                                 s.top_short_size or 0))

        last_ts = stats[-1].time
        if last_ts <= cursor:
            cursor += 3600
        else:
            cursor = last_ts + 1
        print(f"  第{page}页: {len(all_rows)} 条", flush=True)

    month_buckets: dict[str, list[tuple]] = {}
    for row in all_rows:
        ym = datetime.fromtimestamp(row[0], tz=BJ_TZ).strftime("%Y%m")
        if ym not in month_buckets:
            month_buckets[ym] = []
        month_buckets[ym].append(row)

    for ym in sorted(month_buckets.keys()):
        rows = month_buckets[ym]
        n = db.insert_lsr_batch(rows)
        print(f"  {ym}: 入库 {n} 条 (共 {len(rows)} 行)", flush=True)

    print(f"\n{symbol} LSR总计: {db.count_lsr()} 条")


# ======================================================================
if __name__ == "__main__":
    symbol = "ETH_USDT"
    db = KlineDB(symbol)
    download_history(db, start_month="202301", end_month="202606")
    download_funding_rates(db, start_month="202301", end_month="202606")
    print(f"\n{symbol} 最新K线: {db.get_latest_ts()}")
    print(f"{symbol} 最新资金费率: {db.get_latest_funding_rate()}")
# -*- coding: utf-8 -*-
"""
实盘系统配置文件 (支持三种运行模式)
────────────────────────────────────
  MODE:  PAPER_LOCAL      ← 本地模拟撮合 (默认, 零配置, 用真实行情+虚拟资金)
         PAPER_TESTNET    ← Gate官方合约模拟盘 (需要Testnet API Key)
         REAL             ← Gate真实合约 (需要真实API Key)

策略在三种模式下**完全一致**。
"""
import os
from datetime import timezone, timedelta
from enum import Enum

# ========== 时区 ==========
BJ_TZ = timezone(timedelta(hours=8))

# ========== 运行模式 ==========
class RunMode(str, Enum):
    PAPER_LOCAL   = "PAPER_LOCAL"
    PAPER_TESTNET = "PAPER_TESTNET"
    REAL          = "REAL"

# ‼️ 这里切换运行模式 (上线只需改这里)
# 公开版默认 PAPER_LOCAL：真实行情 + 本地撮合虚拟资金，零配置即可跑，不涉及任何真实下单
MODE = RunMode.PAPER_LOCAL

# ========== 模拟盘 Testnet 地址 (Gate官方) ==========
# 官方文档 2026/08/25 v4.0.0 确认:
#   REST Real:     https://api.gateio.ws/api/v4
#   REST Test:     https://api-testnet.gateapi.io/api/v4  (推荐 2026可用)
#   REST Test bk:  https://fx-api-testnet.gateio.ws/api/v4
#   WS  Real (USDT合约):       wss://fx-ws.gateio.ws/v4/ws/usdt
#   WS  Real SBE:              wss://fx-ws.gateio.ws/v4/ws/usdt/sbe
#   WS  Test (USDT合约):       wss://ws-testnet.gate.com/v4/ws/futures/usdt
#   WS  Test SBE:              wss://ws-testnet.gate.com/v4/ws/futures/usdt/sbe
#   WS  Real (BTC合约):        wss://fx-ws.gateio.ws/v4/ws/btc
#   WS  Test (BTC合约):        wss://fx-ws-testnet.gateio.ws/v4/ws/btc
TESTNET_BASE_URL = "https://api-testnet.gateapi.io/api/v4"
TESTNET_BASE_URL_FALLBACK = "https://fx-api-testnet.gateio.ws/api/v4"
REAL_BASE_URL = "https://api.gateio.ws/api/v4"

# WebSocket 服务地址 (按 settle & 模式查表)
# 文档说明：SBE (Simple Binary Encoding) 二进制协议推送比 JSON 快 5~10x、带宽省 80%，
#          推荐高频/做市/量化场景使用。先用 JSON 版通道，后续性能不足时可切 SBE。
WS_URLS = {
    RunMode.PAPER_LOCAL: {
        # PAPER_LOCAL 用真实 WS 行情 (实盘行情) + 本地撮合虚拟资金
        # 实盘合约通道名 futures.* 和真实一致，所以直接连 prod 行情
        "usdt":     "wss://fx-ws.gateio.ws/v4/ws/usdt",
        "usdt_sbe": "wss://fx-ws.gateio.ws/v4/ws/usdt/sbe",
        "btc":      "wss://fx-ws.gateio.ws/v4/ws/btc",
    },
    RunMode.PAPER_TESTNET: {
        "usdt":     "wss://ws-testnet.gate.com/v4/ws/futures/usdt",
        "usdt_sbe": "wss://ws-testnet.gate.com/v4/ws/futures/usdt/sbe",
        "btc":      "wss://fx-ws-testnet.gateio.ws/v4/ws/btc",
    },
    RunMode.REAL: {
        "usdt":     "wss://fx-ws.gateio.ws/v4/ws/usdt",
        "usdt_sbe": "wss://fx-ws.gateio.ws/v4/ws/usdt/sbe",
        "btc":      "wss://fx-ws.gateio.ws/v4/ws/btc",
    },
}

# ========== WS 全局设置 ==========
# 文档 L135-L154 强制说明：
#   "请尽快切换到字符串的推送支持，后续整型的推送将会下线"
#   不添加此 header: futures.orders.size / positions.size / trades.size 都会被截断为整数
#   添加此 header: size 等字段为字符串，支持 1.1、0.25、3.14 等小数张数
# 我们的合约每张 $1（GATE_IO.contract_size_usd=1.0），BTC 1.3%仓位算出来经常非整数
#  → **必须启用**（否则下单size是小数会被WS反推回来size=1，风险完全不可控）
WS_HEADERS = {
    "X-Gate-Size-Decimal": "1",
}
WS_PING_INTERVAL = 20          # 客户端主动 ping 间隔(秒)，协议层也有 ping 但双保险
WS_RECONNECT_BACKOFF = [1, 2, 4, 8, 15, 30]  # 重连退避 (秒)
WS_SUBSCRIBE_ID_BASE = 1000

# ========== WS 频道名 (固定常量，避免魔法字符串) ==========
# 公有频道（不需要鉴权）
WS_CH_PUBLIC = {
    "tickers":     "futures.tickers",      # 24hr 行情/涨跌幅
    "trades":      "futures.trades",       # 公共成交
    "kline":       "futures.candlesticks", # K线
    "book":        "futures.order_book",   # 完整深度 (20ms 支持 20档)
    "book_update": "futures.order_book_update",  # 深度增量 (20ms/100ms/1000ms)
    "book_ticker": "futures.book_ticker",  # BBO 最优买一/卖一
    "obu":         "futures.obu",          # 订单簿增量 v2
    "contract_info":    "futures.contract_info",    # 合约精度/档位变更
    "contract_stats":   "futures.contract_stats",   # 统计信息
    "public_liquidates":"futures.public_liquidates", # 公共强平聚合推送
    "adl_warning":      "futures.adl_warning",       # ADL 风险预警
}
# 私有频道（需要 WS 鉴权字段 auth）
WS_CH_PRIVATE = {
    "orders":     "futures.orders",     # 订单状态推送
    "balances":   "futures.balances",   # 余额变更 (REAL/PAPER_TESTNET 真实余额实时推)
    "positions":  "futures.positions",  # 持仓变更
    "usertrades": "futures.usertrades", # 用户私有成交
    "liquidates": "futures.liquidates", # 强平仓
    "autoclose":  "futures.auto_deleverages", # ADL 自动减仓
    "pos_close":  "futures.position_closes",   # 平仓事件 (2024变更日志新增)
    "autoorders": "futures.autoorders", # Stop-Limit 止盈止损自动订单推送
}
# 账户交易 API (通过 WS 的 event=api 发，替代 REST 下单/撤单，更低延迟)
WS_API = {
    "place":      "futures.order_place",
    "place_batch":"futures.order_batch_place",
    "cancel":     "futures.order_cancel",
    "cancel_all": "futures.order_cancel_cp",
    "amend":      "futures.order_amend",
    "list":       "futures.order_list",
    "status":     "futures.order_status",
    "cancel_ids": "futures.order_cancel_ids",  # 新增：按多个 id 批量撤单
}
# WS 鉴权签名串格式 (文档 L572 明确):
#   sign_str = f"channel={channel}&event={event}&time={time}"  ← 注意 time 是 Integer 请求时间戳
#   加密: HMAC-SHA512(secret.encode(), sign_str.encode()).hexdigest()
#   auth JSON 字段: { "method":"api_key", "KEY":<apikey>, "SIGN":<hex> }
#   放在订阅请求体的 req.auth 字段，不是 HTTP header
WS_AUTH_SIGN_TEMPLATE = "channel={c}&event={e}&time={t}"

# ========== 交易所 Gate.io ==========
GATE_IO = {
    # ── REAL 实盘 API Key/Secret ──
    # 公开版已清空：请通过环境变量 GATE_API_KEY / GATE_API_SECRET 注入，不要写进代码
    "real": {
        "api_key":    os.environ.get("GATE_API_KEY", ""),
        "api_secret": os.environ.get("GATE_API_SECRET", ""),
        "base_url":   REAL_BASE_URL,
    },
    # ── PAPER_TESTNET: Gate官方合约模拟盘 API Key (需要去模拟交易页单独申请, 和实盘不共用) ──
    "testnet": {
        "api_key":    "",          # TODO: 申请 Testnet Key 后填入
        "api_secret": "",          # TODO: 申请后填入
        "base_url":   TESTNET_BASE_URL,
    },
    # ── PAPER_LOCAL 本地模拟撮合不需要 API 凭据 (只读行情) ──
    "paper_local": {
        "api_key":    "",
        "api_secret": "",
        "base_url":   REAL_BASE_URL,    # 本地模拟撮合行情从实盘 REST 拉
    },
    "settle": "usdt",
    "contracts": {
        "BTC": "BTC_USDT",
        "ETH": "ETH_USDT",
        "SOL": "SOL_USDT",
    },
    "maker_fee": -0.00005,
    "taker_fee":  0.00050,
    "contract_size_usd": 1.0,
}

# ========== PAPER_LOCAL 本地模拟撮合参数 ==========
PAPER_LOCAL_CFG = {
    "virtual_initial_capital": 100_000.0,   # 模拟资金 10万 USDT
    "slippage_pct":            0.0003,      # 成交价滑点 0.03% (保守)
    "fill_ratio":              1.0,         # 限价单成交率 1.0=只要到价就成交
    "min_spread_pct":          0.0002,      # 最小买卖价差 0.02%
}

# ========== 组合配置 (三品种 1:1:1，三套模式共享) ==========
PORTFOLIO = {
    "symbols":           ["BTC", "ETH", "SOL"],
    "weights":           [1/3,    1/3,    1/3],
    "scale_factor":      1.0,
    "initial_capital":   100_000.0,                # 回测基准
    "real_capital":      10_000.0,                 # 实盘(PAPER_LOCAL虚拟)账户本金 USDT
    "max_open_risk_pct": 0.03,
    "hard_max_total_position_pct": 0.05,
}

# ========== 策略版本标识 (三品种 Config 由 get_config() 直接读取，与GUI完全一致) ==========
STRATEGY_VERSIONS = {
    "BTC": "v28",
    "ETH": "v89",
    "SOL": "v81",
}

# ========== 交易执行 (3种模式通用) ==========
TRADING = {
    "entry_interval_seconds":   7200,
    "bar_rollover_seconds":     30,
    "order_check_interval_seconds": 2,
    "heartbeat_interval_seconds": 60,
    # dry_run 在 PAPER_LOCAL / PAPER_TESTNET 下强制为 False (允许真实下单):
    #   PAPER_LOCAL → 发给本地模拟撮合
    #   PAPER_TESTNET → 发给官方模拟盘合约
    #   REAL → 发给真实交易所 (⚠️ 风险)
    #
    # 如果你想要"策略跑起来但是不发任何单"(哪怕本地模拟也不撮合)，改 True
    "dry_run":               False,
    "accept_slippage_pct":   0.0005,
    "order_timeout_seconds": 10,
    "max_retries":           3,
}

# ========== 风控硬规则 ==========
RISK = {
    "circuit_break_total_dd_pct":         0.20,
    "circuit_break_per_symbol_dd_pct":    0.30,
    "circuit_break_max_sl_in_day":        5,
    "cooldown_minutes_after_cb":          120,
    "max_leverage_hard":                  20,
    "max_position_pct_per_symbol":        0.02,
}

# ========== 数据库 / 日志 (每模式独立目录，避免混在一起) ==========
import os as _os
_MODE_DIR = MODE.value.lower()
PATHS = {
    "data_dir":       r"d:\quant\data",
    "log_dir":        rf"d:\quant\live\logs\{_MODE_DIR}",
    "trade_log_dir":  rf"d:\quant\live\trades\{_MODE_DIR}",
    "state_dir":      rf"d:\quant\live\state\{_MODE_DIR}",
    "account_dir":    rf"d:\quant\live\account\{_MODE_DIR}",   # PAPER_LOCAL 虚拟资金持久化
}

# ========== 通知 ==========
ALERTS = {
    "enable_email":    False,
    "enable_feishu":   False,
    "feishu_webhook":  "",
    "email": {
        "smtp_server": "smtp.qq.com",
        "smtp_port":   465,
        "user":        "",
        "password":    "",
        "to":          "",
    },
}

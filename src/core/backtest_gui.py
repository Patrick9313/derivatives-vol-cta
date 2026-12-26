import sys
import os
import math
import inspect
import threading
import importlib
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

import tkinter as tk
from tkinter import ttk

from core.backtest import DataRepository, BacktestEngine, VolatilityStrategy, BJ_TZ
from xau_usd.pickup_strategy import PickupConfig, PickupEngine

_STRATEGIES = {
    "Volatility": "波动率策略 (挂单限价)",
    "Pickup": "瀑布抄底 (暴跌波段)",
}
_XAU_PICKUP_DEFAULT = PickupConfig()

_EP = set(inspect.signature(BacktestEngine.__init__).parameters.keys()) - {'self'}
_SP = set(inspect.signature(VolatilityStrategy.__init__).parameters.keys()) - {'self'}

matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
matplotlib.rcParams["axes.unicode_minus"] = False

BG = "#1a1a2e"
CARD = "#16213e"
CARD2 = "#0f3460"
TEXT = "#ffffff"
TEXT2 = "#a0a0a0"
TEXT3 = "#666680"
BLUE = "#00d4ff"
BLUE_DIM = "#0099cc"
YELLOW = "#ffd700"
GREEN = "#00ff88"
RED = "#ff4757"
PURPLE = "#a855f7"
ORANGE = "#ff9500"
CYAN = "#06b6d4"
CHART_BG = "#0d1117"
CHART_TEXT = "#f1f5f9"
CHART_TEXT2 = "#94a3b8"
CHART_TEXT3 = "#64748b"
CHART_BORDER = "#334155"
FONT = ("Microsoft YaHei", 12)
FONT_BOLD = ("Microsoft YaHei", 12, "bold")

SYMBOLS = {
    "ETH": {"cfg_module": "eth_usdt.strategy_config", "symbol": "ETH_USDT", "name": "以太坊"},
    "BTC": {"cfg_module": "btc_usdt.strategy_config", "symbol": "BTC_USDT", "name": "比特币"},
    "SOL": {"cfg_module": "sol_usdt.strategy_config", "symbol": "SOL_USDT", "name": "Solana"},
    # === 贵金属 ===
    "XAU": {"cfg_module": "xau_usd.strategy_config", "symbol": "XAU_USD", "name": "黄金"},
    "XAG": {"cfg_module": "xag_usd.strategy_config", "symbol": "XAG_USD", "name": "白银"},
    "XPT": {"cfg_module": "xpt_usd.strategy_config", "symbol": "XPT_USD", "name": "铂金"},
    # === 能源 ===
    "XTI": {"cfg_module": "xti_usd.strategy_config", "symbol": "XTI_USD", "name": "WTI原油"},
    "XBR": {"cfg_module": "xbr_usd.strategy_config", "symbol": "XBR_USD", "name": "布伦特原油"},
    "NG":  {"cfg_module": "ng_usd.strategy_config", "symbol": "NG_USD", "name": "天然气"},
    # === 美国指数 ===
    "NAS100": {"cfg_module": "nas100_usd.strategy_config", "symbol": "NAS100_USD", "name": "纳指100"},
    "US500":  {"cfg_module": "us500_usd.strategy_config", "symbol": "US500_USD", "name": "标普500"},
    "US30":   {"cfg_module": "us30_usd.strategy_config", "symbol": "US30_USD", "name": "道琼斯"},
    # === 欧洲指数 ===
    "GER40": {"cfg_module": "ger40_usd.strategy_config", "symbol": "GER40_USD", "name": "德国DAX"},
    "UK100": {"cfg_module": "uk100_usd.strategy_config", "symbol": "UK100_USD", "name": "英国FTSE"},
    # === 亚太指数 ===
    "HK50": {"cfg_module": "hk50_usd.strategy_config", "symbol": "HK50_USD", "name": "恒生指数"},
    "JPN225": {"cfg_module": "jpn225_usd.strategy_config", "symbol": "JPN225_USD", "name": "日经225"},
    # === 农产品 ===
    "WHEAT": {"cfg_module": "wheat_usd.strategy_config", "symbol": "WHEAT_USD", "name": "小麦"},
    # === 组合 ===
    "BTC+ETH": {"cfg_module": None, "symbol": "PORTFOLIO_BE", "name": "BTC+ETH 1:1"},
    "BTC+ETH+SOL": {"cfg_module": None, "symbol": "PORTFOLIO_BES", "name": "BTC+ETH+SOL 1:1:1"},
}

PORTFOLIO_SYMBOLS_BE = ["BTC", "ETH"]
PORTFOLIO_SYMBOLS_BES = ["BTC", "ETH", "SOL"]
PORTFOLIO_COLORS = {"BTC": "#ff9500", "ETH": "#00d4ff", "SOL": "#a855f7"}
COMBO_COLOR = "#00ff88"

def get_config(symbol_key):
    info = SYMBOLS[symbol_key]
    if info["cfg_module"] is None:
        return None
    if info["cfg_module"] in sys.modules:
        module = importlib.reload(sys.modules[info["cfg_module"]])
    else:
        module = __import__(info["cfg_module"], fromlist=["cfg"])
    return module.cfg

class BacktestGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("波动率策略回测")
        self.root.geometry("1920x1080")
        self.root.minsize(1440, 860)
        self.root.configure(bg=BG)
        self.v = {}
        self.engine = self.ve = None
        self.m = self.vm = {}
        self.tr = self.vtr = []
        self.ec = self.vec = []
        self._tc = self._vc = []
        self._current_symbol = "ETH"
        self._current_strategy = "Volatility"  # Volatility | Pickup
        self._cfg = get_config(self._current_symbol)
        self._is_portfolio = False
        self._portfolio_mode = None   # None / "be_equal" / "bes_equal"
        self._portfolio_results = {}
        self._build()

    # ====== 组合模式辅助 ======
    def _pf_is_dual(self, pr=None):
        """BTC+ETH 双品种模式。"""
        return self._portfolio_mode == "be_equal"

    def _pf_is_triple(self, pr=None):
        """BTC+ETH+SOL 三品种模式。"""
        return self._portfolio_mode == "bes_equal"

    def _pf_symbols(self, pr=None):
        """用于展示/绘图/表格的「激活品种列表」。"""
        if self._pf_is_triple(pr):
            return list(PORTFOLIO_SYMBOLS_BES)
        return list(PORTFOLIO_SYMBOLS_BE)

    def _pf_title_parts(self, pr, weights):
        """返回 (策略名字符串, 描述字符串)。"""
        if self._pf_is_triple(pr):
            w_b = weights[0] * 100
            w_e = weights[1] * 100
            w_s = weights[2] * 100
            name = f"BTC+ETH+SOL 三品种1:1:1 (BTC {w_b:.0f}% + ETH {w_e:.0f}% + SOL {w_s:.0f}%)"
            desc = f"比特币/以太坊/Solana 各占{w_b:.0f}%资金, 各策略1%仓位, 合计总仓位1%, 权益曲线叠加"
            return name, desc
        else:
            w_b = weights[0] * 100
            w_e = weights[1] * 100
            name = f"BTC+ETH 双品种 1:1 (BTC {w_b:.0f}% + ETH {w_e:.0f}%)"
            desc = "比特币与以太坊各占 50% 资金，权益曲线叠加"
            return name, desc

    def _build(self):
        self.root.grid_rowconfigure(0, weight=0)
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_columnconfigure(0, weight=1)
        
        self._toolbar()
        self._main_area()

    def _toolbar(self):
        tb = tk.Frame(self.root, bg=CARD, bd=0, highlightbackground=CARD2, highlightthickness=1)
        tb.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 5))
        
        tk.Label(tb, text="品种", bg=CARD, fg=BLUE, font=FONT_BOLD).pack(side="left", padx=(12, 5))
        self.v["symbol"] = ttk.Combobox(tb, values=list(SYMBOLS.keys()), width=6, font=FONT)
        self.v["symbol"].set(self._current_symbol)
        self.v["symbol"].bind("<<ComboboxSelected>>", self._on_symbol_change)
        self.v["symbol"].pack(side="left", padx=(0, 15))

        tk.Label(tb, text="策略", bg=CARD, fg=YELLOW, font=FONT_BOLD).pack(side="left", padx=(12, 5))
        self.v["strategy"] = ttk.Combobox(tb, values=list(_STRATEGIES.keys()), width=10, font=FONT)
        self.v["strategy"].set(self._current_strategy)
        self.v["strategy"].bind("<<ComboboxSelected>>", self._on_strategy_change)
        self.v["strategy"].pack(side="left", padx=(0, 15))
        
        tk.Label(tb, text="训练", bg=CARD, fg=BLUE, font=FONT_BOLD).pack(side="left", padx=(12, 5))
        self.v["t_start"] = tk.Entry(tb, bg=CARD2, fg=TEXT, font=FONT, width=12, bd=0)
        self.v["t_start"].insert(0, self._cfg.TRAIN_START)
        self.v["t_start"].pack(side="left", padx=(0, 5))
        
        tk.Label(tb, text="→", bg=CARD, fg=TEXT3, font=FONT).pack(side="left", padx=5)
        
        self.v["t_end"] = tk.Entry(tb, bg=CARD2, fg=TEXT, font=FONT, width=12, bd=0)
        self.v["t_end"].insert(0, self._cfg.TRAIN_END)
        self.v["t_end"].pack(side="left", padx=(0, 15))
        
        tk.Label(tb, text="验证", bg=CARD, fg=BLUE, font=FONT_BOLD).pack(side="left", padx=(12, 5))
        self.v["v_start"] = tk.Entry(tb, bg=CARD2, fg=TEXT, font=FONT, width=12, bd=0)
        self.v["v_start"].insert(0, self._cfg.VAL_START)
        self.v["v_start"].pack(side="left", padx=(0, 5))
        
        tk.Label(tb, text="→", bg=CARD, fg=TEXT3, font=FONT).pack(side="left", padx=5)
        
        self.v["v_end"] = tk.Entry(tb, bg=CARD2, fg=TEXT, font=FONT, width=12, bd=0)
        self.v["v_end"].insert(0, self._cfg.VAL_END)
        self.v["v_end"].pack(side="left", padx=(0, 15))
        
        sep = tk.Frame(tb, bg=CARD2, width=1, height=20)
        sep.pack(side="left", padx=10)
        
        self.v["full"] = tk.BooleanVar(value=False)
        cb = tk.Checkbutton(tb, text="全量模式", variable=self.v["full"], bg=CARD, fg=TEXT,
                           selectcolor=CARD2, activebackground=CARD, activeforeground=TEXT,
                           font=FONT, bd=0)
        cb.pack(side="left", padx=(0, 15))
        
        sep2 = tk.Frame(tb, bg=CARD2, width=1, height=20)
        sep2.pack(side="left", padx=10)
        
        items = [("初始资金", "cap", str(int(self._cfg.INITIAL_CAPITAL)), 10, "USDT"),
                 ("仓位比例", "pp", str(round(self._cfg.POSITION_PCT*100, 2)), 6, "%"),
                 ("杠杆倍数", "lev", str(self._cfg.LEVERAGE), 4, "x")]
        for lbl, key, dflt, w, unit in items:
            tk.Label(tb, text=lbl, bg=CARD, fg=TEXT2, font=FONT).pack(side="left", padx=(10, 5))
            self.v[key] = tk.Entry(tb, bg=CARD2, fg=TEXT, font=FONT, width=w, bd=0)
            self.v[key].insert(0, dflt)
            self.v[key].pack(side="left", padx=(0, 3))
            tk.Label(tb, text=unit, bg=CARD, fg=TEXT3, font=FONT).pack(side="left", padx=(0, 10))
        
        self.status_label = tk.Label(tb, text="就绪", bg=CARD, fg=TEXT3, font=FONT)
        self.status_label.pack(side="right", padx=(0, 15))
        
        self.run_btn = tk.Button(tb, text="▶ 开始回测", command=self._go,
                                bg=BLUE, fg=BG, font=("Microsoft YaHei", 11, "bold"),
                                bd=0, cursor="hand2", padx=22, pady=6,
                                activebackground=BLUE_DIM)
        self.run_btn.pack(side="right", padx=(0, 15))

    def _on_symbol_change(self, event=None):
        symbol_key = self.v["symbol"].get()
        if symbol_key == self._current_symbol:
            return

        self._current_symbol = symbol_key
        # 设置组合模式类型
        if symbol_key == "BTC+ETH":
            self._is_portfolio = True
            self._portfolio_mode = "be_equal"  # BTC+ETH 固定1:1
        elif symbol_key == "BTC+ETH+SOL":
            self._is_portfolio = True
            self._portfolio_mode = "bes_equal"  # BTC:ETH:SOL = 1:1:1
        else:
            self._is_portfolio = False
            self._portfolio_mode = None

        # 非组合: 先更新 config (用于 _refresh_params_panel)
        if not self._is_portfolio and self._current_symbol not in ("BTC+ETH", "BTC+ETH+SOL"):
            self._cfg = get_config(symbol_key)

        # 切品种时: 如果当前策略不适用，自动切回 Volatility
        allowed = self._allowed_strategies(self._current_symbol)
        if self._current_strategy not in allowed:
            self._current_strategy = allowed[0]
            self.v["strategy"].set(self._current_strategy)

        self._apply_current_strategy_defaults()
        self._refresh_desc_text()
        self._refresh_params_panel()

    def _allowed_strategies(self, symbol_key):
        if symbol_key == "XAU":
            return ["Pickup"]  # XAU 只走 PickupStrategy (VolatilityStrategy 扫 45 组 0 通过)
        return ["Volatility"]

    def _on_strategy_change(self, event=None):
        # XAU 强制 PickupStrategy (VolatilityStrategy 对黄金无解)
        allowed = self._allowed_strategies(self._current_symbol)
        cur = self.v["strategy"].get()
        if cur not in allowed:
            cur = allowed[0]
            self.v["strategy"].set(cur)
        self._current_strategy = cur
        # 根据策略切默认标题 & 日期
        self._apply_current_strategy_defaults()
        self._refresh_desc_text()
        self._refresh_params_panel()

    def _apply_current_strategy_defaults(self):
        """根据当前 symbol + strategy 组合填工具栏日期 / 资金 / 仓位 / 杠杆。"""
        if self._current_strategy == "Pickup" and self._current_symbol == "XAU":
            pc = _XAU_PICKUP_DEFAULT
            self.root.title("黄金瀑布抄底 - PickupStrategy")
            # 日期: PickupConfig 内置
            self.v["t_start"].delete(0, tk.END)
            self.v["t_start"].insert(0, pc.TRAIN_START.strftime("%Y-%m-%d"))
            self.v["t_end"].delete(0, tk.END)
            self.v["t_end"].insert(0, pc.TRAIN_END.strftime("%Y-%m-%d"))
            self.v["v_start"].delete(0, tk.END)
            self.v["v_start"].insert(0, pc.VAL_START.strftime("%Y-%m-%d"))
            self.v["v_end"].delete(0, tk.END)
            self.v["v_end"].insert(0, pc.VAL_END.strftime("%Y-%m-%d"))
            self.v["cap"].delete(0, tk.END)
            self.v["cap"].insert(0, str(int(pc.INITIAL_CAPITAL)))
            self.v["pp"].delete(0, tk.END)
            self.v["pp"].insert(0, str(round(pc.POSITION_PCT * 100, 2)))
            self.v["lev"].delete(0, tk.END)
            self.v["lev"].insert(0, str(pc.LEVERAGE))
        else:
            # 保持 Volatility 逻辑不变
            sym_key = self._current_symbol
            if sym_key in ("BTC+ETH", "BTC+ETH+SOL"):
                cfg = get_config("BTC")
                self.root.title(f"波动率策略回测 - {SYMBOLS[sym_key]['name']}")
                self.v["t_start"].delete(0, tk.END); self.v["t_start"].insert(0, "2020-01-01")
                self.v["t_end"].delete(0, tk.END);   self.v["t_end"].insert(0, "2024-12-31")
                self.v["v_start"].delete(0, tk.END); self.v["v_start"].insert(0, "2025-01-01")
                self.v["v_end"].delete(0, tk.END);   self.v["v_end"].insert(0, "2026-06-30")
                self.v["cap"].delete(0, tk.END); self.v["cap"].insert(0, "100000")
                self.v["pp"].delete(0, tk.END);  self.v["pp"].insert(0, "1.00")
                self.v["lev"].delete(0, tk.END); self.v["lev"].insert(0, "200")
            else:
                cfg = get_config(sym_key)
                self._cfg = cfg
                self.root.title(f"波动率策略回测 - {SYMBOLS[sym_key]['name']} ({sym_key})")
                self.v["t_start"].delete(0, tk.END); self.v["t_start"].insert(0, str(cfg.TRAIN_START))
                self.v["t_end"].delete(0, tk.END);   self.v["t_end"].insert(0, str(cfg.TRAIN_END))
                self.v["v_start"].delete(0, tk.END); self.v["v_start"].insert(0, str(cfg.VAL_START))
                self.v["v_end"].delete(0, tk.END);   self.v["v_end"].insert(0, str(cfg.VAL_END))
                self.v["cap"].delete(0, tk.END); self.v["cap"].insert(0, str(int(cfg.INITIAL_CAPITAL)))
                self.v["pp"].delete(0, tk.END);  self.v["pp"].insert(0, str(round(cfg.POSITION_PCT*100, 2)))
                self.v["lev"].delete(0, tk.END); self.v["lev"].insert(0, str(cfg.LEVERAGE))

    def _build_performance_card(self, parent):
        """构建策略性能卡片 (训练/验证回测指标)."""
        c = self._cfg
        has_meta = hasattr(c, 'STRATEGY_VERSION')
        
        card = tk.Frame(parent, bg=CARD2, highlightbackground=BLUE, highlightthickness=1)
        card.pack(fill="x", padx=12, pady=(6, 8))
        
        if has_meta:
            # 版本徽章 + 策略名称
            ver_row = tk.Frame(card, bg=CARD2)
            ver_row.pack(fill="x", padx=10, pady=(8, 2))
            tk.Label(ver_row, text=f"⚙ {c.STRATEGY_VERSION}", bg=CARD2, fg=YELLOW,
                    font=("Microsoft YaHei", 11, "bold")).pack(side="left")
            tk.Label(ver_row, text=f"  {c.STRATEGY_NAME}", bg=CARD2, fg=BLUE,
                    font=("Microsoft YaHei", 11, "bold")).pack(side="left")
            
            desc_row = tk.Frame(card, bg=CARD2)
            desc_row.pack(fill="x", padx=10, pady=(0, 4))
            tk.Label(desc_row, text=c.STRATEGY_DESC, bg=CARD2, fg=GREEN,
                    font=("Microsoft YaHei", 10, "bold")).pack(side="left")
            
            # 训练集指标
            sep = tk.Frame(card, bg=CARD, height=1)
            sep.pack(fill="x", padx=10, pady=4)
            
            # 第一行: 收益 + 回撤
            perf_row = tk.Frame(card, bg=CARD2)
            perf_row.pack(fill="x", padx=10, pady=2)
            
            tk.Label(perf_row, text="📈 训练:", bg=CARD2, fg=TEXT2,
                    font=("Microsoft YaHei", 10, "bold")).pack(side="left")
            tk.Label(perf_row, text=f"收益 {c.TRAIN_RETURN:.1f}%", bg=CARD2, fg=GREEN if c.TRAIN_RETURN > 0 else RED,
                    font=("Microsoft YaHei", 10, "bold")).pack(side="left", padx=(4, 12))
            tk.Label(perf_row, text=f"回撤 {c.TRAIN_MAX_DD:.1f}%", bg=CARD2, fg=YELLOW,
                    font=("Microsoft YaHei", 10)).pack(side="left", padx=(0, 12))
            
            # 第二行: 夏普 + 交易数 + 胜率 + PF
            perf_row2 = tk.Frame(card, bg=CARD2)
            perf_row2.pack(fill="x", padx=10, pady=2)
            
            tk.Label(perf_row2, text="      ", bg=CARD2, fg=TEXT2,
                    font=("Microsoft YaHei", 10)).pack(side="left")
            
            sharpe_color = GREEN if c.TRAIN_SHARPE >= 1.0 else (YELLOW if c.TRAIN_SHARPE >= 0.5 else RED)
            tk.Label(perf_row2, text=f"夏普 {c.TRAIN_SHARPE:.2f}", bg=CARD2, fg=sharpe_color,
                    font=("Microsoft YaHei", 10, "bold")).pack(side="left", padx=(4, 12))
            tk.Label(perf_row2, text=f"交易 {c.TRAIN_TRADES}", bg=CARD2, fg=TEXT,
                    font=("Microsoft YaHei", 10)).pack(side="left", padx=(0, 12))
            tk.Label(perf_row2, text=f"胜率 {c.TRAIN_WIN_RATE:.1f}%", bg=CARD2, fg=TEXT,
                    font=("Microsoft YaHei", 10)).pack(side="left", padx=(0, 12))
            
            # PF和CAGR (如果有)
            if hasattr(c, 'TRAIN_PROFIT_FACTOR'):
                tk.Label(perf_row2, text=f"盈亏比 {c.TRAIN_PROFIT_FACTOR:.1f}", bg=CARD2, fg=GREEN,
                        font=("Microsoft YaHei", 10, "bold")).pack(side="left", padx=(0, 12))
            if hasattr(c, 'TRAIN_CAGR'):
                tk.Label(perf_row2, text=f"年化 {c.TRAIN_CAGR:.1f}%", bg=CARD2, fg=GREEN,
                        font=("Microsoft YaHei", 10, "bold")).pack(side="left")
            
            # 验证集
            sep2 = tk.Frame(card, bg=CARD, height=1)
            sep2.pack(fill="x", padx=10, pady=4)
            
            val_row = tk.Frame(card, bg=CARD2)
            val_row.pack(fill="x", padx=10, pady=2)
            tk.Label(val_row, text="📊 验证:", bg=CARD2, fg=TEXT2,
                    font=("Microsoft YaHei", 10, "bold")).pack(side="left")
            tk.Label(val_row, text=f"收益 {c.VAL_RETURN:.1f}%", bg=CARD2, fg=GREEN if c.VAL_RETURN > 0 else RED,
                    font=("Microsoft YaHei", 10, "bold")).pack(side="left", padx=(4, 12))
            tk.Label(val_row, text=f"回撤 {c.VAL_MAX_DD:.1f}%", bg=CARD2, fg=YELLOW,
                    font=("Microsoft YaHei", 10)).pack(side="left", padx=(0, 12))
            
            val_row2 = tk.Frame(card, bg=CARD2)
            val_row2.pack(fill="x", padx=10, pady=(0, 6))
            tk.Label(val_row2, text="      ", bg=CARD2, fg=TEXT2,
                    font=("Microsoft YaHei", 10)).pack(side="left")
            vsharpe_color = GREEN if c.VAL_SHARPE >= 1.0 else (YELLOW if c.VAL_SHARPE >= 0.5 else RED)
            tk.Label(val_row2, text=f"夏普 {c.VAL_SHARPE:.2f}", bg=CARD2, fg=vsharpe_color,
                    font=("Microsoft YaHei", 10, "bold")).pack(side="left", padx=(4, 12))
            tk.Label(val_row2, text=f"交易 {c.VAL_TRADES}", bg=CARD2, fg=TEXT,
                    font=("Microsoft YaHei", 10)).pack(side="left", padx=(0, 12))
            tk.Label(val_row2, text=f"胜率 {c.VAL_WIN_RATE:.1f}%", bg=CARD2, fg=TEXT,
                    font=("Microsoft YaHei", 10)).pack(side="left", padx=(0, 12))
            
            if hasattr(c, 'VAL_PROFIT_FACTOR'):
                tk.Label(val_row2, text=f"盈亏比 {c.VAL_PROFIT_FACTOR:.1f}", bg=CARD2, fg=GREEN,
                        font=("Microsoft YaHei", 10, "bold")).pack(side="left")
        else:
            tk.Label(card, text="⚙ 标准策略 (无性能元数据)", bg=CARD2, fg=TEXT3,
                    font=("Microsoft YaHei", 10)).pack(padx=10, pady=8)

    def _refresh_desc_text(self):
        for widget in self._desc_frame.winfo_children():
            widget.destroy()

        if self._is_portfolio:
            title_color = COMBO_COLOR
            if self._pf_is_triple():
                title_text = "[三品种 1:1:1] BTC + ETH + SOL（等权）"
                weights_text = "BTC 33.3%  +  ETH 33.3%  +  SOL 33.3%   (1:1:1等权)"
                tag_text = "三品种各自独立运行策略，资金等权分配，权益曲线叠加"
                desc_text = "BTC/ETH/SOL 各占33.3%资金, 用各自config最优仓位, 多资产分散风险"
            else:
                title_text = "[双品种 1:1] BTC + ETH（等权）"
                weights_text = "BTC 50%  +  ETH 50%   (固定1:1)"
                tag_text = "比特币与以太坊各自独立运行策略，各占一半资金，权益曲线按等权叠加"
                desc_text = "比特币与以太坊各占 50% 资金，双品种分散风险"

            title_lbl = tk.Label(self._desc_frame, text=title_text, bg=CARD, fg=title_color,
                                font=("Microsoft YaHei", 14, "bold"))
            title_lbl.pack(anchor="w", padx=12, pady=(8, 0))

            info_frame = tk.Frame(self._desc_frame, bg=CARD)
            info_frame.pack(fill="x", padx=12, pady=(6, 8))

            row1 = tk.Frame(info_frame, bg=CARD)
            row1.pack(fill="x", pady=2)
            tk.Label(row1, text="⚡ 组合:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
            tk.Label(row1, text=weights_text, bg=CARD, fg=TEXT, font=FONT).pack(side="left", padx=(5, 0))

            row2 = tk.Frame(info_frame, bg=CARD)
            row2.pack(fill="x", pady=2)
            tk.Label(row2, text="🎯 原理:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
            tk.Label(row2, text=tag_text, bg=CARD, fg=TEXT, font=FONT).pack(side="left", padx=(5, 0))

            row3 = tk.Frame(info_frame, bg=CARD)
            row3.pack(fill="x", pady=2)
            tk.Label(row3, text="📊 优势:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
            tk.Label(row3, text="分散化降低回撤 | Sharpe提升 | 非相关性收益叠加", bg=CARD, fg=GREEN, font=FONT).pack(side="left", padx=(5, 0))

            row4 = tk.Frame(info_frame, bg=CARD)
            row4.pack(fill="x", pady=2)
            tk.Label(row4, text="📋 说明:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
            tk.Label(row4, text=desc_text, bg=CARD, fg=TEXT3, font=("Microsoft YaHei", 10)).pack(side="left", padx=(5, 0))
            return

        title_lbl = tk.Label(self._desc_frame, text=f"[{self._cfg.STRATEGY_NAME}] {self._current_symbol}", bg=CARD, fg=BLUE,
                            font=("Microsoft YaHei", 14, "bold"))
        title_lbl.pack(anchor="w", padx=12, pady=(8, 0))
        
        # 性能卡片 (版本+回测指标)
        self._build_performance_card(self._desc_frame)
        
        # 策略亮点展示
        if hasattr(self._cfg, 'STRATEGY_HIGHLIGHTS'):
            hl_frame = tk.Frame(self._desc_frame, bg=CARD2, highlightbackground=GREEN, highlightthickness=1)
            hl_frame.pack(fill="x", padx=12, pady=(0, 8))
            
            tk.Label(hl_frame, text="⭐ 策略亮点", bg=CARD2, fg=GREEN,
                    font=("Microsoft YaHei", 11, "bold")).pack(anchor="w", padx=10, pady=(8, 4))
            
            for hl in self._cfg.STRATEGY_HIGHLIGHTS:
                row = tk.Frame(hl_frame, bg=CARD2)
                row.pack(fill="x", padx=10, pady=1)
                tk.Label(row, text=hl, bg=CARD2, fg=TEXT, font=FONT).pack(side="left")
        
        info_frame = tk.Frame(self._desc_frame, bg=CARD)
        info_frame.pack(fill="x", padx=12, pady=(0, 8))
        
        # 判断策略模式
        mode_text = "趋势跟踪" if self._cfg.BREAKOUT_MODE else "均值回归"
        mode_color = ORANGE if self._cfg.BREAKOUT_MODE else BLUE
        mode_tag = "📈" if self._cfg.BREAKOUT_MODE else "↔️"
        
        row1 = tk.Frame(info_frame, bg=CARD)
        row1.pack(fill="x", pady=2)
        tk.Label(row1, text=f"{mode_tag} 类型:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        tk.Label(row1, text=mode_text, bg=CARD, fg=mode_color, font=("Microsoft YaHei", 10, "bold")).pack(side="left", padx=(5, 8))
        
        # 显示波动率范围
        r_range_text = f"R=[{self._cfg.R_MIN:.0f}, {self._cfg.R_MAX:.0f}]"
        tk.Label(row1, text=r_range_text, bg=CARD, fg=TEXT, font=FONT).pack(side="left")
        
        row2 = tk.Frame(info_frame, bg=CARD)
        row2.pack(fill="x", pady=2)
        tk.Label(row2, text="🎯 入场:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        if self._cfg.BREAKOUT_MODE:
            entry_text = f"突破挂单 | 多+{self._cfg.LONG_MULT}R / 空-{self._cfg.SHORT_MULT}R"
        else:
            entry_text = f"限价挂单 | 多{self._cfg.LONG_MULT}R / 空{self._cfg.SHORT_MULT}R"
        tk.Label(row2, text=entry_text, 
                 bg=CARD, fg=TEXT, font=FONT).pack(side="left", padx=(5, 0))
        tk.Label(row2, text=f" | SL={self._cfg.SL_MULT}R | TP={self._cfg.TP_MULT}R", 
                 bg=CARD, fg=TEXT3, font=FONT).pack(side="left", padx=(0, 0))
        
        row3 = tk.Frame(info_frame, bg=CARD)
        row3.pack(fill="x", pady=2)
        
        # 过滤器状态
        filters = []
        if self._cfg.USE_RSI: filters.append(f"RSI({self._cfg.RSI_WINDOW})")
        if self._cfg.USE_ADX: filters.append(f"ADX<{self._cfg.ADX_THRESHOLD:.0f}")
        if self._cfg.USE_MA: filters.append(f"MA{self._cfg.MA_SHORT}/{self._cfg.MA_REGIME}")
        if self._cfg.USE_FR_FILTER: filters.append("资金费率")
        if getattr(self._cfg, 'USE_LSR_FILTER', False):
            lsr_tag = []
            lsl = getattr(self._cfg, 'LSR_LONG_SKIP_BELOW', 0.0)
            ssa = getattr(self._cfg, 'LSR_SHORT_SKIP_ABOVE', 100.0)
            dh  = getattr(self._cfg, 'LSR_DELTA_HOURS', 0)
            if lsl > 0:   lsr_tag.append(f"禁多(<{lsl:.2f})")
            if ssa < 100: lsr_tag.append(f"禁空(>{ssa:.2f})")
            if dh > 0:    lsr_tag.append(f"Δ{dh}h")
            filters.append("LSR(" + ",".join(lsr_tag) + ")" if lsr_tag else "LSR")
        
        tk.Label(row3, text="⚙ 过滤器:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        filter_text = " | ".join(filters) if filters else "无 (纯趋势)"
        filter_color = TEXT if filters else ORANGE
        tk.Label(row3, text=filter_text, 
                 bg=CARD, fg=filter_color, font=FONT).pack(side="left", padx=(5, 0))
        
        row4 = tk.Frame(info_frame, bg=CARD)
        row4.pack(fill="x", pady=2)
        modes = []
        if self._cfg.SHORT_USE_TREND_FILTER: modes.append("普通挂单")
        if self._cfg.STRONG_SHORT_ENABLE: modes.append("强空头")
        if self._cfg.CRASH_SHORT_ENABLE: modes.append("崩盘做空")
        if self._cfg.EARLY_SHORT_ENABLE: modes.append("牛转熊")
        if self._cfg.EXTREME_CHASE_ENABLE: modes.append("追空")
        tk.Label(row4, text="📉 做空模式:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        tk.Label(row4, text=" | ".join(modes) if modes else "单边趋势", 
                 bg=CARD, fg=PURPLE, font=FONT).pack(side="left", padx=(5, 0))
        
        row5 = tk.Frame(info_frame, bg=CARD)
        row5.pack(fill="x", pady=2)
        risks = []
        if self._cfg.BREAKEVEN_ENABLE: risks.append("保本止损")
        if self._cfg.TRAIL_ENABLE: risks.append("移动止盈")
        if self._cfg.PARTIAL_CLOSE_ENABLE: risks.append("部分止盈")
        if self._cfg.DD_DYNAMIC_POSITION_ENABLE: risks.append("动态仓位")
        if self._cfg.CONSECUTIVE_SL_LIMIT > 0: risks.append(f"连SL熔断")
        if self._cfg.USE_FR_FILTER: risks.append("FR过滤")
        tk.Label(row5, text="🛡 风控:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        tk.Label(row5, text=" | ".join(risks) if risks else "无", 
                 bg=CARD, fg=GREEN, font=FONT).pack(side="left", padx=(5, 0))

        row6 = tk.Frame(info_frame, bg=CARD)
        row6.pack(fill="x", pady=2)
        tk.Label(row6, text="📋 回测区间:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        tk.Label(row6, text=f"训练 {self._cfg.TRAIN_START} ~ {self._cfg.TRAIN_END} | 验证 {self._cfg.VAL_START} ~ {self._cfg.VAL_END}", 
                 bg=CARD, fg=TEXT3, font=("Microsoft YaHei", 10)).pack(side="left", padx=(5, 0))

    def _refresh_params_panel(self):
        for widget in self._params_container.winfo_children():
            widget.destroy()

        # ===== PickupStrategy 参数面板 =====
        if self._current_strategy == "Pickup" and self._current_symbol == "XAU":
            pc = _XAU_PICKUP_DEFAULT
            title_lbl = tk.Label(self._params_container, text="[Pickup] 黄金瀑布抄底 XAU", bg=CARD, fg=YELLOW,
                                 font=("Microsoft YaHei", 14, "bold"))
            title_lbl.pack(anchor="w", padx=12, pady=(12, 5))

            # 规则描述卡片
            card = tk.Frame(self._params_container, bg=CARD, highlightbackground=YELLOW, highlightthickness=1)
            card.pack(fill="x", padx=12, pady=(0, 8))
            rule_lines = [
                "📌 入场 V4: 4h bar 累计跌幅 ≤ -0.2% 触发做多 (黄金牛市 buy-only)",
                "📌 仓位 V4: 1% 保证金 × 500x = 5x 名义 (单笔风险仅 7.5%, 严控回撤)",
                "📌 出场 V4: SL 1.5% / TP 6% (RR=1:4) + HOLD 120bar 兜底出场",
                "📌 风控 V4: DD动态降仓 (12%→半仓, 22%→0.3x, 32%→0.1x) | COOLDOWN=2bar",
                "📌 推荐参数 V4-LW(低回撤版): DD ≤ 40% + Train/Val 双期正收益",
            ]
            for line in rule_lines:
                tk.Label(card, text=line, bg=CARD, fg=TEXT, justify="left",
                         font=("Microsoft YaHei", 10)).pack(anchor="w", padx=12, pady=(3, 0))
            tk.Label(card, text="⚠ DD 风控必开 | RR=1:4 宽TP吃趋势 | 5x 低名义让砸针不爆仓 | Trail实测锁不住黄金大趋势(关!)",
                     bg=CARD, fg=RED, font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", padx=12, pady=(3, 8))

            # 核心参数组
            self._param_group(self._params_container, "🎯 V4 入场核心参数", [
                ("累计跌幅窗口(bar)", "p_cum_bars", pc.CUM_N, "entry"),
                ("多头跌幅阈值(%, 如-0.2)", "p_cum_thresh", pc.CUM_THRESH, "entry"),
                ("空头涨幅阈值(%, 如0.2)", "p_cum_up_thresh", pc.CUM_UP_THRESH, "entry"),
                ("交易方向 (buy/sell/both)", "p_direction", pc.DIRECTION, "combobox", ["buy","sell","both"]),
                ("固定持有(bar)", "p_hold", pc.HOLD_BARS, "entry"),
                ("冷却期(bar)", "p_cooldown", pc.COOLDOWN, "entry"),
                ("MA过滤", "p_use_ma", pc.USE_MA_FILTER, "checkbox"),
                ("MA周期", "p_ma_period", pc.MA_PERIOD, "entry"),
                ("跌破MA才买", "p_ma_below", pc.MA_ENTRY_BELOW, "checkbox"),
            ])
            self._param_group(self._params_container, "🎯 V4 金字塔 + 仓位", [
                ("金字塔层数 (1=无, 2=首+1加)", "p_pyr_layers", pc.PYRAMID_LAYERS, "entry"),
                ("金字塔步长(%, 如 0.004=0.4%)", "p_pyr_step", pc.PYRAMID_STEP, "entry"),
                ("仓位比例 (%, 3%×500=15x名义)", "pp", pc.POSITION_PCT*100, "entry"),
                ("杠杆 (Gate黄金 CFD=500)", "lev", pc.LEVERAGE, "entry"),
                ("DD动态仓位风控", "p_dd_enable", pc.DD_ENABLE, "checkbox"),
            ])
            self._param_group(self._params_container, "🎯 V4 趋势跟踪出场 (RR=1:4)", [
                ("止损开关", "p_use_sl", pc.USE_SL, "checkbox"),
                ("止损 SL% (如 0.015=1.5%)", "p_sl_pct", pc.SL_PCT, "entry"),
                ("止盈 TP% (如 0.06=6%)",  "p_tp_pct", pc.TP_PCT,  "entry"),
                ("移动止盈开关 (实测关更好)", "p_use_trail", pc.USE_TRAIL, "checkbox"),
                ("Trail回撤%",           "p_trail_pct", pc.TP_TRAIL_PCT, "entry"),
                ("[旧]累计跌幅SL倍数(弃用)", "p_sl_mult", pc.SL_MULT, "entry"),
            ])

            # 性能卡片
            perfcard = tk.Frame(self._params_container, bg=CARD2, highlightbackground=YELLOW, highlightthickness=1)
            perfcard.pack(fill="x", padx=12, pady=(6, 8))
            tk.Label(perfcard, text="⚡ PickupStrategy V4-LW (低回撤冠军)  DD≤40% 实盘稳健版", bg=CARD2, fg=YELLOW,
                     font=("Microsoft YaHei", 11, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
            tk.Label(perfcard, text="Train(2020-2024): 137笔 / +167% / Sharpe=6.21 / DD=36.9% / WR=35%",
                     bg=CARD2, fg=TEXT3, font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", padx=10, pady=1)
            tk.Label(perfcard, text="Val  (2025-2026):  90笔 / +621% ✅ beat ETH / Sharpe=11.77 / DD=38.6% / WR=32% (vs ETH V +135%)",
                     bg=CARD2, fg=GREEN, font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", padx=10, pady=(1, 8))
            tk.Label(perfcard, text="入场: 4h跌0.2% buy-only | 仓位:1%保证金×500x=5x名义 | 出场:SL1.5%/TP6%/RR=1:4 | 风控:DD-L3 动态降仓(12→22→32)",
                     bg=CARD2, fg=TEXT, font=("Microsoft YaHei", 9)).pack(anchor="w", padx=10, pady=(0, 8))
            return

        if self._is_portfolio:
            title_color = COMBO_COLOR
            title = "📊 BTC+ETH 双品种 1:1（等权）"
            desc = "比特币与以太坊各占50%资金\n每个品种使用各自的策略配置文件运行，权益曲线按等权叠加"
            tk.Label(self._params_container, text=title, bg=BG, fg=title_color,
                    font=("Microsoft YaHei", 14, "bold")).pack(anchor="w", padx=8, pady=(12, 5))
            card = tk.Frame(self._params_container, bg=CARD, highlightbackground=CARD2, highlightthickness=1)
            card.pack(fill="x", padx=8, pady=(0, 6))
            tk.Label(card, text=desc,
                    bg=CARD, fg=TEXT, font=FONT, justify="left").pack(padx=12, pady=(12, 4), anchor="w")

            # 资金权重输入卡片 - 固定1:1
            wcard = tk.Frame(self._params_container, bg=CARD, highlightbackground=CARD2, highlightthickness=1)
            wcard.pack(fill="x", padx=8, pady=(0, 6))
            tk.Label(wcard, text="💰 固定权重（1:1等权）", bg=CARD, fg=COMBO_COLOR,
                    font=("Microsoft YaHei", 11, "bold")).pack(anchor="w", padx=12, pady=(10, 2))

            def _make_weight_row(parent, label, key, default_pct):
                row = tk.Frame(parent, bg=CARD)
                row.pack(fill="x", padx=12, pady=2)
                tk.Label(row, text=label, bg=CARD, fg=TEXT, font=FONT, width=8, anchor="w").pack(side="left")
                entry = tk.Entry(row, bg=CARD2, fg=TEXT, font=FONT, width=8, bd=0,
                                justify="right", disabledbackground=CARD2, disabledforeground=TEXT3)
                entry.insert(0, f"{default_pct:.2f}")
                entry.pack(side="left", padx=(2, 4))
                entry.config(state="disabled")
                tk.Label(row, text="%", bg=CARD, fg=TEXT3, font=FONT).pack(side="left")
                self.v[key] = entry

            _make_weight_row(wcard, "BTC", "w_btc", 50.00)
            _make_weight_row(wcard, "ETH", "w_eth", 50.00)

            foot = tk.Frame(wcard, bg=CARD)
            foot.pack(fill="x", padx=12, pady=(2, 10))
            tk.Label(foot, text="✅ 固定1:1等权 · 无需手动调整 · BTC/ETH各占一半资金",
                     bg=CARD, fg=GREEN, font=("Microsoft YaHei", 9, "bold")).pack(anchor="w")

            # 自动更新权重提示
            try:
                self._refresh_desc_text()
            except Exception:
                pass
            return
        
        self._param_group(self._params_container, "🎯 核心交易", [
            ("交易方向", "dir", self._cfg.DIRECTION, "combobox", ["both", "buy", "sell"]),
            ("多单距离", "lm", self._cfg.LONG_MULT, "entry"),
            ("空单距离", "sm", self._cfg.SHORT_MULT, "entry"),
            ("止损倍数", "slm", self._cfg.SL_MULT, "entry"),
            ("止盈倍数", "tpm", self._cfg.TP_MULT, "entry"),
            ("R下限", "rmin", self._cfg.R_MIN, "entry"),
            ("R上限", "rmax", self._cfg.R_MAX, "entry"),
        ])
        
        self._param_group(self._params_container, "📊 技术指标", [
            ("ADX过滤", "u_adx", self._cfg.USE_ADX, "checkbox"),
            ("多单ADX阈值", "adxt", self._cfg.ADX_THRESHOLD, "entry"),
            ("空单ADX阈值", "sadxt", self._cfg.SHORT_ADX_THRESHOLD, "entry"),
            ("ADX窗口", "adxw", self._cfg.ADX_WINDOW, "entry"),
            ("多单RSI", "u_rsi", self._cfg.USE_RSI, "checkbox"),
            ("RSI窗口", "rsiw", self._cfg.RSI_WINDOW, "entry"),
            ("RSI下限", "rsimi", self._cfg.RSI_MIN, "entry"),
            ("RSI上限", "rsima", self._cfg.RSI_MAX, "entry"),
            ("空单RSI", "u_srsi", self._cfg.USE_SHORT_RSI, "checkbox"),
            ("空单RSI下限", "srsimi", self._cfg.SHORT_RSI_MIN, "entry"),
            ("空单RSI上限", "srsima", self._cfg.SHORT_RSI_MAX, "entry"),
            ("MA过滤", "u_ma", self._cfg.USE_MA, "checkbox"),
            ("MA快线", "mas", self._cfg.MA_SHORT, "entry"),
            ("MA长线", "mal", self._cfg.MA_LONG, "entry"),
            ("MA慢线", "mar", self._cfg.MA_REGIME, "entry"),
        ])
        
        self._param_group(self._params_container, "📉 空单模式", [
            ("普通空单过滤", "shtf", self._cfg.SHORT_USE_TREND_FILTER, "checkbox"),
            ("要求-DI>+DI", "shdi", self._cfg.SHORT_REQUIRE_DI_BEAR, "checkbox"),
            ("最大反弹", "shmr", self._cfg.SHORT_MAX_REBOUND, "entry"),
            ("反弹窗口", "shrw", self._cfg.SHORT_REBOUND_WINDOW, "entry"),
            ("强空头", "sse", self._cfg.STRONG_SHORT_ENABLE, "checkbox"),
            ("强空ADX", "ssadxt", self._cfg.STRONG_SHORT_ADX_THRESH, "entry"),
            ("强空距离", "ssm", self._cfg.STRONG_SHORT_MULT, "entry"),
            ("崩盘空单", "cse", self._cfg.CRASH_SHORT_ENABLE, "checkbox"),
            ("崩盘DI差", "csdim", self._cfg.CRASH_SHORT_DI_MARGIN, "entry"),
            ("崩盘回撤", "csmdd", self._cfg.CRASH_MIN_DRAWDOWN, "entry"),
            ("崩盘反弹", "csmrc", self._cfg.CRASH_MAX_REBOUND_CLOSE, "entry"),
            ("崩盘RSI下限", "csrsn", self._cfg.CRASH_SHORT_RSI_MIN, "entry"),
            ("崩盘RSI上限", "csrsx", self._cfg.CRASH_SHORT_RSI_MAX, "entry"),
            ("崩盘距离", "csm", self._cfg.CRASH_SHORT_MULT, "entry"),
            ("崩盘冷却", "cscd", self._cfg.CRASH_SHORT_COOLDOWN_DAYS, "entry"),
            ("牛转熊空单", "ese", self._cfg.EARLY_SHORT_ENABLE, "checkbox"),
            ("早空ADX", "esa", self._cfg.EARLY_SHORT_ADX_MIN, "entry"),
            ("早空DI差", "esdim", self._cfg.EARLY_SHORT_DI_MARGIN, "entry"),
            ("早空回撤", "esdd", self._cfg.EARLY_SHORT_MIN_DRAWDOWN, "entry"),
            ("早空反弹", "esrbma", self._cfg.EARLY_SHORT_MAX_REBOUND, "entry"),
            ("早空RSI下限", "esrsn", self._cfg.EARLY_SHORT_RSI_MIN, "entry"),
            ("早空RSI上限", "esrsx", self._cfg.EARLY_SHORT_RSI_MAX, "entry"),
            ("早空距离", "esm", self._cfg.EARLY_SHORT_MULT, "entry"),
            ("早空冷却", "escd", self._cfg.EARLY_SHORT_COOLDOWN_DAYS, "entry"),
            ("极端追空", "xce", self._cfg.EXTREME_CHASE_ENABLE, "checkbox"),
            ("追空ADX", "xca", self._cfg.EXTREME_CHASE_ADX_MIN, "entry"),
            ("追空DI差", "xcdim", self._cfg.EXTREME_CHASE_DI_MARGIN, "entry"),
            ("追空回撤", "xcdd", self._cfg.EXTREME_CHASE_MIN_DRAWDOWN, "entry"),
            ("追空反弹", "xcmr", self._cfg.EXTREME_CHASE_MAX_REBOUND, "entry"),
            ("追空RSI下限", "xcrsn", self._cfg.EXTREME_CHASE_RSI_MIN, "entry"),
            ("追空RSI上限", "xcrsx", self._cfg.EXTREME_CHASE_RSI_MAX, "entry"),
            ("追空距离", "xcm", self._cfg.EXTREME_CHASE_MULT, "entry"),
            ("追空止损", "xcsl", self._cfg.EXTREME_CHASE_SL_MULT, "entry"),
        ])
        
        self._param_group(self._params_container, "🛡 风控成本", [
            ("Maker费率", "mf", self._cfg.MAKER_FEE, "entry"),
            ("Taker费率", "tf", self._cfg.TAKER_FEE, "entry"),
            ("移动止损", "ute", self._cfg.TRAIL_ENABLE, "checkbox"),
            ("移动距离", "tedr", self._cfg.TRAIL_DIST_R, "entry"),
            ("资金费率过滤", "ufr", self._cfg.USE_FR_FILTER, "checkbox"),
            ("空单FR阈值", "frsmin", self._cfg.SHORT_FR_MIN_THRESH, "entry"),
            ("多单FR阈值", "frlmax", self._cfg.LONG_FR_MAX_THRESH, "entry"),
        ])

        # ==================================================================
        #  🆕 大户持仓多空比 (LSR) 过滤器
        #  top_lsr_size = top_long_size / top_short_size
        #  水平阈值: lsr < lsl → 禁多;  lsr > ssa → 禁空
        #  变化率  : Δlsr = lsr(t) - lsr(t-dh);  Δ<ldls → 禁多;  Δ>ldsa → 禁空
        # ==================================================================
        self._param_group(self._params_container, "📈 大户多空比 LSR 过滤器", [
            ("LSR 总开关",   "ulr",  getattr(self._cfg, 'USE_LSR_FILTER', False),    "checkbox"),
            ("做多禁入阈值 (lsr < X → 禁多)",   "lsl",  getattr(self._cfg, 'LSR_LONG_SKIP_BELOW',  0.0),   "entry"),
            ("做空禁入阈值 (lsr > X → 禁空)",   "ssa",  getattr(self._cfg, 'LSR_SHORT_SKIP_ABOVE', 100.0),  "entry"),
            ("变化率窗口(小时, 0=关)",          "ldh",  getattr(self._cfg, 'LSR_DELTA_HOURS', 0),           "entry"),
            ("Δlsr 做多阈值 (Δ < X → 禁多)",   "ldls", getattr(self._cfg, 'LSR_DELTA_LONG_SKIP_BELOW', -100.0),   "entry"),
            ("Δlsr 做空阈值 (Δ > X → 禁空)",   "ldsa", getattr(self._cfg, 'LSR_DELTA_SHORT_SKIP_ABOVE', 100.0),   "entry"),
        ])
        lsr_card = tk.Frame(self._params_container, bg=CARD,
                            highlightbackground=BLUE, highlightthickness=1)
        lsr_card.pack(fill="x", padx=8, pady=(0, 10))
        tk.Label(lsr_card, bg=CARD, fg=BLUE, font=FONT_BOLD, anchor="w",
                 text="🔥 LSR 过滤器 - 最近180天实测最优").pack(fill="x", padx=10, pady=(8, 3))
        tk.Label(lsr_card, bg=CARD, fg=TEXT, justify="left", anchor="w",
                 text=("BTC 推荐: ulr=开, ssa=1.10, lsl=0, Δ关  → Ret -29.8% → +18.9% (+48.7%)\n"
                       "SOL 推荐: ulr=开, lsl=0.95, ssa=1.0, ldh=48, ldsa=0.05  → Ret -67.5% → -28.0% (+39.5%)\n"
                       "ETH 推荐: 关 (策略本身完美, 基线已 +58.7%)\n"
                       "数据源: Gate.io contract_stats  粒度: 1h  最远: 180 天"),
                 font=("Microsoft YaHei", 9)).pack(fill="x", padx=10, pady=(0, 6), anchor="w")
        tk.Label(lsr_card, bg=CARD, fg=GREEN, justify="left", anchor="w",
                 text="⚠ 核心原则: 禁止跟大户对着干! LSR>1.1 还去做空 = 送钱给大户",
                 font=("Microsoft YaHei", 9, "bold")).pack(fill="x", padx=10, pady=(0, 8), anchor="w")

        self._params_canvas.configure(scrollregion=self._params_canvas.bbox("all"))

    def _main_area(self):
        main = tk.Frame(self.root, bg=BG, bd=0)
        main.grid(row=1, column=0, sticky="nsew", padx=10, pady=(5, 10))
        
        paned = ttk.PanedWindow(main, orient=tk.HORIZONTAL)
        paned.pack(fill="both", expand=True)
        
        left_frame = tk.Frame(paned, bg=BG, width=600)
        paned.add(left_frame, weight=1)
        
        right_frame = tk.Frame(paned, bg=BG, width=1200)
        paned.add(right_frame, weight=3)
        
        self._left_panel(left_frame)
        self._right_panel(right_frame)

    def _left_panel(self, parent):
        self._desc_text_widget(parent)
        
        chart_frame = tk.Frame(parent, bg=CHART_BG, bd=0)
        chart_frame.pack(fill="both", expand=True, pady=(5, 0))
        
        self.fig, (self.a1, self.a2, self.a3) = plt.subplots(3, 1, figsize=(16, 9), dpi=100,
                                                             facecolor=CHART_BG)
        for ax in (self.a1, self.a2, self.a3):
            ax.set_facecolor(CHART_BG)
            ax.tick_params(colors=CHART_TEXT3, labelsize=10)
            ax.grid(True, alpha=0.08, color=CHART_BORDER, lw=0.5)
            for sp in ax.spines.values():
                sp.set_color(CHART_BORDER)
        
        self.fig.subplots_adjust(hspace=0.08, left=0.07, right=0.98, top=0.95, bottom=0.08)
        self.canvas = FigureCanvasTkAgg(self.fig, master=chart_frame)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

    def _desc_text_widget(self, parent):
        self._desc_frame = tk.Frame(parent, bg=CARD, bd=0, highlightbackground=CARD2, highlightthickness=1)
        self._desc_frame.pack(fill="x", pady=(0, 6))
        
        title_lbl = tk.Label(self._desc_frame, text=f"[{self._cfg.STRATEGY_NAME}] {self._current_symbol}", bg=CARD, fg=BLUE, 
                            font=("Microsoft YaHei", 14, "bold"))
        title_lbl.pack(anchor="w", padx=12, pady=(8, 0))
        
        # 性能卡片
        self._build_performance_card(self._desc_frame)
        
        # 策略亮点
        if hasattr(self._cfg, 'STRATEGY_HIGHLIGHTS'):
            hl_frame = tk.Frame(self._desc_frame, bg=CARD2, highlightbackground=GREEN, highlightthickness=1)
            hl_frame.pack(fill="x", padx=12, pady=(0, 8))
            
            tk.Label(hl_frame, text="⭐ 策略亮点", bg=CARD2, fg=GREEN,
                    font=("Microsoft YaHei", 11, "bold")).pack(anchor="w", padx=10, pady=(8, 4))
            
            for hl in self._cfg.STRATEGY_HIGHLIGHTS:
                row = tk.Frame(hl_frame, bg=CARD2)
                row.pack(fill="x", padx=10, pady=1)
                tk.Label(row, text=hl, bg=CARD2, fg=TEXT, font=FONT).pack(side="left")
        
        info_frame = tk.Frame(self._desc_frame, bg=CARD)
        info_frame.pack(fill="x", padx=12, pady=(0, 8))
        
        # 判断策略模式
        mode_text = "趋势跟踪" if self._cfg.BREAKOUT_MODE else "均值回归"
        mode_color = ORANGE if self._cfg.BREAKOUT_MODE else BLUE
        mode_tag = "📈" if self._cfg.BREAKOUT_MODE else "↔️"
        
        row1 = tk.Frame(info_frame, bg=CARD)
        row1.pack(fill="x", pady=2)
        tk.Label(row1, text=f"{mode_tag} 类型:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        tk.Label(row1, text=mode_text, bg=CARD, fg=mode_color, font=("Microsoft YaHei", 10, "bold")).pack(side="left", padx=(5, 8))
        r_range_text = f"R=[{self._cfg.R_MIN:.0f}, {self._cfg.R_MAX:.0f}]"
        tk.Label(row1, text=r_range_text, bg=CARD, fg=TEXT, font=FONT).pack(side="left")
        
        row2 = tk.Frame(info_frame, bg=CARD)
        row2.pack(fill="x", pady=2)
        tk.Label(row2, text="🎯 入场:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        if self._cfg.BREAKOUT_MODE:
            entry_text = f"突破挂单 | 多+{self._cfg.LONG_MULT}R / 空-{self._cfg.SHORT_MULT}R"
        else:
            entry_text = f"限价挂单 | 多{self._cfg.LONG_MULT}R / 空{self._cfg.SHORT_MULT}R"
        tk.Label(row2, text=entry_text, 
                 bg=CARD, fg=TEXT, font=FONT).pack(side="left", padx=(5, 0))
        tk.Label(row2, text=f" | SL={self._cfg.SL_MULT}R | TP={self._cfg.TP_MULT}R", 
                 bg=CARD, fg=TEXT3, font=FONT).pack(side="left")
        
        row3 = tk.Frame(info_frame, bg=CARD)
        row3.pack(fill="x", pady=2)
        filters = []
        if self._cfg.USE_RSI: filters.append(f"RSI({self._cfg.RSI_WINDOW})")
        if self._cfg.USE_ADX: filters.append(f"ADX<{self._cfg.ADX_THRESHOLD:.0f}")
        if self._cfg.USE_MA: filters.append(f"MA{self._cfg.MA_SHORT}/{self._cfg.MA_REGIME}")
        if self._cfg.USE_FR_FILTER: filters.append("资金费率")
        if getattr(self._cfg, 'USE_LSR_FILTER', False):
            lsr_tag = []
            lsl = getattr(self._cfg, 'LSR_LONG_SKIP_BELOW', 0.0)
            ssa = getattr(self._cfg, 'LSR_SHORT_SKIP_ABOVE', 100.0)
            dh  = getattr(self._cfg, 'LSR_DELTA_HOURS', 0)
            if lsl > 0:   lsr_tag.append(f"禁多(<{lsl:.2f})")
            if ssa < 100: lsr_tag.append(f"禁空(>{ssa:.2f})")
            if dh > 0:    lsr_tag.append(f"Δ{dh}h")
            filters.append("LSR(" + ",".join(lsr_tag) + ")" if lsr_tag else "LSR")
        tk.Label(row3, text="⚙ 过滤器:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        filter_text = " | ".join(filters) if filters else "无 (纯趋势)"
        filter_color = TEXT if filters else ORANGE
        tk.Label(row3, text=filter_text, 
                 bg=CARD, fg=filter_color, font=FONT).pack(side="left", padx=(5, 0))
        
        row4 = tk.Frame(info_frame, bg=CARD)
        row4.pack(fill="x", pady=2)
        modes = []
        if self._cfg.SHORT_USE_TREND_FILTER: modes.append("普通挂单")
        if self._cfg.STRONG_SHORT_ENABLE: modes.append("强空头")
        if self._cfg.CRASH_SHORT_ENABLE: modes.append("崩盘做空")
        if self._cfg.EARLY_SHORT_ENABLE: modes.append("牛转熊")
        if self._cfg.EXTREME_CHASE_ENABLE: modes.append("追空")
        tk.Label(row4, text="📉 做空模式:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        tk.Label(row4, text=" | ".join(modes) if modes else "单边趋势", 
                 bg=CARD, fg=PURPLE, font=FONT).pack(side="left", padx=(5, 0))
        
        row5 = tk.Frame(info_frame, bg=CARD)
        row5.pack(fill="x", pady=2)
        risks = []
        if self._cfg.BREAKEVEN_ENABLE: risks.append("保本止损")
        if self._cfg.TRAIL_ENABLE: risks.append("移动止盈")
        if self._cfg.PARTIAL_CLOSE_ENABLE: risks.append("部分止盈")
        if self._cfg.DD_DYNAMIC_POSITION_ENABLE: risks.append("动态仓位")
        if self._cfg.CONSECUTIVE_SL_LIMIT > 0: risks.append("连SL熔断")
        if self._cfg.USE_FR_FILTER: risks.append("FR过滤")
        tk.Label(row5, text="🛡 风控:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        tk.Label(row5, text=" | ".join(risks) if risks else "无", 
                 bg=CARD, fg=GREEN, font=FONT).pack(side="left", padx=(5, 0))

        row6 = tk.Frame(info_frame, bg=CARD)
        row6.pack(fill="x", pady=2)
        tk.Label(row6, text="📋 回测区间:", bg=CARD, fg=TEXT2, font=FONT).pack(side="left")
        tk.Label(row6, text=f"训练 {self._cfg.TRAIN_START} ~ {self._cfg.TRAIN_END} | 验证 {self._cfg.VAL_START} ~ {self._cfg.VAL_END}", 
                 bg=CARD, fg=TEXT3, font=("Microsoft YaHei", 10)).pack(side="left", padx=(5, 0))

    def _right_panel(self, parent):
        notebook = ttk.Notebook(parent)
        style = ttk.Style()
        style.configure("TNotebook", background=BG)
        style.configure("TNotebook.Tab", background=CARD, foreground=TEXT2, 
                        font=FONT, padding=[15, 5])
        style.map("TNotebook.Tab", 
                  background=[("selected", BLUE), ("active", CARD2)],
                  foreground=[("selected", BG), ("active", TEXT)])
        notebook.pack(fill="both", expand=True)
        
        result_tab = tk.Frame(notebook, bg=BG)
        notebook.add(result_tab, text="📊 结果")
        
        params_tab = tk.Frame(notebook, bg=BG)
        notebook.add(params_tab, text="⚙ 参数")
        
        self._result_panel(result_tab)
        self._params_panel(params_tab)

    def _result_panel(self, parent):
        mf = tk.Frame(parent, bg=BG)
        mf.pack(fill="x", pady=(5, 5))
        mf.grid_columnconfigure(0, weight=1)
        mf.grid_columnconfigure(1, weight=1)
        
        for idx, (title, key) in enumerate([("训练集", "tr"), ("验证集", "va")]):
            box = tk.Frame(mf, bg=CARD, highlightbackground=CARD2, highlightthickness=1)
            box.grid(row=0, column=idx, sticky="nsew", padx=(0, 5) if idx == 0 else 0, ipady=10)
            
            tk.Label(box, text=title, bg=CARD, fg=BLUE, font=("Microsoft YaHei", 16, "bold")).pack(padx=12, pady=(12, 0))
            
            text = tk.Text(box, bg=CARD, fg=TEXT, font=("Consolas", 14),
                          wrap=tk.NONE, bd=0, highlightthickness=0)
            text.pack(fill="both", expand=True, padx=10, pady=(8, 12))
            
            if key == "tr":
                self.tr_m = text
            else:
                self.va_m = text
        
        tc_frame = tk.Frame(parent, bg=CARD, highlightbackground=CARD2, highlightthickness=1)
        tc_frame.pack(fill="both", expand=True, pady=(0, 5))

        self._trades_title_lbl = tk.Label(tc_frame, text="交易记录(训练集)", bg=CARD, fg=BLUE,
                                          font=("Microsoft YaHei", 16, "bold"))
        self._trades_title_lbl.pack(padx=12, pady=(12, 0))

        self._tree_single_cols = ["入场时间", "出场时间", "方向", "入场价", "出场价", "盈亏", "原因"]
        self._tree_portfolio_cols = ["品种", "入场时间", "出场时间", "方向", "入场价", "出场价", "盈亏", "原因"]
        self.tree = ttk.Treeview(tc_frame, columns=self._tree_single_cols, show="headings", height=10)
        self._setup_tree_columns(self._tree_single_cols, single=True)
        self._current_tree_cols = "single"
        
        style = ttk.Style()
        style.configure("Treeview", background=CARD, foreground=TEXT, fieldbackground=CARD, font=("Consolas", 14))
        style.configure("Treeview.Heading", background=CARD2, foreground=TEXT, font=("Microsoft YaHei", 14, "bold"))
        
        scrollbar = ttk.Scrollbar(tc_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        
        self.tree.pack(side="left", fill="both", expand=True, padx=10, pady=(8, 12))
        scrollbar.pack(side="right", fill="y", padx=(0, 10), pady=(8, 12))

    def _params_panel(self, parent):
        self._params_scroll = tk.Scrollbar(parent, orient="vertical")
        self._params_scroll.pack(side="right", fill="y")
        
        self._params_canvas = tk.Canvas(parent, yscrollcommand=self._params_scroll.set, bg=BG, bd=0, highlightthickness=0)
        self._params_canvas.pack(side="left", fill="both", expand=True)
        self._params_scroll.configure(command=self._params_canvas.yview)
        
        self._params_container = tk.Frame(self._params_canvas, bg=BG)
        self._params_canvas.create_window((0, 0), window=self._params_container, anchor="nw")
        self._params_container.bind("<Configure>", lambda e: self._params_canvas.configure(scrollregion=self._params_canvas.bbox("all")))
        
        self._param_group(self._params_container, "🎯 核心交易", [
            ("交易方向", "dir", self._cfg.DIRECTION, "combobox", ["both", "buy", "sell"]),
            ("多单距离", "lm", self._cfg.LONG_MULT, "entry"),
            ("空单距离", "sm", self._cfg.SHORT_MULT, "entry"),
            ("止损倍数", "slm", self._cfg.SL_MULT, "entry"),
            ("止盈倍数", "tpm", self._cfg.TP_MULT, "entry"),
            ("R下限", "rmin", self._cfg.R_MIN, "entry"),
            ("R上限", "rmax", self._cfg.R_MAX, "entry"),
        ])
        
        self._param_group(self._params_container, "📊 技术指标", [
            ("ADX过滤", "u_adx", self._cfg.USE_ADX, "checkbox"),
            ("多单ADX阈值", "adxt", self._cfg.ADX_THRESHOLD, "entry"),
            ("空单ADX阈值", "sadxt", self._cfg.SHORT_ADX_THRESHOLD, "entry"),
            ("ADX窗口", "adxw", self._cfg.ADX_WINDOW, "entry"),
            ("多单RSI", "u_rsi", self._cfg.USE_RSI, "checkbox"),
            ("RSI窗口", "rsiw", self._cfg.RSI_WINDOW, "entry"),
            ("RSI下限", "rsimi", self._cfg.RSI_MIN, "entry"),
            ("RSI上限", "rsima", self._cfg.RSI_MAX, "entry"),
            ("空单RSI", "u_srsi", self._cfg.USE_SHORT_RSI, "checkbox"),
            ("空单RSI下限", "srsimi", self._cfg.SHORT_RSI_MIN, "entry"),
            ("空单RSI上限", "srsima", self._cfg.SHORT_RSI_MAX, "entry"),
            ("MA过滤", "u_ma", self._cfg.USE_MA, "checkbox"),
            ("MA快线", "mas", self._cfg.MA_SHORT, "entry"),
            ("MA长线", "mal", self._cfg.MA_LONG, "entry"),
            ("MA慢线", "mar", self._cfg.MA_REGIME, "entry"),
        ])
        
        self._param_group(self._params_container, "📉 空单模式", [
            ("普通空单过滤", "shtf", self._cfg.SHORT_USE_TREND_FILTER, "checkbox"),
            ("要求-DI>+DI", "shdi", self._cfg.SHORT_REQUIRE_DI_BEAR, "checkbox"),
            ("最大反弹", "shmr", self._cfg.SHORT_MAX_REBOUND, "entry"),
            ("反弹窗口", "shrw", self._cfg.SHORT_REBOUND_WINDOW, "entry"),
            ("强空头", "sse", self._cfg.STRONG_SHORT_ENABLE, "checkbox"),
            ("强空ADX", "ssadxt", self._cfg.STRONG_SHORT_ADX_THRESH, "entry"),
            ("强空距离", "ssm", self._cfg.STRONG_SHORT_MULT, "entry"),
            ("崩盘空单", "cse", self._cfg.CRASH_SHORT_ENABLE, "checkbox"),
            ("崩盘DI差", "csdim", self._cfg.CRASH_SHORT_DI_MARGIN, "entry"),
            ("崩盘回撤", "csmdd", self._cfg.CRASH_MIN_DRAWDOWN, "entry"),
            ("崩盘反弹", "csmrc", self._cfg.CRASH_MAX_REBOUND_CLOSE, "entry"),
            ("崩盘RSI下限", "csrsn", self._cfg.CRASH_SHORT_RSI_MIN, "entry"),
            ("崩盘RSI上限", "csrsx", self._cfg.CRASH_SHORT_RSI_MAX, "entry"),
            ("崩盘距离", "csm", self._cfg.CRASH_SHORT_MULT, "entry"),
            ("崩盘冷却", "cscd", self._cfg.CRASH_SHORT_COOLDOWN_DAYS, "entry"),
            ("牛转熊空单", "ese", self._cfg.EARLY_SHORT_ENABLE, "checkbox"),
            ("早空ADX", "esa", self._cfg.EARLY_SHORT_ADX_MIN, "entry"),
            ("早空DI差", "esdim", self._cfg.EARLY_SHORT_DI_MARGIN, "entry"),
            ("早空回撤", "esdd", self._cfg.EARLY_SHORT_MIN_DRAWDOWN, "entry"),
            ("早空反弹", "esrbma", self._cfg.EARLY_SHORT_MAX_REBOUND, "entry"),
            ("早空RSI下限", "esrsn", self._cfg.EARLY_SHORT_RSI_MIN, "entry"),
            ("早空RSI上限", "esrsx", self._cfg.EARLY_SHORT_RSI_MAX, "entry"),
            ("早空距离", "esm", self._cfg.EARLY_SHORT_MULT, "entry"),
            ("早空冷却", "escd", self._cfg.EARLY_SHORT_COOLDOWN_DAYS, "entry"),
            ("极端追空", "xce", self._cfg.EXTREME_CHASE_ENABLE, "checkbox"),
            ("追空ADX", "xca", self._cfg.EXTREME_CHASE_ADX_MIN, "entry"),
            ("追空DI差", "xcdim", self._cfg.EXTREME_CHASE_DI_MARGIN, "entry"),
            ("追空回撤", "xcdd", self._cfg.EXTREME_CHASE_MIN_DRAWDOWN, "entry"),
            ("追空反弹", "xcmr", self._cfg.EXTREME_CHASE_MAX_REBOUND, "entry"),
            ("追空RSI下限", "xcrsn", self._cfg.EXTREME_CHASE_RSI_MIN, "entry"),
            ("追空RSI上限", "xcrsx", self._cfg.EXTREME_CHASE_RSI_MAX, "entry"),
            ("追空距离", "xcm", self._cfg.EXTREME_CHASE_MULT, "entry"),
            ("追空止损", "xcsl", self._cfg.EXTREME_CHASE_SL_MULT, "entry"),
        ])
        
        self._param_group(self._params_container, "🛡 风控成本", [
            ("Maker费率", "mf", self._cfg.MAKER_FEE, "entry"),
            ("Taker费率", "tf", self._cfg.TAKER_FEE, "entry"),
            ("移动止损", "ute", self._cfg.TRAIL_ENABLE, "checkbox"),
            ("移动距离", "tedr", self._cfg.TRAIL_DIST_R, "entry"),
            ("资金费率过滤", "ufr", self._cfg.USE_FR_FILTER, "checkbox"),
            ("空单FR阈值", "frsmin", self._cfg.SHORT_FR_MIN_THRESH, "entry"),
            ("多单FR阈值", "frlmax", self._cfg.LONG_FR_MAX_THRESH, "entry"),
        ])

        # === LSR 大户多空比过滤器 (右侧参数tab, 与左侧保持一致) ===
        self._param_group(self._params_container, "📈 大户多空比 LSR 过滤器", [
            ("LSR 总开关",   "ulr",  getattr(self._cfg, 'USE_LSR_FILTER', False),    "checkbox"),
            ("做多禁入阈值 (lsr < X → 禁多)",   "lsl",  getattr(self._cfg, 'LSR_LONG_SKIP_BELOW',  0.0),   "entry"),
            ("做空禁入阈值 (lsr > X → 禁空)",   "ssa",  getattr(self._cfg, 'LSR_SHORT_SKIP_ABOVE', 100.0),  "entry"),
            ("变化率窗口(小时, 0=关)",          "ldh",  getattr(self._cfg, 'LSR_DELTA_HOURS', 0),           "entry"),
            ("Δlsr 做多阈值 (Δ < X → 禁多)",   "ldls", getattr(self._cfg, 'LSR_DELTA_LONG_SKIP_BELOW', -100.0),   "entry"),
            ("Δlsr 做空阈值 (Δ > X → 禁空)",   "ldsa", getattr(self._cfg, 'LSR_DELTA_SHORT_SKIP_ABOVE', 100.0),   "entry"),
        ])
        lsr_card = tk.Frame(self._params_container, bg=CARD,
                            highlightbackground=BLUE, highlightthickness=1)
        lsr_card.pack(fill="x", padx=8, pady=(0, 10))
        tk.Label(lsr_card, bg=CARD, fg=BLUE, font=FONT_BOLD, anchor="w",
                 text="🔥 LSR 过滤器 - 最近180天实测最优").pack(fill="x", padx=10, pady=(8, 3))
        tk.Label(lsr_card, bg=CARD, fg=TEXT, justify="left", anchor="w",
                 text=("BTC 推荐: ulr=开, ssa=1.10, lsl=0, Δ关  → Ret -29.8% → +18.9% (+48.7%)\n"
                       "SOL 推荐: ulr=开, lsl=0.95, ssa=1.0, ldh=48, ldsa=0.05  → Ret -67.5% → -28.0% (+39.5%)\n"
                       "ETH 推荐: 关 (策略本身完美, 基线已 +58.7%)\n"
                       "数据源: Gate.io contract_stats  粒度: 1h  最远: 180 天"),
                 font=("Microsoft YaHei", 9)).pack(fill="x", padx=10, pady=(0, 6), anchor="w")
        tk.Label(lsr_card, bg=CARD, fg=GREEN, justify="left", anchor="w",
                 text="⚠ 核心原则: 禁止跟大户对着干! LSR>1.1 还去做空 = 送钱给大户",
                 font=("Microsoft YaHei", 9, "bold")).pack(fill="x", padx=10, pady=(0, 8), anchor="w")

    def _param_group(self, parent, title, params):
        header = tk.Label(parent, text=title, bg=BG, fg=BLUE, font=FONT_BOLD)
        header.pack(anchor="w", padx=8, pady=(12, 5))
        
        card = tk.Frame(parent, bg=CARD, highlightbackground=CARD2, highlightthickness=1)
        card.pack(fill="x", padx=8, pady=(0, 6))
        
        row = 0
        for lbl, key, dflt, ptype, opts in [(p[0], p[1], p[2], p[3], p[4] if len(p) > 4 else None) for p in params]:
            if ptype == "checkbox":
                var = tk.BooleanVar(value=dflt)
                cb = tk.Checkbutton(card, text=lbl, variable=var,
                                   bg=CARD, fg=TEXT, selectcolor=CARD2,
                                   activebackground=CARD, activeforeground=TEXT,
                                   font=FONT, bd=0, cursor="hand2")
                cb.grid(row=row, column=0, columnspan=2, sticky="w", padx=12, pady=4)
                self.v[key] = var
            elif ptype == "combobox":
                tk.Label(card, text=lbl, bg=CARD, fg=TEXT2, font=FONT).grid(row=row, column=0, sticky="e", padx=(12, 5), pady=4)
                combo = ttk.Combobox(card, values=opts, width=10, font=FONT)
                combo.set(dflt)
                combo.grid(row=row, column=1, sticky="w", padx=(0, 12), pady=4)
                self.v[key] = combo
            else:
                tk.Label(card, text=lbl, bg=CARD, fg=TEXT2, font=FONT).grid(row=row, column=0, sticky="e", padx=(12, 5), pady=4)
                entry = tk.Entry(card, bg=CARD2, fg=TEXT, font=FONT, width=12, bd=0)
                entry.insert(0, str(dflt))
                entry.grid(row=row, column=1, sticky="w", padx=(0, 12), pady=4)
                self.v[key] = entry
            row += 1

    def _gv(self, k, t=float):
        try:
            val = self._params.get(k, "")
            if isinstance(val, bool):
                return val
            elif isinstance(val, str):
                if val == "":
                    return self._get_default(k, t)
                v = t(val)
                if t == float:
                    v = round(v, 10)
                return v
            else:
                v = t(val)
                if t == float:
                    v = round(v, 10)
                return v
        except Exception as e:
            return self._get_default(k, t)
    
    def _get_default(self, k, t):
        defaults = {
            "lm": self._cfg.LONG_MULT, "sm": self._cfg.SHORT_MULT,
            "slm": self._cfg.SL_MULT, "tpm": self._cfg.TP_MULT,
            "rmin": self._cfg.R_MIN, "rmax": self._cfg.R_MAX,
            "dir": self._cfg.DIRECTION,
            "u_adx": self._cfg.USE_ADX, "adxt": self._cfg.ADX_THRESHOLD,
            "sadxt": self._cfg.SHORT_ADX_THRESHOLD, "adxw": self._cfg.ADX_WINDOW,
            "u_rsi": self._cfg.USE_RSI, "rsiw": self._cfg.RSI_WINDOW,
            "rsimi": self._cfg.RSI_MIN, "rsima": self._cfg.RSI_MAX,
            "u_srsi": self._cfg.USE_SHORT_RSI,
            "srsimi": self._cfg.SHORT_RSI_MIN, "srsima": self._cfg.SHORT_RSI_MAX,
            "u_ma": self._cfg.USE_MA, "mas": self._cfg.MA_SHORT,
            "mal": self._cfg.MA_LONG, "mar": self._cfg.MA_REGIME,
            "shtf": self._cfg.SHORT_USE_TREND_FILTER,
            "shdi": self._cfg.SHORT_REQUIRE_DI_BEAR,
            "shmr": self._cfg.SHORT_MAX_REBOUND,
            "shrw": self._cfg.SHORT_REBOUND_WINDOW,
            "sse": self._cfg.STRONG_SHORT_ENABLE,
            "ssadxt": self._cfg.STRONG_SHORT_ADX_THRESH,
            "ssm": self._cfg.STRONG_SHORT_MULT,
            "cse": self._cfg.CRASH_SHORT_ENABLE,
            "csdim": self._cfg.CRASH_SHORT_DI_MARGIN,
            "csmdd": self._cfg.CRASH_MIN_DRAWDOWN,
            "csmrc": self._cfg.CRASH_MAX_REBOUND_CLOSE,
            "csrsn": self._cfg.CRASH_SHORT_RSI_MIN,
            "csrsx": self._cfg.CRASH_SHORT_RSI_MAX,
            "csm": self._cfg.CRASH_SHORT_MULT,
            "cscd": self._cfg.CRASH_SHORT_COOLDOWN_DAYS,
            "ese": self._cfg.EARLY_SHORT_ENABLE,
            "esa": self._cfg.EARLY_SHORT_ADX_MIN,
            "esdim": self._cfg.EARLY_SHORT_DI_MARGIN,
            "esdd": self._cfg.EARLY_SHORT_MIN_DRAWDOWN,
            "esrbma": self._cfg.EARLY_SHORT_MAX_REBOUND,
            "esrsn": self._cfg.EARLY_SHORT_RSI_MIN,
            "esrsx": self._cfg.EARLY_SHORT_RSI_MAX,
            "esm": self._cfg.EARLY_SHORT_MULT,
            "escd": self._cfg.EARLY_SHORT_COOLDOWN_DAYS,
            "xce": self._cfg.EXTREME_CHASE_ENABLE,
            "xca": self._cfg.EXTREME_CHASE_ADX_MIN,
            "xcdim": self._cfg.EXTREME_CHASE_DI_MARGIN,
            "xcdd": self._cfg.EXTREME_CHASE_MIN_DRAWDOWN,
            "xcmr": self._cfg.EXTREME_CHASE_MAX_REBOUND,
            "xcrsn": self._cfg.EXTREME_CHASE_RSI_MIN,
            "xcrsx": self._cfg.EXTREME_CHASE_RSI_MAX,
            "xcm": self._cfg.EXTREME_CHASE_MULT,
            "xcsl": self._cfg.EXTREME_CHASE_SL_MULT,
            "ufr": self._cfg.USE_FR_FILTER,
            "frsmin": self._cfg.SHORT_FR_MIN_THRESH,
            "frlmax": self._cfg.LONG_FR_MAX_THRESH,
            "ute": self._cfg.TRAIL_ENABLE,
            "tedr": self._cfg.TRAIL_DIST_R,
            # ===== LSR 大户多空比过滤器 =====
            "ulr":  getattr(self._cfg, 'USE_LSR_FILTER', False),
            "lsl":  getattr(self._cfg, 'LSR_LONG_SKIP_BELOW',  0.0),
            "ssa":  getattr(self._cfg, 'LSR_SHORT_SKIP_ABOVE', 100.0),
            "ldh":  getattr(self._cfg, 'LSR_DELTA_HOURS', 0),
            "ldls": getattr(self._cfg, 'LSR_DELTA_LONG_SKIP_BELOW', -100.0),
            "ldsa": getattr(self._cfg, 'LSR_DELTA_SHORT_SKIP_ABOVE', 100.0),
            "cap": self._cfg.INITIAL_CAPITAL,
            "pp": self._cfg.POSITION_PCT * 100,
            "lev": self._cfg.LEVERAGE,
            "mf": self._cfg.MAKER_FEE,
            "tf": self._cfg.TAKER_FEE,
            # ===== PickupStrategy V4 参数 =====
            "p_cum_bars": _XAU_PICKUP_DEFAULT.CUM_N,
            "p_cum_thresh": _XAU_PICKUP_DEFAULT.CUM_THRESH,
            "p_cum_up_thresh": _XAU_PICKUP_DEFAULT.CUM_UP_THRESH,
            "p_direction": _XAU_PICKUP_DEFAULT.DIRECTION,
            "p_pyr_layers": _XAU_PICKUP_DEFAULT.PYRAMID_LAYERS,
            "p_pyr_step": _XAU_PICKUP_DEFAULT.PYRAMID_STEP,
            "p_dd_enable": _XAU_PICKUP_DEFAULT.DD_ENABLE,
            "p_hold": _XAU_PICKUP_DEFAULT.HOLD_BARS,
            "p_cooldown": _XAU_PICKUP_DEFAULT.COOLDOWN,
            "p_use_ma": _XAU_PICKUP_DEFAULT.USE_MA_FILTER,
            "p_ma_period": _XAU_PICKUP_DEFAULT.MA_PERIOD,
            "p_ma_below": _XAU_PICKUP_DEFAULT.MA_ENTRY_BELOW,
            "p_use_sl": _XAU_PICKUP_DEFAULT.USE_SL,
            "p_sl_pct": _XAU_PICKUP_DEFAULT.SL_PCT,
            "p_tp_pct": _XAU_PICKUP_DEFAULT.TP_PCT,
            "p_use_trail": _XAU_PICKUP_DEFAULT.USE_TRAIL,
            "p_trail_pct": _XAU_PICKUP_DEFAULT.TP_TRAIL_PCT,
            "p_sl_mult": _XAU_PICKUP_DEFAULT.SL_MULT,
        }
        if k in defaults:
            return t(defaults[k])
        return "" if t == str else (0 if t == float else 0)

    def _go(self):
        self.run_btn.config(state="disabled", text="回测中...")
        self._params = {}
        for k in self.v:
            w = self.v[k]
            try:
                if isinstance(w, tk.BooleanVar):
                    self._params[k] = w.get()
                elif isinstance(w, ttk.Combobox):
                    self._params[k] = w.get()
                else:
                    try:
                        self._params[k] = w.get()
                    except:
                        self._params[k] = ""
            except Exception:
                # widget可能已被销毁(切品种时),跳过
                self._params[k] = ""
        threading.Thread(target=self._run, daemon=True).start()

    def _ts(self, s, end=False):
        dt = datetime.strptime(s, "%Y-%m-%d")
        dt = dt.replace(hour=23 if end else 0, minute=59 if end else 0, tzinfo=BJ_TZ)
        return int(dt.timestamp())

    def _strat(self):
        c = self._cfg
        return VolatilityStrategy(
            long_mult=self._gv("lm"), short_mult=self._gv("sm"),
            direction=self._gv("dir", str),
            use_rsi=self._gv("u_rsi"), rsi_min=self._gv("rsimi"), rsi_max=self._gv("rsima"),
            rsi_window=self._gv("rsiw", int),
            rsi_use_4h=c.RSI_USE_4H,
            use_short_rsi=self._gv("u_srsi"),
            short_rsi_min=self._gv("srsimi"), short_rsi_max=self._gv("srsima"),
            short_adx_threshold=self._gv("sadxt"),
            r_min=self._gv("rmin"), r_max=self._gv("rmax"),
            use_adx=self._gv("u_adx"), adx_threshold=self._gv("adxt"),
            adx_window=self._gv("adxw", int),
            adx_min_threshold=c.ADX_MIN_THRESHOLD,
            adx_max=getattr(c, 'ADX_MAX', 999.0),
            use_ma=self._gv("u_ma"), ma_short=self._gv("mas", int),
            ma_long=self._gv("mal", int), ma_regime=self._gv("mar", int),
            ma_filter_only_in_trend=getattr(c, 'MA_FILTER_ONLY_IN_TREND', False),
            short_use_trend_filter=self._gv("shtf"),
            short_require_di_bear=self._gv("shdi"),
            short_max_rebound=self._gv("shmr"),
            short_min_rebound=c.SHORT_MIN_REBOUND,
            short_rebound_window=self._gv("shrw", int),
            crash_short_enable=self._gv("cse"),
            crash_short_di_margin=self._gv("csdim"),
            crash_min_drawdown=self._gv("csmdd"),
            crash_max_rebound_close=self._gv("csmrc"),
            crash_short_rsi_min=self._gv("csrsn"),
            crash_short_rsi_max=self._gv("csrsx"),
            crash_short_mult=self._gv("csm"),
            crash_short_r_max=self._gv("csrmax") if "csrmax" in self._params else c.CRASH_SHORT_R_MAX,
            crash_short_cooldown_days=self._gv("cscd", int),
            strong_short_enable=self._gv("sse"),
            strong_short_mult=self._gv("ssm"),
            strong_short_adx_thresh=self._gv("ssadxt"),
            early_short_enable=self._gv("ese"),
            early_short_adx_min=self._gv("esa"),
            early_short_di_margin=self._gv("esdim"),
            early_short_min_drawdown=self._gv("esdd"),
            early_short_min_rebound=self._cfg.EARLY_SHORT_MIN_REBOUND,
            early_short_max_rebound=self._gv("esrbma"),
            early_short_rebound_window=self._cfg.EARLY_SHORT_REBOUND_WINDOW,
            early_short_drawdown_window=self._cfg.EARLY_SHORT_DRAWDOWN_WINDOW,
            early_short_rsi_min=self._gv("esrsn"),
            early_short_rsi_max=self._gv("esrsx"),
            early_short_mult=self._gv("esm"),
            early_short_r_max=self._cfg.EARLY_SHORT_R_MAX,
            early_short_cooldown_days=self._gv("escd", int),
            extreme_chase_enable=self._gv("xce"),
            extreme_chase_adx_min=self._gv("xca"),
            extreme_chase_di_margin=self._gv("xcdim"),
            extreme_chase_min_drawdown=self._gv("xcdd"),
            extreme_chase_mult=self._gv("xcm"),
            extreme_chase_max_rebound=self._gv("xcmr"),
            extreme_chase_rebound_win=self._cfg.EXTREME_CHASE_REBOUND_WIN,
            extreme_chase_max_bounce=self._cfg.EXTREME_CHASE_MAX_BOUNCE,
            extreme_chase_rsi_min=self._gv("xcrsn"),
            extreme_chase_rsi_max=self._gv("xcrsx"),
            extreme_chase_r_max=self._cfg.EXTREME_CHASE_R_MAX,
            extreme_chase_sl_mult=self._gv("xcsl"),
            extreme_chase_cooldown_days=self._cfg.EXTREME_CHASE_COOLDOWN_DAYS,
            extreme_chase_rt_max_rebound=self._cfg.EXTREME_CHASE_RT_MAX_REBOUND,
            use_fr_filter=self._gv("ufr"),
            short_fr_min_thresh=self._gv("frsmin"),
            long_fr_max_thresh=self._gv("frlmax"),
            breakeven_cooldown_hours=c.BREAKEVEN_COOLDOWN_HOURS,
            ndi_max_for_long=getattr(c, 'NDI_MAX_FOR_LONG', 999.0),
            pdi_max_for_short=getattr(c, 'PDI_MAX_FOR_SHORT', 999.0),
            ma_slope_max=getattr(c, 'MA_SLOPE_MAX', 999.0),
            rsi_extreme_skip_long=getattr(c, 'RSI_EXTREME_SKIP_LONG', 999.0),
            rsi_extreme_skip_short=getattr(c, 'RSI_EXTREME_SKIP_SHORT', 0.0),
            range_ratio_max=getattr(c, 'RANGE_RATIO_MAX', 999.0),
            trend_align_window=getattr(c, 'TREND_ALIGN_WINDOW', 336),
            crash_extreme_fear_drop=getattr(c, 'CRASH_EXTREME_FEAR_DROP', 999.0),
            breakout_mode=getattr(c, 'BREAKOUT_MODE', False),
            use_pct_r=getattr(c, 'USE_PCT_R', False),
            pct_r_value=getattr(c, 'PCT_R_VALUE', 0.02),
            auto_breakout_bear=getattr(c, 'AUTO_BREAKOUT_BEAR', False),
            short_breakout_mult=getattr(c, 'SHORT_BREAKOUT_MULT', 0.30),
            bear_short_mult=getattr(c, 'BEAR_SHORT_MULT', 0.0),
            bear_r_min=getattr(c, 'BEAR_R_MIN', 0.0),
            bear_tp_mult=getattr(c, 'BEAR_TP_MULT', 0.0),
            bear_adx_threshold=getattr(c, 'BEAR_ADX_THRESHOLD', 0.0),
            bear_position_scale=getattr(c, 'BEAR_POSITION_SCALE', 1.0),
            # ===== LSR 大户多空比过滤器 =====
            use_lsr_filter=self._gv("ulr", bool),
            lsr_long_skip_below=self._gv("lsl"),
            lsr_short_skip_above=self._gv("ssa"),
            lsr_delta_hours=self._gv("ldh", int),
            lsr_delta_long_skip_below=self._gv("ldls"),
            lsr_delta_short_skip_above=self._gv("ldsa"),
        )

    def _eng(self):
        c = self._cfg
        return BacktestEngine(
            initial_capital=self._gv("cap"), leverage=self._gv("lev", int),
            position_pct=self._gv("pp")/100,
            sl_amount=c.SL_AMOUNT, sl_mult=self._gv("slm"), tp_mult=self._gv("tpm"),
            short_tp_mult=getattr(c, 'SHORT_TP_MULT', 0.0),
            sl_price_cap_pct=getattr(c, 'SL_PRICE_CAP_PCT', 1.0),
            breakeven_enable=c.BREAKEVEN_ENABLE,
            breakeven_trigger_r=c.BREAKEVEN_TRIGGER_R,
            breakeven_offset=c.BREAKEVEN_OFFSET,
            breakeven_cooldown_hours=c.BREAKEVEN_COOLDOWN_HOURS,
            maker_fee=self._gv("mf"), taker_fee=self._gv("tf"),
            slippage=0, contract_size=0.01, max_positions=1,
            trail_enable=self._gv("ute"), trail_dist_r=self._gv("tedr"),
            partial_close_enable=c.PARTIAL_CLOSE_ENABLE,
            partial_close_trigger_r=c.PARTIAL_CLOSE_TRIGGER_R,
            partial_close_pct=c.PARTIAL_CLOSE_PCT,
            dd_dynamic_position_enable=c.DD_DYNAMIC_POSITION_ENABLE,
            dd_dynamic_position_thresh=c.DD_DYNAMIC_POSITION_THRESH,
            dd_dynamic_position_min_scale=c.DD_DYNAMIC_POSITION_MIN_SCALE,
            ma_short=c.MA_SHORT, ma_long=c.MA_LONG,
            consecutive_sl_limit=c.CONSECUTIVE_SL_LIMIT,
            consecutive_sl_cooldown_hours=getattr(c, 'CONSECUTIVE_SL_COOLDOWN_HOURS', 0),
            dd_circuit_break_enable=getattr(c, 'DD_CIRCUIT_BREAK_ENABLE', False),
            dd_circuit_break_thresh=getattr(c, 'DD_CIRCUIT_BREAK_THRESH', 0.25),
            dd_circuit_break_cooldown_hours=getattr(c, 'DD_CIRCUIT_BREAK_COOLDOWN_HOURS', 24),
            entry_interval=getattr(c, 'ENTRY_INTERVAL', 14400),
        )

    def _one(self, s, e):
        # XAU 一律走 PickupStrategy (VolatilityStrategy 扫 45 组无一组过硬门槛)
        if self._current_symbol == "XAU":
            return self._one_xau_pickup(s, e)
        DataRepository.reset()
        symbol = SYMBOLS[self._current_symbol]["symbol"]
        repo = DataRepository(symbol=symbol)
        repo.load(s, e)
        eng = self._eng()
        strat = self._strat()
        m = eng.run(repo, strat, quiet=True)
        closes = [(b.timestamp, b.close) for b in repo.bins[1440] if s <= b.timestamp <= e+86400]
        return m, eng, closes

    def _one_xau_pickup(self, s, e):
        """黄金瀑布抄底策略 - 调用 PickupEngine 并适配现有 GUI 结构。

        需要统一返回 (metrics_dict, fake_engine, closes_list)
        fake_engine: 提供 .initial_capital, .equity_curve, .trades
        metrics: 含"策略名称/总收益率/交易笔数/盈利笔数/亏损笔数/胜率/..."
        trades: 需要有 .entry_time, .exit_time, .direction, .entry_price, .exit_price, .pnl, .reason
        """
        from types import SimpleNamespace
        from xau_usd.pickup_strategy import PickupConfig, PickupEngine

        pc = PickupConfig(
            # ---- 入场 V4 ----
            CUM_N=int(self._gv("p_cum_bars", int)),
            CUM_THRESH=float(self._gv("p_cum_thresh")),
            CUM_UP_THRESH=float(self._gv("p_cum_up_thresh")),
            DIRECTION=str(self._gv("p_direction", str)),
            HOLD_BARS=int(self._gv("p_hold", int)),
            COOLDOWN=int(self._gv("p_cooldown", int)),
            USE_MA_FILTER=bool(self._gv("p_use_ma", bool)),
            MA_PERIOD=int(self._gv("p_ma_period", int)),
            MA_ENTRY_BELOW=bool(self._gv("p_ma_below", bool)),
            # ---- 金字塔 V4 ----
            PYRAMID_LAYERS=int(self._gv("p_pyr_layers", int)),
            PYRAMID_STEP=float(self._gv("p_pyr_step")),
            # ---- 出场 V4 ----
            USE_SL=bool(self._gv("p_use_sl", bool)),
            SL_PCT=float(self._gv("p_sl_pct")),
            TP_PCT=float(self._gv("p_tp_pct")),
            USE_TRAIL=bool(self._gv("p_use_trail", bool)),
            TP_TRAIL_PCT=float(self._gv("p_trail_pct")),
            SL_MULT=float(self._gv("p_sl_mult")),
            # ---- DD 风控 V4 ----
            DD_ENABLE=bool(self._gv("p_dd_enable", bool)),
            # ---- 仓位 ----
            INITIAL_CAPITAL=float(self._gv("cap")),
            POSITION_PCT=self._gv("pp") / 100.0,
            LEVERAGE=int(self._gv("lev", int)),
        )

        pe = PickupEngine(pc)
        pe.load()

        # 转成 start_ts:datetime → end_ts:datetime
        start_dt = datetime.fromtimestamp(s, tz=BJ_TZ)
        end_dt = datetime.fromtimestamp(e, tz=BJ_TZ)
        m = pe.run(start_dt, end_dt)

        # closes (日级价格, 用于中间图)
        closes_4h = [(b[0], b[4]) for b in pe.bins if s <= b[0] <= e + 86400]

        trade_ecs = list(zip(m["equity_timestamps"], map(float, m["equity_curve"])))

        def _to_trade_list(trade_dicts):
            out = []
            for t in trade_dicts:
                et_dt = datetime.strptime(t["entry_date"], "%Y-%m-%d %H:%M").replace(tzinfo=BJ_TZ)
                xt_dt = datetime.strptime(t["exit_date"], "%Y-%m-%d %H:%M").replace(tzinfo=BJ_TZ)
                out.append(SimpleNamespace(
                    entry_time=int(et_dt.timestamp()),
                    exit_time=int(xt_dt.timestamp()),
                    direction=int(t["direction"]),
                    entry_price=float(t["entry_price"]),
                    exit_price=float(t["exit_price"]),
                    pnl=float(t["pnl"]),
                    funding_pnl=0.0,
                    reason=t["reason"],
                ))
            return out

        trades_list = _to_trade_list(m.get("trades", []))
        n_win = sum(1 for t in trades_list if t.pnl >= 0)
        n_loss = len(trades_list) - n_win
        # 止盈/止损/收盘平仓 统计
        tp_count = sum(1 for t in m.get("trades", []) if t["reason"] == "TP")
        sl_count = sum(1 for t in m.get("trades", []) if t["reason"] == "SL")
        close_count = sum(1 for t in m.get("trades", []) if t["reason"] in ("HOLD", "END"))

        metrics = {
            "策略名称": f"Pickup XAU CUM{pc.CUM_N}b/{pc.CUM_THRESH:.3f}% HOLD{pc.HOLD_BARS}b",
            "初始资金": pc.INITIAL_CAPITAL,
            "最终资金": float(m.get("total_return", 0) * pc.INITIAL_CAPITAL + pc.INITIAL_CAPITAL),
            "总收益率": m.get("total_return", 0) * 100,
            "交易笔数": m.get("n_trades", 0),
            "盈利笔数": n_win,
            "亏损笔数": n_loss,
            "胜率": m.get("win_rate", 0),
            "止损平仓": sl_count,
            "止盈平仓": tp_count,
            "收盘平仓": close_count,
            "毛盈亏": float(m.get("total_return", 0)) * pc.INITIAL_CAPITAL + m.get("total_fees", 0),
            "总手续费": m.get("total_fees", 0),
            "总盈亏": float(m.get("total_return", 0)) * pc.INITIAL_CAPITAL,
            "最大回撤": m.get("max_drawdown", 0) * 100,
            "夏普比率": m.get("sharpe", 0),
            "盈亏比": m.get("profit_factor", 0),
            "total_return": m.get("total_return", 0),
            "max_drawdown": m.get("max_drawdown", 0),
            "sharpe": m.get("sharpe", 0),
            "total_trades": m.get("n_trades", 0),
            "win_rate": m.get("win_rate", 0),
            "long_trades": sum(t.direction == 1 for t in trades_list),
            "short_trades": sum(t.direction == -1 for t in trades_list),
        }

        # Fake engine
        fe = SimpleNamespace(
            initial_capital=pc.INITIAL_CAPITAL,
            equity_curve=trade_ecs,
            trades=trades_list,
        )

        self.status_label.config(text=f"Pickup回测中: {len(trades_list)}笔")
        return metrics, fe, closes_4h

    def _one_xau_turtle(self, s, e):
        """黄金CTA趋势跟随策略 (实盘参考版: 不加仓 + 固定本金开仓)

        GUI参数约定:
          - 杠杆倍数 lev: 30~100 (推荐50)
          - 仓位比例 pp: 表示"总仓位 = 本金的多少倍" (推荐1.5~2.0)
            例: pp=1.8 → 不管杠杆多少，名义仓位=1.8×初始本金
                实际下单仓位比例 ppu = pp / lev
        """
        from xau_usd.turtle_strategy import run_xau_turtle, DEFAULT_PARAMS
        params = dict(DEFAULT_PARAMS)
        if self._params.get("lev"):
            params['leverage'] = int(self._gv("lev"))
        # GUI pp = 总仓位倍数 (100%=1x本金).  例: 填140 = 1.4x本金
        if self._params.get("pp"):
            params['total_pos_mult'] = self._gv("pp") / 100
        if self._params.get("cap"):
            params['initial_capital'] = self._gv("cap")
        return run_xau_turtle(s, e, params)

    def _run(self):
        try:
            sym_key = self._params.get("symbol")
            if sym_key == "BTC+ETH":
                self._is_portfolio = True
                self._portfolio_mode = "be_equal"
                return self._run_portfolio()
            elif sym_key == "BTC+ETH+SOL":
                self._is_portfolio = True
                self._portfolio_mode = "bes_equal"
                return self._run_portfolio()
            self._is_portfolio = False
            self._portfolio_mode = None
            self._current_symbol = sym_key
            self._cfg = get_config(self._current_symbol)
            self.root.title(f"波动率策略回测 - {SYMBOLS[self._current_symbol]['name']} ({self._current_symbol})")
            
            ts = self._ts(self._params["t_start"])
            te = self._ts(self._params["t_end"], True)
            self.m, self.engine, self._tc = self._one(ts, te)
            self.tr = self.engine.trades
            self.ec = self.engine.equity_curve
            if not self._params["full"]:
                vs = self._ts(self._params["v_start"])
                ve = self._ts(self._params["v_end"], True)
                self.vm, self.ve, self._vc = self._one(vs, ve)
                self.vtr = self.ve.trades
                self.vec = self.ve.equity_curve
            else:
                self.vm = {}
                self.vtr = []
                self.vec = []
                self.ve = None
                self._vc = []
            self.root.after(0, self._done)
        except Exception as e:
            import traceback
            print(traceback.format_exc())

    # ========== 组合回测 ==========

    @staticmethod
    def _combine_equity(curves, weights, initial_capital):
        engine_capital = 100_000
        sub_capitals = [initial_capital * w for w in weights]
        normalized = []
        for curve in curves:
            if not curve:
                normalized.append({})
                continue
            ts_returns = {}
            for ts, eq in curve:
                ts_returns[ts] = eq / engine_capital
            normalized.append(ts_returns)
        all_ts = set()
        for nr in normalized:
            all_ts.update(nr.keys())
        all_ts = sorted(all_ts)
        last_vals = [1.0] * len(normalized)
        combined = []
        for ts in all_ts:
            total = 0
            for i, nr in enumerate(normalized):
                if ts in nr:
                    last_vals[i] = nr[ts]
                total += last_vals[i] * sub_capitals[i]
            combined.append((ts, total))
        return combined

    @staticmethod
    def _calc_combo_metrics(curve, initial_capital):
        if not curve:
            return {}
        final = curve[-1][1]
        total_return = (final - initial_capital) / initial_capital
        peak = curve[0][1]
        max_dd = 0.0
        for _, eq in curve:
            peak = max(peak, eq)
            dd = (peak - eq) / peak if peak > 0 else 0
            max_dd = max(max_dd, dd)
        daily_equity = {}
        for ts, eq in curve:
            dt = datetime.fromtimestamp(ts, tz=BJ_TZ).date()
            daily_equity[dt] = eq
        dates = sorted(daily_equity.keys())
        sharpe = 0
        if len(dates) >= 2:
            daily_returns = []
            for i in range(1, len(dates)):
                prev = daily_equity[dates[i-1]]
                curr = daily_equity[dates[i]]
                if prev > 0:
                    daily_returns.append((curr - prev) / prev)
            if daily_returns:
                avg = sum(daily_returns) / len(daily_returns)
                std = math.sqrt(sum((r - avg)**2 for r in daily_returns) / len(daily_returns))
                sharpe = (avg / std) * math.sqrt(252) if std > 0 else 0
        return {
            "总收益率": f"{total_return * 100:.2f}%",
            "最终资金": round(final, 2),
            "初始资金": initial_capital,
            "最大回撤": f"{max_dd * 100:.2f}%",
            "夏普比率": round(sharpe, 2),
            "total_return": total_return,
            "max_drawdown": max_dd,
            "sharpe": sharpe,
            "total_trades": 0,
            "win_rate": 0,
            "long_trades": 0,
            "short_trades": 0,
            "策略名称": "组合(BTC+ETH)",
        }

    def _run_portfolio_one(self, sym_key, s, e, position_pct=None, leverage=None):
        """单个品种单段回测,使用各自配置,可选覆盖仓位/杠杆.
        position_pct: 0~1 的小数(如 0.01 表示 1%), 若给则覆盖 cfg.POSITION_PCT
        leverage: 若给则覆盖 cfg.LEVERAGE
        返回 (metrics, equity_curve, trades_list, closes)"""
        cfg = get_config(sym_key)
        ep = {p: getattr(cfg, p.upper()) for p in _EP if hasattr(cfg, p.upper())}
        ep.update({'slippage': 0, 'contract_size': 0.01, 'max_positions': 1})
        if position_pct is not None:
            ep['position_pct'] = float(position_pct)
        if leverage is not None:
            ep['leverage'] = float(leverage)
        sp = {p: getattr(cfg, p.upper()) for p in _SP if hasattr(cfg, p.upper())}
        DataRepository.reset()
        symbol = SYMBOLS[sym_key]["symbol"]
        repo = DataRepository(symbol=symbol)
        repo.load(s, e)
        eng = BacktestEngine(**ep)
        strat = VolatilityStrategy(**sp)
        m = eng.run(repo, strat, quiet=True)
        closes = [(b.timestamp, b.close) for b in repo.bins[1440] if s <= b.timestamp <= e+86400]
        return m, eng.equity_curve, list(eng.trades), closes

    def _run_portfolio(self):
        def _err(err):
            import traceback as tb
            tb.print_exc()
            try:
                msg = f"组合回测出错: {err}"
                self.root.after(0, lambda: self.run_btn.config(state="normal", text="▶ 开始回测") or
                                                 self.status_label.config(text=msg, fg="#ff4757"))
            except Exception:
                pass
        try:
            initial_capital = float(self._params.get("cap") or "100000")
            active_symbols = self._pf_symbols()
            n_assets = len(active_symbols)
            # --- 解析并归一化用户输入的权重 ---
            if self._portfolio_mode == "be_equal":
                # 双品种等权模式: 强制1:1
                weights = [1.0 / n_assets] * n_assets
            elif self._portfolio_mode == "bes_equal":
                # 三品种等权模式: BTC:ETH:SOL = 1:1:1
                weights = [1.0 / n_assets] * n_assets
            else:
                weight_keys = ["w_btc", "w_eth"]
                raw_weights = []
                for key in weight_keys:
                    try:
                        raw_weights.append(float(self._params.get(key) or "0"))
                    except Exception:
                        raw_weights.append(0.0)
                ws_sum = sum(raw_weights)
                if ws_sum <= 0:
                    # 回退到等权
                    weights = [1.0 / n_assets] * n_assets
                else:
                    weights = [w / ws_sum for w in raw_weights]
            self._last_weights = weights  # 用于描述区刷新

            # --- 仓位逻辑: pp = 仓位乘数 (1.0 = 原config仓位不缩放) ---
            base_positions = {}
            for sym_key in active_symbols:
                base_positions[sym_key] = float(get_config(sym_key).POSITION_PCT)
            base_total_pct = sum(base_positions[s] * weights[i] for i, s in enumerate(active_symbols))
            pp_str = self._params.get("pp") or "1.0"
            try:    scale_factor = float(pp_str)
            except: scale_factor = 1.0
            effective_positions = {s: base_positions[s] * scale_factor for s in active_symbols}
            actual_total_pct = sum(effective_positions[s] * weights[i] for i, s in enumerate(active_symbols))
            target_total_pct = actual_total_pct

            # 杠杆: 沿用各Config, 工具栏lev仅作展示
            lev_str = self._params.get("lev") or "200"
            try:    cur_lev = float(lev_str)
            except: cur_lev = 200.0

            ts = self._ts(self._params["t_start"])
            te = self._ts(self._params["t_end"], True)
            full = bool(self._params.get("full", False))

            def _status(s):
                try:
                    self.root.after(0, lambda x=s: self.status_label.config(text=x, fg=TEXT2))
                except Exception:
                    pass

            # 训练集
            _status("组合回测中: 训练集 1/2 ...")
            train_results = {}
            train_curves = []
            train_curves_map = {}
            train_trades_map = {}
            train_closes_all = {}
            for i, sym_key in enumerate(active_symbols):
                _status(f"组合回测中: 训练集 {sym_key} ({i+1}/{n_assets}) ...")
                m, curve, trades, closes = self._run_portfolio_one(
                    sym_key, ts, te, position_pct=effective_positions[sym_key])
                train_results[sym_key] = m
                train_curves.append(curve)
                train_curves_map[sym_key] = curve
                train_trades_map[sym_key] = trades
                train_closes_all[sym_key] = closes

            combo_t = self._combine_equity(train_curves, weights, initial_capital)
            combo_m_t = self._calc_combo_metrics(combo_t, initial_capital)

            self._portfolio_results["train"] = {
                "individual": train_results,
                "curves": train_curves_map,
                "trades": train_trades_map,
                "combo_curve": combo_t,
                "combo_metrics": combo_m_t,
                "closes": train_closes_all,
                "weights": weights,
                "initial_capital": initial_capital,
                "target_total_pct": target_total_pct,
                "actual_total_pct": actual_total_pct,
                "base_positions": base_positions,
                "effective_positions": effective_positions,
                "scale_factor": scale_factor,
                "leverage": cur_lev,
            }

            # 验证集
            self._portfolio_results["val"] = None
            if not full:
                vs = self._ts(self._params["v_start"])
                ve = self._ts(self._params["v_end"], True)
                val_results = {}
                val_curves = []
                val_curves_map = {}
                val_trades_map = {}
                val_closes_all = {}
                for i, sym_key in enumerate(active_symbols):
                    _status(f"组合回测中: 验证集 {sym_key} ({i+1}/{n_assets}) ...")
                    m, curve, trades, closes = self._run_portfolio_one(
                        sym_key, vs, ve, position_pct=effective_positions[sym_key])
                    val_results[sym_key] = m
                    val_curves.append(curve)
                    val_curves_map[sym_key] = curve
                    val_trades_map[sym_key] = trades
                    val_closes_all[sym_key] = closes
                combo_v = self._combine_equity(val_curves, weights, initial_capital)
                combo_m_v = self._calc_combo_metrics(combo_v, initial_capital)
                self._portfolio_results["val"] = {
                    "individual": val_results,
                    "curves": val_curves_map,
                    "trades": val_trades_map,
                    "combo_curve": combo_v,
                    "combo_metrics": combo_m_v,
                    "closes": val_closes_all,
                    "weights": weights,
                    "initial_capital": initial_capital,
                    "target_total_pct": target_total_pct,
                    "actual_total_pct": actual_total_pct,
                    "base_positions": base_positions,
                    "effective_positions": effective_positions,
                    "scale_factor": scale_factor,
                    "leverage": cur_lev,
                }

            self.root.after(0, self._done_portfolio)
        except Exception as e:
            _err(e)

    def _done_portfolio(self):
        try:
            self._draw_portfolio()
            self._m_show_portfolio(self.tr_m, "train")
            self._m_show_portfolio(self.va_m, "val")
            self._fill_trades_portfolio()
            pr_t = self._portfolio_results.get("train")
            combo_m = pr_t["combo_metrics"] if pr_t else {}
            tr_val = combo_m.get("total_return", 0) * 100 if combo_m else 0
            dd_val = combo_m.get("max_drawdown", 0) * 100 if combo_m else 0
            sh_val = combo_m.get("sharpe", 0) if combo_m else 0
            active_syms = self._pf_symbols(pr_t)
            n_total = sum(pr_t["individual"][s].get("total_trades", 0) for s in active_syms) if pr_t else 0
            self.status_label.config(
                text=f"组合完成: 训练Tr={tr_val:.1f}% DD={dd_val:.2f}% Sharpe={sh_val:.2f} 共{n_total}笔",
                fg="#00ff88")
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.status_label.config(text=f"组合UI渲染出错: {e}", fg="#ff4757")
        finally:
            try:
                self.run_btn.config(state="normal", text="▶ 开始回测")
            except Exception:
                pass

    def _aggregate_portfolio_metrics(self, pr):
        """汇总交易指标 + 组合equity算出的收益/回撤/Sharpe, 合成完整18项。"""
        individual = pr["individual"]
        trades_map = pr["trades"]
        weights = pr["weights"]
        initial_capital = pr["initial_capital"]
        engine_capital = 100_000

        active_syms = self._pf_symbols(pr)
        weight_idx = {s: i for i, s in enumerate(active_syms)}

        n = wt = ls = sl_count = tp_count = c_count = 0
        gross = fee = 0.0
        win_amt = 0.0
        loss_amt = 0.0
        for sym_key in active_syms:
            i = weight_idx[sym_key]
            scale = (initial_capital * weights[i]) / engine_capital
            m = individual[sym_key]
            n   += int(m.get("total_trades", 0) or 0)
            wt  += int(m.get("盈利笔数", 0) or 0)
            ls  += int(m.get("long_trades", 0) or m.get("做多笔数", 0) or 0)
            sl_count += int(m.get("止损平仓", 0) or 0)
            tp_count += int(m.get("止盈平仓", 0) or 0)
            c_count  += int(m.get("收盘平仓", 0) or 0)
            gross += (float(m.get("毛盈亏", 0) or 0)) * scale
            fee   += (float(m.get("总手续费", 0) or 0)) * scale

            # 按交易级统计 win_amt / loss_amt, 再按scale缩放
            for t in trades_map.get(sym_key, []):
                pnl = (t.pnl + getattr(t, 'funding_pnl', 0)) * scale
                if pnl >= 0:
                    win_amt += pnl
                else:
                    loss_amt += pnl

        combo_m = pr["combo_metrics"]
        final_capital = combo_m.get("final_capital") or (initial_capital * (1 + combo_m.get("total_return", 0)))
        total_pnl = final_capital - initial_capital
        wr_pct = (wt / n * 100) if n > 0 else 0
        pf_ratio = (win_amt / abs(loss_amt)) if (loss_amt != 0 and loss_amt < 0) else (0 if win_amt == 0 else 0)

        strategy_name, _ = self._pf_title_parts(pr, weights)
        return {
            "策略名称": strategy_name,
            "初始资金": initial_capital,
            "最终资金": final_capital,
            "总收益率": combo_m.get("total_return", 0) * 100,
            "交易笔数": n,
            "盈利笔数": wt,
            "亏损笔数": max(n - wt, 0),
            "胜率": wr_pct,
            "止损平仓": sl_count,
            "止盈平仓": tp_count,
            "收盘平仓": c_count,
            "毛盈亏": gross,
            "总手续费": fee,
            "总盈亏": total_pnl,
            "最大回撤": combo_m.get("max_drawdown", 0) * 100,
            "夏普比率": combo_m.get("sharpe", 0),
            "盈亏比": pf_ratio,
            "__多单笔数__": ls,
        }

    def _m_show_portfolio(self, w, period):
        w.delete("1.0", tk.END)
        pr = self._portfolio_results.get(period)
        if not pr:
            w.insert(tk.END, "全量模式")
            return
        m = self._aggregate_portfolio_metrics(pr)
        # 同 _m_show 一致的输出格式 (18 项)
        order = ["策略名称", "初始资金", "最终资金", "总收益率",
                 "交易笔数", "盈利笔数", "亏损笔数", "胜率",
                 "止损平仓", "止盈平仓", "收盘平仓",
                 "毛盈亏", "总手续费", "总盈亏",
                 "最大回撤", "夏普比率", "盈亏比"]
        lines = []
        for k in order:
            if k in m:
                v = m[k]
                if isinstance(v, float):
                    if k in ["夏普比率", "盈亏比"]:
                        lines.append(f"{k:<8s}  {v:>13.2f}")
                    elif k in ["总收益率", "胜率", "最大回撤"]:
                        lines.append(f"{k:<8s}  {v:>12.2f}%")
                    else:
                        lines.append(f"{k:<8s}  {v:>15,.2f}")
                else:
                    lines.append(f"{k:<8s}  {str(v):>15s}")

        # 底部追加双品种分项对比 —— 用等宽字体 tag 保证列对齐
        w.insert(tk.END, "\n".join(lines))
        w.insert(tk.END, "\n\n")
        w.tag_configure("tbl", font=("Consolas", 12), foreground="#e2e8f0")
        w.tag_configure("tbl-head", font=("Consolas", 12, "bold"), foreground="#5eead4")

        sep = "+" + "-" * 8 + "+" + "-" * 11 + "+" + "-" * 11 + "+" + "-" * 8 + "+" + "-" * 7 + "+" + "-" * 8 + "+"
        fmt = "| {:<6s} | {:>9s} | {:>9s} | {:>6s} | {:>5s} | {:>6s} |"
        row_fmt = "| {:<3s}{:>3.0f}% | {:>7.2f}% | {:>7.2f}% | {:>5.2f} | {:>5d} | {:>5.1f}% |"

        w.insert(tk.END, sep + "\n", "tbl")
        w.insert(tk.END, fmt.format("品种", "收益", "回撤", "Sharpe", "交易", "胜率") + "\n", "tbl-head")
        w.insert(tk.END, sep + "\n", "tbl")
        weights = pr["weights"]
        active_syms = self._pf_symbols(pr)
        weight_idx = {s: i for i, s in enumerate(active_syms)}
        for sym_key in active_syms:
            i = weight_idx[sym_key]
            sm = pr["individual"][sym_key]
            tr = float(sm.get("total_return", 0) or 0) * 100
            dd = float(sm.get("max_drawdown", 0) or 0) * 100
            sh = float(sm.get("sharpe", 0) or 0)
            tn = int(sm.get("total_trades", 0) or 0)
            wt = (float(sm.get("盈利笔数", 0) or 0) / tn * 100) if tn > 0 else 0
            wt_pct = weights[i] * 100
            w.insert(tk.END, row_fmt.format(sym_key, wt_pct, tr, dd, sh, tn, wt) + "\n", "tbl")
        w.insert(tk.END, sep, "tbl")

        # 仓位/杠杆明细
        ep = pr.get("effective_positions")
        bp = pr.get("base_positions")
        sf = pr.get("scale_factor")
        act = pr.get("actual_total_pct")
        tgt = pr.get("target_total_pct")
        lev = pr.get("leverage")
        w.insert(tk.END, "\n", "tbl")
        if ep and bp:
            wts = pr.get("weights") or []
            active = self._pf_symbols(pr)
            w_dict = dict(zip(active, wts)) if len(wts) == len(active) else {s: 1/len(active) for s in active}
            active = self._pf_symbols(pr)
            w.insert(tk.END, f"[基准仓位]  ", "tbl-head")
            parts = [f"{s} {bp[s]*100:.3f}% × {w_dict[s]*100:.0f}%" for s in active]
            base_total = sum(bp[s] * w_dict[s] for s in active) * 100
            w.insert(tk.END, " + ".join(parts) + f" ≈ 合计 {base_total:.2f}%\n", "tbl")
            w.insert(tk.END, f"[总乘数]    ", "tbl-head")
            direction = f"(放大+{((sf-1)*100):.1f}%仓位" if sf>1 else (f"(缩小{((1-sf)*100):.1f}%仓位" if sf<1 else "(原参数不缩放")
            w.insert(tk.END, f"工具栏pp = {sf:.2f}x {direction})\n", "tbl")
            w.insert(tk.END, f"[实际仓位]  ", "tbl-head")
            w.insert(tk.END, " + ".join([f"{s} {ep[s]*100:.4f}% × {w_dict[s]*100:.0f}%" for s in active]) + f" = 合计 {sum(ep[s] * w_dict[s] for s in active)*100:.4f}%\n", "tbl")
        w.insert(tk.END, f"[杠  杆]    ", "tbl-head")
        w.insert(tk.END, f"BTC/ETH 均 {lev:.0f}x (沿用各Config, 200x)", "tbl")

    def _setup_tree_columns(self, cols, single=True):
        """根据模式切换Tree的列定义. single=False 时是组合模式(多一个"品种"列)"""
        for col in self.tree["columns"]:
            self.tree.heading(col, text="")
        self.tree["columns"] = cols
        for col in cols:
            self.tree.heading(col, text=col)
        if single:
            self.tree.column("入场时间", width=160, anchor="w")
            self.tree.column("出场时间", width=160, anchor="w")
            self.tree.column("方向", width=60, anchor="center")
            self.tree.column("入场价", width=100, anchor="e")
            self.tree.column("出场价", width=100, anchor="e")
            self.tree.column("盈亏", width=120, anchor="e")
            self.tree.column("原因", width=130, anchor="w")
        else:
            self.tree.column("品种", width=70, anchor="center")
            self.tree.column("入场时间", width=150, anchor="w")
            self.tree.column("出场时间", width=150, anchor="w")
            self.tree.column("方向", width=50, anchor="center")
            self.tree.column("入场价", width=90, anchor="e")
            self.tree.column("出场价", width=90, anchor="e")
            self.tree.column("盈亏", width=110, anchor="e")
            self.tree.column("原因", width=130, anchor="w")
        self._current_tree_cols = "single" if single else "portfolio"

    def _switch_tree_mode(self, single: bool):
        if self._current_tree_cols == ("single" if single else "portfolio"):
            return
        for item in self.tree.get_children():
            self.tree.delete(item)
        cols = self._tree_single_cols if single else self._tree_portfolio_cols
        self._setup_tree_columns(cols, single=single)

    def _fill_trades_portfolio(self):
        self._switch_tree_mode(single=False)
        self.tree.tag_configure('profit', foreground='#00ff88')
        self.tree.tag_configure('loss', foreground='#ff4757')
        self.tree.tag_configure('val_profit', foreground='#7fffd4')
        self.tree.tag_configure('val_loss', foreground='#ff8c8c')
        self.tree.tag_configure('sep', foreground=YELLOW, background=CARD2)
        pr = self._portfolio_results.get("train")
        if not pr:
            return
        weights = pr["weights"]
        initial_capital = pr["initial_capital"]
        engine_capital = 100_000
        active_syms = self._pf_symbols(pr)
        weight_idx = {s: i for i, s in enumerate(active_syms)}

        # 训练集交易
        all_trades = []
        for sym_key in active_syms:
            i = weight_idx[sym_key]
            scale = (initial_capital * weights[i]) / engine_capital
            for t in pr["trades"].get(sym_key, []):
                pnl = (t.pnl + getattr(t, 'funding_pnl', 0)) * scale
                all_trades.append((t.entry_time, sym_key, t, pnl))
        all_trades.sort(key=lambda x: x[0])

        # 验证集交易
        pr_v = self._portfolio_results.get("val")
        all_val_trades = []
        if pr_v:
            v_weights = pr_v["weights"]
            v_initial = pr_v["initial_capital"]
            v_active = self._pf_symbols(pr_v)
            v_idx = {s: i for i, s in enumerate(v_active)}
            for sym_key in v_active:
                i = v_idx[sym_key]
                scale = (v_initial * v_weights[i]) / engine_capital
                for t in pr_v["trades"].get(sym_key, []):
                    pnl = (t.pnl + getattr(t, 'funding_pnl', 0)) * scale
                    all_val_trades.append((t.entry_time, sym_key, t, pnl))
            all_val_trades.sort(key=lambda x: x[0])

        n_tr = len(all_trades)
        n_val = len(all_val_trades)
        if self._pf_is_triple(pr):
            w_b, w_e, w_s = weights[0]*100, weights[1]*100, weights[2]*100
            title = f"交易记录(训练集 {n_tr}笔 + 验证集 {n_val}笔) | BTC+ETH+SOL 三品种（BTC {w_b:.0f}% + ETH {w_e:.0f}% + SOL {w_s:.0f}%）"
        else:
            w_b, w_e = weights[0]*100, weights[1]*100
            title = f"交易记录(训练集 {n_tr}笔 + 验证集 {n_val}笔) | BTC+ETH 双品种 1:1（BTC {w_b:.0f}% + ETH {w_e:.0f}%）"
        self._trades_title_lbl.config(text=title)

        # 训练集
        for _, sym_key, t, pnl in all_trades:
            et = datetime.fromtimestamp(t.entry_time, BJ_TZ).strftime("%Y/%m/%d %H:%M")
            xt = datetime.fromtimestamp(t.exit_time, BJ_TZ).strftime("%Y/%m/%d %H:%M")
            d = "多" if t.direction == 1 else "空"
            row = [sym_key, et, xt, d, f"{t.entry_price:.2f}", f"{t.exit_price:.2f}",
                   f"{pnl:+,.2f}", t.reason]
            tag = 'profit' if pnl >= 0 else 'loss'
            self.tree.insert("", tk.END, values=row, tags=(tag,))
        # 分隔行 + 验证集
        if all_val_trades:
            sep_row = [""] * len(self._tree_portfolio_cols)
            sep_row[1] = f"──── 验证集 ({n_val}笔) ────"
            self.tree.insert("", tk.END, values=sep_row, tags=('sep',))
            for _, sym_key, t, pnl in all_val_trades:
                et = datetime.fromtimestamp(t.entry_time, BJ_TZ).strftime("%Y/%m/%d %H:%M")
                xt = datetime.fromtimestamp(t.exit_time, BJ_TZ).strftime("%Y/%m/%d %H:%M")
                d = "多" if t.direction == 1 else "空"
                row = [sym_key, et, xt, d, f"{t.entry_price:.2f}", f"{t.exit_price:.2f}",
                       f"{pnl:+,.2f}", t.reason]
                tag = 'val_profit' if pnl >= 0 else 'val_loss'
                self.tree.insert("", tk.END, values=row, tags=(tag,))

    def _draw_portfolio(self):
        for ax in (self.a1, self.a2, self.a3):
            ax.clear()
            ax.set_facecolor(CHART_BG)
            ax.tick_params(colors=CHART_TEXT3, labelsize=11)
            ax.grid(True, alpha=0.08, color=CHART_BORDER, lw=0.5)
            for sp in ax.spines.values():
                sp.set_color(CHART_BORDER)

        pr_t = self._portfolio_results.get("train")
        if not pr_t or not pr_t["combo_curve"]:
            self.canvas.draw()
            return

        # a1: 组合权益曲线 + 各品种曲线
        combo_t = pr_t["combo_curve"]
        ct = [datetime.fromtimestamp(ts, BJ_TZ) for ts, _ in combo_t]
        cv = [v for _, v in combo_t]
        if self._pf_is_dual(pr_t):
            combo_color = COMBO_COLOR
        else:
            combo_color = COMBO_COLOR
        self.a1.plot(ct, cv, lw=2.5, color=combo_color, label="组合", alpha=0.95, zorder=5)

        # 各品种单独曲线（每个品种归一化到自己的权重子资金）
        initial_capital = float(self._params.get("cap", "100000"))
        engine_capital = 100_000
        weights = pr_t["weights"]
        active_syms = self._pf_symbols(pr_t)
        weight_idx = {s: i for i, s in enumerate(active_syms)}
        for sym_key in active_syms:
            curve_data = pr_t.get("curves", {}).get(sym_key, [])
            if curve_data:
                sub_cap = initial_capital * weights[weight_idx[sym_key]]
                tt = [datetime.fromtimestamp(ts, BJ_TZ) for ts, _ in curve_data]
                tv = [eq / engine_capital * sub_cap for _, eq in curve_data]
                self.a1.plot(tt, tv, lw=1.0, color=PORTFOLIO_COLORS[sym_key], label=sym_key, alpha=0.5)

        self.a1.axhline(initial_capital, color=CHART_TEXT3, ls="--", lw=0.8, alpha=0.5)
        self.a1.set_ylabel("权益 (USDT)", color=CHART_TEXT2, fontsize=12)
        if self._pf_is_triple(pr_t):
            self.a1.set_title("[BTC+ETH+SOL 三品种 1:1:1 合计1%仓位] 权益曲线", color=CHART_TEXT, fontsize=14, loc="left", fontweight="bold")
        else:
            self.a1.set_title("[BTC+ETH 双品种 1:1] 权益曲线", color=CHART_TEXT, fontsize=14, loc="left", fontweight="bold")
        self.a1.legend(loc="upper left", fontsize=10, framealpha=0.15, facecolor=CHART_BG, edgecolor=CHART_BORDER, labelcolor=CHART_TEXT)
        self.a1.tick_params(labelbottom=False)

        # a2: 各品种价格(归一化)
        for sym_key in active_syms:
            closes = pr_t["closes"].get(sym_key, [])
            if closes:
                prices = [c for _, c in closes]
                if prices:
                    base = prices[0]
                    normalized = [p / base * 100 for p in prices]
                    times = [datetime.fromtimestamp(t, BJ_TZ) for t, _ in closes]
                    self.a2.plot(times, normalized, lw=1.2, color=PORTFOLIO_COLORS[sym_key], label=sym_key, alpha=0.8)
        self.a2.set_ylabel("归一化价格", color=CHART_TEXT2, fontsize=12)
        self.a2.legend(loc="upper left", fontsize=10, framealpha=0.15, facecolor=CHART_BG, edgecolor=CHART_BORDER, labelcolor=CHART_TEXT)
        self.a2.tick_params(labelbottom=False)

        # a3: 组合回撤
        pk = combo_t[0][1]
        dd = []
        for _, v in combo_t:
            pk = max(pk, v)
            dd.append((v - pk) / pk * 100 if pk else 0)
        self.a3.fill_between(ct, dd, 0, color=combo_color, alpha=0.25)
        self.a3.plot(ct, dd, lw=1.5, color=combo_color, alpha=0.85)

        # 验证集
        pr_v = self._portfolio_results.get("val")
        if pr_v and pr_v["combo_curve"]:
            combo_v = pr_v["combo_curve"]
            vt = [datetime.fromtimestamp(ts, BJ_TZ) for ts, _ in combo_v]
            vv = [v for _, v in combo_v]
            self.a1.plot(vt, vv, lw=2.0, color=YELLOW, label="组合(验证)", alpha=0.85)
            self.a1.legend(loc="upper left", fontsize=10, framealpha=0.15, facecolor=CHART_BG, edgecolor=CHART_BORDER, labelcolor=CHART_TEXT)

            vpk = combo_v[0][1]
            vdd = []
            for _, v in combo_v:
                vpk = max(vpk, v)
                vdd.append((v - vpk) / vpk * 100 if vpk else 0)
            self.a3.fill_between(vt, vdd, 0, color=YELLOW, alpha=0.15)
            self.a3.plot(vt, vdd, lw=1.2, color=YELLOW, alpha=0.85)

        self.a3.set_ylabel("回撤 (%)", color=CHART_TEXT2, fontsize=12)
        self.a3.set_xlabel("时间", color=CHART_TEXT2, fontsize=12)
        self.a3.xaxis.set_major_formatter(mdates.DateFormatter("%Y/%m"))
        self.a3.legend(["训练集", "验证集"], loc="upper left", fontsize=10, framealpha=0.15, facecolor=CHART_BG, edgecolor=CHART_BORDER, labelcolor=CHART_TEXT)
        self.fig.subplots_adjust(hspace=0.08, left=0.07, right=0.98, top=0.95, bottom=0.08)
        self.canvas.draw()

    def _done(self):
        self._draw()
        self._m_show(self.tr_m, self.m)
        self._m_show(self.va_m, self.vm)
        self._fill_trades()
        self.run_btn.config(state="normal", text="▶ 开始回测")
        self.status_label.config(text=f"完成: {len(self.tr)}笔" + (f" | 验证 {len(self.vtr)}笔" if self.vtr else ""))

    def _draw(self):
        for ax in (self.a1, self.a2, self.a3):
            ax.clear()
            ax.set_facecolor(CHART_BG)
            ax.tick_params(colors=CHART_TEXT3, labelsize=11)
            ax.grid(True, alpha=0.08, color=CHART_BORDER, lw=0.5)
            for sp in ax.spines.values():
                sp.set_color(CHART_BORDER)
        
        if not self.ec:
            self.canvas.draw()
            return
        
        tt = [datetime.fromtimestamp(ts, BJ_TZ) for ts, _ in self.ec]
        tv = [v for _, v in self.ec]
        self.a1.plot(tt, tv, lw=2.0, color=BLUE, label="训练集", alpha=0.9)
        self.a1.axhline(self.engine.initial_capital, color=CHART_TEXT3, ls="--", lw=0.8, alpha=0.5)
        
        if self.vec:
            vt = [datetime.fromtimestamp(ts, BJ_TZ) for ts, _ in self.vec]
            vv = [v for _, v in self.vec]
            self.a1.plot(vt, vv, lw=2.0, color=YELLOW, label="验证集", alpha=0.9)
        
        self.a1.set_ylabel("权益 (USDT)", color=CHART_TEXT2, fontsize=12)
        self.a1.set_title(f"[{self._current_symbol}] 策略权益曲线", color=CHART_TEXT, fontsize=14, loc="left", fontweight="bold")
        self.a1.legend(loc="upper left", fontsize=11, framealpha=0.15, facecolor=CHART_BG, edgecolor=CHART_BORDER, labelcolor=CHART_TEXT)
        self.a1.tick_params(labelbottom=False)

        if self._tc:
            self.a2.plot([datetime.fromtimestamp(t, BJ_TZ) for t, _ in self._tc],
                         [c for _, c in self._tc], lw=1.5, color=BLUE, label=f"{self._current_symbol} (训练)", alpha=0.85)
        if self._vc:
            self.a2.plot([datetime.fromtimestamp(t, BJ_TZ) for t, _ in self._vc],
                         [c for _, c in self._vc], lw=1.5, color=YELLOW, label=f"{self._current_symbol} (验证)", alpha=0.85)
        self.a2.set_ylabel(f"{self._current_symbol} 价格 (USDT)", color=CHART_TEXT2, fontsize=12)
        self.a2.legend(loc="upper left", fontsize=10, framealpha=0.15, facecolor=CHART_BG, edgecolor=CHART_BORDER, labelcolor=CHART_TEXT)
        self.a2.tick_params(labelbottom=False)

        pk = self.ec[0][1]
        dd = []
        for _, v in self.ec:
            pk = max(pk, v)
            dd.append((v-pk)/pk*100 if pk else 0)
        self.a3.fill_between(tt, dd, 0, color=BLUE, alpha=0.25)
        self.a3.plot(tt, dd, lw=1.2, color=BLUE, alpha=0.85)
        
        if self.vec:
            vpk = self.vec[0][1]
            vdd = []
            for _, v in self.vec:
                vpk = max(vpk, v)
                vdd.append((v-vpk)/vpk*100 if vpk else 0)
            self.a3.fill_between(vt, vdd, 0, color=YELLOW, alpha=0.2)
            self.a3.plot(vt, vdd, lw=1.2, color=YELLOW, alpha=0.85)
        
        self.a3.set_ylabel("最大回撤 (%)", color=CHART_TEXT2, fontsize=12)
        self.a3.set_xlabel("时间", color=CHART_TEXT2, fontsize=12)
        self.a3.xaxis.set_major_formatter(mdates.DateFormatter("%Y/%m"))
        self.a3.legend(["训练集", "验证集"], loc="upper left", fontsize=10, framealpha=0.15, facecolor=CHART_BG, edgecolor=CHART_BORDER, labelcolor=CHART_TEXT)
        self.fig.subplots_adjust(hspace=0.08, left=0.07, right=0.98, top=0.95, bottom=0.08)
        self.canvas.draw()

    def _m_show(self, w, m):
        w.delete("1.0", tk.END)
        if not m:
            w.insert(tk.END, "全量模式")
            return
        order = ["策略名称", "初始资金", "最终资金", "总收益率",
                 "交易笔数", "盈利笔数", "亏损笔数", "胜率",
                 "止损平仓", "止盈平仓", "收盘平仓",
                 "毛盈亏", "总手续费", "总盈亏",
                 "最大回撤", "夏普比率", "盈亏比"]
        lines = []
        for k in order:
            if k in m:
                v = m[k]
                if isinstance(v, float):
                    if k in ["夏普比率", "盈亏比"]:
                        lines.append(f"{k:<8s}  {v:>13.2f}")
                    elif "率" in k or k in ["胜率"]:
                        lines.append(f"{k:<8s}  {v:>13.2f}%")
                    else:
                        lines.append(f"{k:<8s}  {v:>15,.2f}")
                else:
                    lines.append(f"{k:<8s}  {str(v):>15s}")
        w.insert(tk.END, "\n".join(lines))

    def _fill_trades(self):
        self._switch_tree_mode(single=True)
        n_tr = len(self.tr)
        n_val = len(self.vtr)
        self._trades_title_lbl.config(
            text=f"交易记录(训练集 {n_tr}笔 + 验证集 {n_val}笔) | {self._current_symbol}")
        self.tree.tag_configure('profit', foreground='#00ff88')
        self.tree.tag_configure('loss', foreground='#ff4757')
        self.tree.tag_configure('val_profit', foreground='#7fffd4')
        self.tree.tag_configure('val_loss', foreground='#ff8c8c')
        self.tree.tag_configure('sep', foreground=YELLOW, background=CARD2)
        # 训练集
        for t in self.tr:
            et = datetime.fromtimestamp(t.entry_time, BJ_TZ).strftime("%Y/%m/%d %H:%M")
            xt = datetime.fromtimestamp(t.exit_time, BJ_TZ).strftime("%Y/%m/%d %H:%M")
            d = "多" if t.direction == 1 else "空"
            pnl = t.pnl + getattr(t, 'funding_pnl', 0)
            items = [et, xt, d, f"{t.entry_price:.2f}", f"{t.exit_price:.2f}", f"{pnl:+,.2f}", t.reason]
            tag = 'profit' if pnl >= 0 else 'loss'
            self.tree.insert("", tk.END, values=items, tags=(tag,))
        # 分隔行 + 验证集
        if self.vtr:
            sep_row = [""] * len(self._tree_single_cols)
            sep_row[0] = f"──── 验证集 ({n_val}笔) ────"
            self.tree.insert("", tk.END, values=sep_row, tags=('sep',))
            for t in self.vtr:
                et = datetime.fromtimestamp(t.entry_time, BJ_TZ).strftime("%Y/%m/%d %H:%M")
                xt = datetime.fromtimestamp(t.exit_time, BJ_TZ).strftime("%Y/%m/%d %H:%M")
                d = "多" if t.direction == 1 else "空"
                pnl = t.pnl + getattr(t, 'funding_pnl', 0)
                items = [et, xt, d, f"{t.entry_price:.2f}", f"{t.exit_price:.2f}", f"{pnl:+,.2f}", t.reason]
                tag = 'val_profit' if pnl >= 0 else 'val_loss'
                self.tree.insert("", tk.END, values=items, tags=(tag,))

if __name__ == "__main__":
    root = tk.Tk()
    app = BacktestGUI(root)
    root.mainloop()

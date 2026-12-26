"""
Walk-Forward 参数对比调试
之前 FastRunner 硬编码参数 vs 现在 Config 完整参数
"""
import sys, os, inspect
sys.path.insert(0, 'd:/quant/scripts')
sys.path.insert(0, 'd:/quant/src')
from datetime import datetime, timezone, timedelta
from core.backtest import BacktestEngine, VolatilityStrategy, DataRepository
from btc_usdt.strategy_config import BTC_USDTConfig
from eth_usdt.strategy_config import ETH_USDTConfig
from sol_usdt.strategy_config import SOL_USDTConfig

BJ_TZ = timezone(timedelta(hours=8))
def ts(y, m, d, h=0, mi=0):
    return int(datetime(y, m, d, h, mi, tzinfo=BJ_TZ).timestamp())

_EP = set(inspect.signature(BacktestEngine.__init__).parameters.keys()) - {'self'}
_SP = set(inspect.signature(VolatilityStrategy.__init__).parameters.keys()) - {'self'}
EP_KEYS = {'sl_mult', 'tp_mult', 'position_pct'}

def build_params(cfg_cls, overrides=None):
    cfg = cfg_cls()
    ep = {}
    for p in _EP:
        up = p.upper()
        if hasattr(cfg, up): ep[p] = getattr(cfg, up)
    ep.update({'slippage': 0})
    sp = {}
    for p in _SP:
        up = p.upper()
        if hasattr(cfg, up): sp[p] = getattr(cfg, up)
    if overrides:
        for k, v in overrides.items():
            if k in EP_KEYS or k in _EP: ep[k] = v
            else: sp[k] = v
    return ep, sp

def run(symbol, cfg_cls, ts_start, ts_end, overrides=None):
    DataRepository.reset()
    repo = DataRepository(symbol=symbol); repo.load(ts_start, ts_end)
    ep, sp = build_params(cfg_cls, overrides)
    e = BacktestEngine(**ep); s = VolatilityStrategy(**sp)
    res = e.run(repo, s, quiet=True)
    if not res: return None
    return {
        'sh': res.get('sharpe', 0),
        'tr': res['total_return']*100 if res.get('total_return',1)<100 else res.get('total_return',0),
        'dd': res['max_drawdown']*100 if res.get('max_drawdown',1)<2 else res.get('max_drawdown',0),
    }

WF = [
    ('W1', ts(2020,1,1), ts(2022,12,31,23,59), ts(2023,1,1), ts(2023,12,31,23,59)),
    ('W2', ts(2020,1,1), ts(2023,12,31,23,59), ts(2024,1,1), ts(2024,12,31,23,59)),
    ('W3', ts(2020,1,1), ts(2024,12,31,23,59), ts(2025,1,1), ts(2026,6,30,23,59)),
]

# ========== 两套参数 ==========
# 方案A: 之前FastRunner硬编码（ETH的S写错成0.06，SOL是v79的TP=4.0悬崖）
FASTRUNNER_OVERRIDES = {
    'BTC': {'long_mult': 0.0225, 'short_mult': 0.025, 'sl_mult': 0.30, 'tp_mult': 2.00},
    'ETH': {'long_mult': 0.06, 'short_mult': 0.06, 'sl_mult': 0.15, 'tp_mult': 0.80},  # ❌ S=0.06而非0.40
    'SOL': {'long_mult': 0.017, 'short_mult': 0.014, 'sl_mult': 0.22, 'tp_mult': 4.00}, # ❌ v79悬崖
}
# 方案B: 现在Config完整读取（从strategy_config.py读取所有参数）
CONFIG_OVERRIDES = {
    'BTC': None,  # 直接从Config读（v51）
    'ETH': None,  # 直接从Config读（v1.1，S=0.40）
    'SOL': None,  # 直接从Config读（v80）
}

SYMBOLS = {'BTC': 'BTC_USDT', 'ETH': 'ETH_USDT', 'SOL': 'SOL_USDT'}
CONFIGS = {'BTC': BTC_USDTConfig, 'ETH': ETH_USDTConfig, 'SOL': SOL_USDTConfig}

# 先打印两套ETH参数的区别
print('='*120)
print('  根因分析: 两套参数的核心差异')
print('='*120)
for sym in ['BTC', 'ETH', 'SOL']:
    cfg = CONFIGS[sym]()
    fr_ov = FASTRUNNER_OVERRIDES[sym]
    co_ov = CONFIG_OVERRIDES[sym]
    print(f'  {sym}:')
    print(f'    FastRunner参数(之前WF"全过"用的): L={fr_ov.get("long_mult","从Config")}, S={fr_ov.get("short_mult","从Config")}, TP={fr_ov.get("tp_mult","从Config")}')
    print(f'    Config完整参数(现在WF用的):       L={cfg.LONG_MULT}, S={cfg.SHORT_MULT}, TP={cfg.TP_MULT}')
    # ETH过滤器
    if sym == 'ETH':
        print(f'    ETH过滤器(Config默认): RSI={getattr(cfg,"USE_RSI",None)}, ADX={getattr(cfg,"USE_ADX",None)}, MA={getattr(cfg,"USE_MA",None)}')
    print()

# ========== 跑两套WF ==========
print('='*120)
print('  Walk-Forward 对比: FastRunner硬编码 vs Config完整参数')
print('='*120)

for tag, ov_map in [('A-FastRunner硬编码(之前WF结果)', FASTRUNNER_OVERRIDES), ('B-Config完整参数(现在真实结果)', CONFIG_OVERRIDES)]:
    print(f'\n  [{tag}]')
    print(f'  {"品种":<6} | {"窗口":<5} | {"验证夏普":>8} | {"验证收益":>10} | {"验证回撤":>10} | 综合评分 | 结论')
    print(f'  {"-"*90}')
    pass_count = 0; total = 0
    for sym in ['BTC', 'ETH', 'SOL']:
        for wname, tts, tte, vts, vte in WF:
            r_t = run(SYMBOLS[sym], CONFIGS[sym], tts, tte, ov_map[sym])
            r_v = run(SYMBOLS[sym], CONFIGS[sym], vts, vte, ov_map[sym])
            total += 1
            if r_t and r_v:
                sc = r_t['sh'] * r_v['sh']
                if r_v['sh'] >= 1:
                    pass_count += 1; flag = '✅'
                elif r_v['sh'] >= 0: flag = '⚠️'
                else: flag = '❌'
                print(f'  {sym:<6} | {wname:<5} | {r_v["sh"]:>8.2f} | {r_v["tr"]:>9.1f}% | {r_v["dd"]:>9.1f}% | {sc:>8.4f} | {flag}')
    print(f'  通过率: {pass_count}/{total} = {pass_count/max(total,1)*100:.0f}%')

print()
print('='*120)
print('  结论: 差异来自ETH的SHORT_MULT!')
print('    FastRunner硬编码把ETH的S写错成0.06(疯狂做空), 在2023-2024年熊市里碰巧赚钱')
print('    Config完整参数ETH的S=0.40(几乎不做空), 是你真正的策略')
print('    哪个对? 看ETH GUI! 你ETH GUI里S是0.40还是0.06?')
print('='*120)

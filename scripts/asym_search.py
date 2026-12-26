"""
BTC + SOL 多空不对称专项搜索 — FastRunner版
固定 SL/TP/R范围, 只搜 LONG_MULT × SHORT_MULT 不对称空间
对比 对称(S≈L) vs 最优不对称
"""
import sys, os, inspect, time, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from datetime import datetime, timezone, timedelta
from collections import defaultdict
from core.backtest import BacktestEngine, VolatilityStrategy, DataRepository
from btc_usdt.strategy_config import BTC_USDTConfig
from eth_usdt.strategy_config import ETH_USDTConfig
from sol_usdt.strategy_config import SOL_USDTConfig

BJ_TZ = timezone(timedelta(hours=8))
_EP = set(inspect.signature(BacktestEngine.__init__).parameters.keys()) - {'self'}
_SP = set(inspect.signature(VolatilityStrategy.__init__).parameters.keys()) - {'self'}

TRAIN_TS = int(datetime(2020, 1, 1, tzinfo=BJ_TZ).timestamp())
TRAIN_TE = int(datetime(2024, 12, 31, 23, 59, tzinfo=BJ_TZ).timestamp())
VAL_TS   = int(datetime(2025, 1, 1, tzinfo=BJ_TZ).timestamp())
VAL_TE   = int(datetime(2026, 6, 30, 23, 59, tzinfo=BJ_TZ).timestamp())

class FastRunner:
    def __init__(self, symbol, cfg_cls):
        self.cfg_cls = cfg_cls
        DataRepository.reset()
        self.r_train = DataRepository(symbol=symbol); self.r_train.load(TRAIN_TS, TRAIN_TE)
        DataRepository.reset()
        self.r_val = DataRepository(symbol=symbol); self.r_val.load(VAL_TS, VAL_TE)
    
    def build(self, overrides):
        cfg = self.cfg_cls()
        ep = {p: getattr(cfg, p.upper()) for p in _EP if hasattr(cfg, p.upper())}
        ep['slippage'] = 0
        sp = {p: getattr(cfg, p.upper()) for p in _SP if hasattr(cfg, p.upper())}
        EP_KEYS = {'sl_mult', 'tp_mult', 'position_pct'}
        for k, v in overrides.items():
            if k in EP_KEYS or k in _EP: ep[k] = v
            else: sp[k] = v
        return ep, sp
    
    def run(self, overrides):
        ep, sp = self.build(overrides)
        e = BacktestEngine(**ep); s = VolatilityStrategy(**sp)
        rt = e.run(self.r_train, s, quiet=True)
        e2 = BacktestEngine(**ep); s2 = VolatilityStrategy(**sp)
        rv = e2.run(self.r_val, s2, quiet=True)
        return rt, rv

def search(runner, L_range, S_range, label):
    print(f"\n{'='*100}")
    print(f"  {label} 多空不对称搜索: {len(L_range)*len(S_range)}组")
    print(f"{'='*100}")
    
    results = []
    total = len(L_range) * len(S_range)
    t0 = time.time()
    
    for i, L in enumerate(L_range):
        for j, S in enumerate(S_range):
            overrides = {'long_mult': L, 'short_mult': S}
            rt, rv = runner.run(overrides)
            sc = rt['sharpe'] * rv['sharpe']
            asym = round(S / L, 2)
            
            results.append({
                'L': L, 'S': S, 'asym': asym,
                'tr_sh': round(rt['sharpe'], 3),
                'tr_ret': round(rt['total_return']*100, 1),
                'tr_dd': round(rt['max_drawdown']*100, 1),
                'tr_n': rt['total_trades'],
                'tr_wr': round(rt['win_rate']*100, 1),
                'va_sh': round(rv['sharpe'], 3),
                'va_ret': round(rv['total_return']*100, 1),
                'va_dd': round(rv['max_drawdown']*100, 1),
                'va_n': rv['total_trades'],
                'va_wr': round(rv['win_rate']*100, 1),
                'score': round(sc, 4),
            })
            done = (i * len(S_range)) + j + 1
            if done % 25 == 0 or done == total:
                eta = (time.time() - t0) / done * (total - done)
                print(f"  [{done}/{total}] {done/total*100:.0f}%  ETA={eta:.0f}s  已用时={time.time()-t0:.0f}s")
    
    results.sort(key=lambda x: -x['score'])
    
    # 对称组
    sym = [r for r in results if 0.85 <= r['asym'] <= 1.15]
    sym.sort(key=lambda x: -x['score'])
    
    print(f"\n  {label} TOP15 + 对称最优:")
    print(f"  {'#':<3s} | {'L':>7s} | {'S':>7s} | {'S/L':>6s} | {'训练Sh':>7s} | {'训练DD':>6s} | {'训练N':>5s} | {'验证Sh':>7s} | {'验证DD':>6s} | {'验证N':>5s} | {'Score':>8s} | {'vs对称':>8s}")
    print(f"  {'-'*95}")
    for i, r in enumerate(results[:15]):
        vs = f"{(r['score']/sym[0]['score']-1)*100:+.1f}%" if sym and sym[0]['score'] > 0 else '--'
        marker = ' ⭐' if r == sym[0] else ''
        print(f"  {i+1:<3d} | {r['L']:>7.4f} | {r['S']:>7.4f} | {r['asym']:>6.2f}x | {r['tr_sh']:>7.3f} | {r['tr_dd']:>5.1f}% | {r['tr_n']:>5d} | {r['va_sh']:>7.3f} | {r['va_dd']:>5.1f}% | {r['va_n']:>5d} | {r['score']:>8.4f} | {vs:>8s}{marker}")
    
    impr = (results[0]['score']/sym[0]['score'] - 1) * 100 if sym and sym[0]['score'] > 0 else 0
    print(f"\n  📊 对比: 对称最优 Score={sym[0]['score']:.4f}, 最优不对称 Score={results[0]['score']:.4f}, 提升={impr:+.1f}%")
    
    out = f'd:/quant/{label.lower()}_asym_search.json'
    with open(out, 'w') as f:
        json.dump({'top15': results[:15], 'top_symmetric': sym[:5], 'all_top50': results[:50]}, f, indent=2)
    print(f"  结果: {out} | 耗时: {time.time()-t0:.0f}s")
    return results, sym

t0_all = time.time()

# === BTC ===
runner = FastRunner('BTC_USDT', BTC_USDTConfig)
btc_L = [0.01, 0.015, 0.02, 0.0225, 0.025, 0.03, 0.035, 0.04, 0.05]
btc_S = [0.01, 0.015, 0.02, 0.025, 0.03, 0.04, 0.05, 0.08, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50]
btc_res, btc_sym = search(runner, btc_L, btc_S, 'BTC')

# === SOL ===
runner = FastRunner('SOL_USDT', SOL_USDTConfig)
sol_L = [0.01, 0.012, 0.014, 0.017, 0.02, 0.025, 0.03, 0.04, 0.05]
sol_S = [0.005, 0.008, 0.01, 0.012, 0.014, 0.017, 0.02, 0.025, 0.03, 0.04, 0.05, 0.08, 0.10, 0.20, 0.40]
sol_res, sol_sym = search(runner, sol_L, sol_S, 'SOL')

# === ETH ===
runner = FastRunner('ETH_USDT', ETH_USDTConfig)
eth_L = [0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.10, 0.12]
eth_S = [0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.60]
eth_res, eth_sym = search(runner, eth_L, eth_S, 'ETH')

# 最终汇总
print(f"\n{'='*100}")
print(f"  三品种不对称 vs 对称 最终对比")
print(f"{'='*100}")
print(f"""
  {'品种':<6s} | {'对称L':>7s} | {'对称S':>7s} | {'对称Score':>10s} | {'最优L':>7s} | {'最优S':>7s} | {'S/L':>6s} | {'最优Score':>10s} | {'不对称提升':>10s}
  {'-'*90}""")
for name, res, sym in [('BTC', btc_res, btc_sym), ('ETH', eth_res, eth_sym), ('SOL', sol_res, sol_sym)]:
    top = res[0]
    s = sym[0]
    impr = (top['score']/s['score'] - 1) * 100 if s['score'] > 0 else 0
    print(f"  {name:<6s} | {s['L']:>7.4f} | {s['S']:>7.4f} | {s['score']:>10.4f} | {top['L']:>7.4f} | {top['S']:>7.4f} | {top['asym']:>6.2f}x | {top['score']:>10.4f} | {impr:>+9.1f}%")

print(f"\n  总耗时: {time.time()-t0_all:.0f}s")

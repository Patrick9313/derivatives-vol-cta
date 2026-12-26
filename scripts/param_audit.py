"""
参数审计: 逐个关闭每个参数, 对比回测结果
关闭后收益不变 → 参数无用 → 可安全删除
关闭后收益变差 → 参数有效 → 保留

测试品种: BTC, ETH, SOL
测试方法: 对每个参数, 强制设为"关闭值", 跑一次完整回测, 与基准对比
"""
import sys, os, copy, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from datetime import datetime, timezone, timedelta
from core.backtest import DataRepository, VolatilityStrategy, BacktestEngine, BJ_TZ
from btc_usdt.strategy_config import BTC_USDTConfig
from eth_usdt.strategy_config import ETH_USDTConfig
from sol_usdt.strategy_config import SOL_USDTConfig

BJ_TZ = timezone(timedelta(hours=8))

# 品种配置
SYMBOLS = {
    'BTC': ('BTC_USDT', BTC_USDTConfig),
    'ETH': ('ETH_USDT', ETH_USDTConfig),
    'SOL': ('SOL_USDT', SOL_USDTConfig),
}

# 要测试的参数: (参数名, 关闭值, 说明)
# 关闭值 = 让该功能完全失效的值
PARAM_TESTS = [
    # --- 过滤器类 (关闭=False或0) ---
    ('use_rsi', False, 'RSI过滤'),
    ('use_short_rsi', False, '做空RSI过滤'),
    ('use_adx', False, 'ADX趋势过滤'),
    ('use_ma', False, 'MA均线regime过滤'),
    ('use_fr_filter', False, '资金费率过滤'),
    ('use_lsr', False, '大户多空比'),
    ('rsi_complement_mode', False, 'RSI补集模式'),
    ('ma50_slope_filter', False, 'MA50斜率做空过滤'),
    ('ma_slope_long_filter', False, 'MA斜率做多过滤'),
    ('price_above_ma_filter', False, '价格>MA过滤'),
    ('short_use_trend_filter', False, '做空趋势过滤'),
    ('short_require_di_bear', False, '做空需DI空头'),
    # --- 做空特殊状态 ---
    ('crash_short_enable', False, '崩盘做空'),
    ('strong_short_enable', False, '强空'),
    ('early_short_enable', False, '早空'),
    ('extreme_chase_enable', False, '追空'),
    # --- 出场机制 ---
    ('breakeven_enable', False, '保本止损'),
    ('trail_enable', False, '追踪止盈'),
    ('profit_lock_enable', False, '利润锁定'),
    ('partial_close_enable', False, '部分平仓'),
    ('markov_carry_enable', False, '马尔可夫底仓'),
    ('dd_circuit_break_enable', False, '回撤熔断'),
    ('dd_dynamic_position_enable', False, '动态仓位'),
    ('ma_regime_exit', False, 'MA离场'),
    ('consecutive_sl_limit', 0, '连续止损限制'),
    # --- 参数值类 (测试改成默认值是否影响) ---
    # 这些不是开关, 是数值, 暂不测试
]

def _build_kwargs(cls, cfg):
    """从cfg构建类构造函数的参数"""
    import inspect
    sig = inspect.signature(cls.__init__)
    kwargs = {}
    for name, param in sig.parameters.items():
        if name == 'self':
            continue
        attr_names = [name.upper(), name]
        found = False
        for an in attr_names:
            if hasattr(cfg, an):
                kwargs[name] = getattr(cfg, an)
                found = True
                break
        if not found and param.default is not inspect.Parameter.empty:
            kwargs[name] = param.default
    return kwargs

def run_backtest(symbol_key, config_class, overrides=None):
    """跑一次完整回测, 返回 (train_ret, train_dd, train_n, val_ret, val_dd, va_n)"""
    cfg = config_class()

    if overrides:
        for k, v in overrides.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)

    strat_kwargs = _build_kwargs(VolatilityStrategy, cfg)
    eng_kwargs = _build_kwargs(BacktestEngine, cfg)

    # overrides同时更新kwargs
    if overrides:
        for k, v in overrides.items():
            if k in strat_kwargs: strat_kwargs[k] = v
            if k in eng_kwargs: eng_kwargs[k] = v

    symbol_name = SYMBOLS[symbol_key][0]
    train_s = int(datetime(*[int(x) for x in cfg.TRAIN_START.split('-')], 0, tzinfo=BJ_TZ).timestamp())
    train_e = int(datetime(*[int(x) for x in cfg.TRAIN_END.split('-')], 23, 59, tzinfo=BJ_TZ).timestamp())
    val_s   = int(datetime(*[int(x) for x in cfg.VAL_START.split('-')], 0, tzinfo=BJ_TZ).timestamp())
    val_e   = int(datetime(*[int(x) for x in cfg.VAL_END.split('-')], 23, 59, tzinfo=BJ_TZ).timestamp())

    # 训练集
    DataRepository.reset()
    repo = DataRepository(symbol_name)
    repo.load(train_s, train_e)
    strat = VolatilityStrategy(**strat_kwargs)
    eng = BacktestEngine(**eng_kwargs)
    m_tr = eng.run(repo, strat, quiet=True)
    tr_ret = m_tr.get('total_return', 0) * 100  # 转成百分比
    tr_dd = m_tr.get('max_drawdown', 0)
    tr_n = m_tr.get('total_trades', 0)

    # 验证集
    DataRepository.reset()
    repo = DataRepository(symbol_name)
    repo.load(val_s, val_e)
    strat = VolatilityStrategy(**strat_kwargs)
    eng = BacktestEngine(**eng_kwargs)
    m_va = eng.run(repo, strat, quiet=True)
    va_ret = m_va.get('total_return', 0) * 100
    va_dd = m_va.get('max_drawdown', 0)
    va_n = m_va.get('total_trades', 0)

    return tr_ret, tr_dd, tr_n, va_ret, va_dd, va_n

# ========== 1. 基准回测 ==========
print("="*100)
print("参数审计: 逐个关闭参数, 对比回测效果")
print("="*100)

baselines = {}
for sym_key in SYMBOLS:
    print(f"\n[{sym_key}] 基准回测中...")
    t0 = time.time()
    r = run_backtest(sym_key, SYMBOLS[sym_key][1])
    baselines[sym_key] = r
    print(f"  训练: Ret={r[0]:.1f}% DD={r[1]*100:.1f}% N={r[2]}  |  "
          f"验证: Ret={r[3]:.1f}% DD={r[4]*100:.1f}% N={r[5]}  "
          f"({time.time()-t0:.0f}s)")

# ========== 2. 逐个关闭参数 ==========
print(f"\n\n{'='*100}")
print("逐个关闭参数测试")
print(f"{'='*100}")

results = {}  # {sym: {param: (train_ret, train_dd, train_n, val_ret, val_dd, val_n, delta_tr, delta_va)}}

for sym_key in SYMBOLS:
    results[sym_key] = {}
    base_tr, base_dd, base_n, base_va, base_vdd, base_vn = baselines[sym_key]
    print(f"\n--- {sym_key} (基准: Tr={base_tr:.1f}% Va={base_va:.1f}%) ---")
    print(f"{'参数':<28} {'TrRet%':>8} {'TrDD%':>6} {'TrN':>4} | {'VaRet%':>8} {'VaDD%':>6} {'VaN':>4} | "
          f"{'ΔTr%':>7} {'ΔVa%':>7} {'判定':<6}")
    print("-"*100)

    for param_name, off_val, desc in PARAM_TESTS:
        # 检查这个品种的配置里是否有这个参数 (大小写匹配)
        cfg = SYMBOLS[sym_key][1]()
        attr_name = None
        for an in [param_name.upper(), param_name]:
            if hasattr(cfg, an):
                attr_name = an
                break
        if attr_name is None:
            continue  # 该品种没有这个参数

        current_val = getattr(cfg, attr_name)
        # 如果已经关闭了, 跳过
        if current_val == off_val:
            results[sym_key][param_name] = ('已关闭', None)
            print(f"{param_name+' ('+desc+')':<28} {'---':>8} {'---':>6} {'---':>4} | "
                  f"{'---':>8} {'---':>6} {'---':>4} | {'---':>7} {'---':>7} {'已关闭':<6}")
            continue

        overrides = {attr_name: off_val}  # 用大写属性名
        t0 = time.time()
        try:
            r = run_backtest(sym_key, SYMBOLS[sym_key][1], overrides)
            tr_ret, tr_dd, tr_n, va_ret, va_dd, va_n = r
            delta_tr = tr_ret - base_tr
            delta_va = va_ret - base_va
            # 判定: 收益变化<2% → 可删
            if abs(delta_tr) < 2 and abs(delta_va) < 2:
                verdict = '✅可删'
            elif delta_tr < -5 or delta_va < -5:
                verdict = '❌有效'
            elif delta_tr > 5 or delta_va > 5:
                verdict = '⚠️反效'
            else:
                verdict = '🟡微效'
            results[sym_key][param_name] = (r, delta_tr, delta_va, verdict)
            print(f"{param_name+' ('+desc+')':<28} {tr_ret:>8.1f} {tr_dd*100:>5.1f}% {tr_n:>4} | "
                  f"{va_ret:>8.1f} {va_dd*100:>5.1f}% {va_n:>4} | "
                  f"{delta_tr:>+7.1f} {delta_va:>+7.1f} {verdict:<6} ({time.time()-t0:.0f}s)")
        except Exception as e:
            print(f"{param_name+' ('+desc+')':<28} ERROR: {e}")
            results[sym_key][param_name] = ('error', str(e))

# ========== 3. 汇总 ==========
print(f"\n\n{'='*100}")
print("汇总: 哪些参数在所有3个品种都可以安全删除")
print(f"{'='*100}")

all_params = set()
for s in results.values():
    all_params.update(s.keys())

safe_delete = []
risky = []
active_syms = list(SYMBOLS.keys())
for p in sorted(all_params):
    verdicts = []
    for s in active_syms:
        if p in results[s]:
            v = results[s][p]
            if isinstance(v, tuple) and len(v) == 4:
                verdicts.append(v[3])
            elif isinstance(v, tuple) and v[0] == '已关闭':
                verdicts.append('已关闭')
            else:
                verdicts.append('error')
    all_safe = all(v in ('✅可删', '已关闭') for v in verdicts)
    any_effective = any(v == '❌有效' for v in verdicts)
    if all_safe:
        safe_delete.append(p)
        status = '✅ 全品种可删'
    elif any_effective:
        risky.append(p)
        status = '❌ 至少1品种有效'
    else:
        risky.append(p)
        status = '🟡 有微效'
    vstr = ' '.join(f"{s}:{v:<8}" for s, v in zip(active_syms, verdicts))
    print(f"  {p:<28} {vstr} → {status}")

print(f"\n✅ 可安全删除的参数 ({len(safe_delete)}个):")
for p in safe_delete:
    print(f"  - {p}")
print(f"\n❌ 必须保留的参数 ({len(risky)}个):")
for p in risky:
    print(f"  - {p}")

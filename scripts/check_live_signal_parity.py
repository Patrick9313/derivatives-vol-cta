"""Compare flat-entry signals on historical 4h events, without importing live IO.

The live module is compiled from definitions only; config/pipe/network imports
are not executed. Both sides see identical completed higher-timeframe bars and
the current minute's open only. This is signal parity, not execution replay.
"""
import sys,ast,typing,math,sqlite3,json,gc,importlib,bisect
from pathlib import Path
from types import SimpleNamespace as NS
from datetime import datetime
from dataclasses import replace
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from core.backtest import DataRepository,BacktestEngine,VolatilityStrategy,Bin,BJ_TZ
from core.klines_db import KlineDB
OUT=ROOT/'outputs/institutional_validation_20260905'
tree=ast.parse((ROOT/'live/signal_engine.py').read_text(encoding='utf-8-sig'))
nodes=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef)) or (isinstance(n,ast.Assign) and all(isinstance(t,ast.Name) and t.id=='R_WINDOW' for t in n.targets))]
scope={**vars(typing),'math':math,'Bin':Bin,'LiveDataPipe':object}
exec(compile(ast.Module(body=nodes,type_ignores=[]),'live/signal_engine.py','exec'),scope)
connect=sqlite3.connect
def ro(p,*a,**kw):
    kw['uri']=True;return connect(Path(p).resolve().as_uri()+'?mode=ro',*a,**kw)
sqlite3.connect=ro
KlineDB._init_tables=lambda self:None
manifest=json.loads((ROOT/'outputs/strategy_optimization_20260905/verification/manifest.json').read_text(encoding='utf8'))
results={}
for sym in ['BTC','ETH','SOL']:
    DataRepository.reset();repo=DataRepository(symbol=sym+'_USDT')
    repo.legacy_r_window=False;repo.legacy_data_timing=False
    start=int(datetime(2025,1,1,tzinfo=BJ_TZ).timestamp());end=int(datetime(2026,1,1,tzinfo=BJ_TZ).timestamp())-60
    repo.load(start,end)
    cfg=importlib.import_module(sym.lower()+'_usdt.strategy_config').cfg
    ent=manifest['symbols'][sym]
    engine=BacktestEngine(**ent['config_engine_kwargs']);engine.repo=repo
    strategy=VolatilityStrategy(**ent['config_strategy_kwargs']);strategy.repo=repo
    periods={};current={}
    for p in [240,1440]:periods[p]=[b.timestamp for b in repo.bins[p]]
    pipe=NS(get_bins=lambda p:current[p],get_funding_rate=repo.get_funding_rate,get_lsr=repo.get_lsr)
    live=scope['LiveSignalEngine'](sym,cfg,pipe)
    count=equal=active=equal_active=0;mismatches=[]
    for i,b in enumerate(repo.bins[1]):
        if b.timestamp<start or b.timestamp%14400:continue
        current[1]=repo.bins[1][max(0,i-2880):i]+[replace(b,high=b.open,low=b.open,close=b.open,volume=0)]
        for p in [240,1440]:current[p]=repo.bins[p][:bisect.bisect_right(periods[p],b.timestamp-p*60)]
        engine.cancel_all_orders();strategy.on_4h_open(engine,b,i)
        expected=[(o.direction,round(o.limit_price,6),o.stop_order) for o in engine._pending_orders]
        got=live.evaluate(b.timestamp)
        actual=[(o['direction'],round(o['price'],6),o.get('type')=='stop_limit') for o in got.get('orders',[])]
        same=expected==actual;count+=1;equal+=same
        if expected or actual:active+=1;equal_active+=same
        if not same and len(mismatches)<30:mismatches.append({'timestamp':b.timestamp,'date':b.datetime,'backtest':expected,'live':actual,'live_R':got.get('R')})
    results[sym]={'events':count,'exact_matches':equal,'active_events':active,'active_exact_matches':equal_active,'first_mismatches':mismatches}
    print(sym,{k:v for k,v in results[sym].items() if k!='first_mismatches'},flush=True)
    (OUT/'live_signal_parity.json').write_text(json.dumps(results,indent=2),encoding='utf8')
    del repo,engine,strategy,live,current;DataRepository.reset();gc.collect()

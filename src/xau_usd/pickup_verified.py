"""Causal OHLC simulation: previous close signals, next open fills, fixed units.

Fees remain explicitly zero unless supplied by the caller; these results do not
model broker liquidation, spread or financing. Intrabar exits are timestamped at
bar end because OHLC data cannot identify the actual execution minute.
"""
from datetime import datetime
import numpy as np


def run_verified(engine, start_ts, end_ts):
    if engine.bins is None:
        engine.load()
    c = engine.cfg
    if __package__:
        from .pickup_strategy import BJ_TZ, ma
    else:
        from pickup_strategy import BJ_TZ, ma
    bars = engine.bins
    period = c.BAR_PERIOD_HOURS * 3600
    start, end = int(start_ts.timestamp()), int(end_ts.timestamp())
    indices = [i for i,b in enumerate(bars)
               if b[0] >= start and (b[0] // period + 1)*period-60 <= end]
    cash = float(c.INITIAL_CAPITAL)
    peak = cash
    curve, timestamps = [cash], [start]
    trades, positions = [], []
    last_exit = -100000
    fee_rate = getattr(c, 'FEE_RATE', 0.0)
    ma_line = ma(engine.closes, c.MA_PERIOD) if c.USE_MA_FILTER else None

    def mark(price):
        return cash + sum(p['dir']*sum(l['qty']*(price-l['price']) for l in p['layers']) for p in positions)

    def scale(eq):
        dd = max(0, 1-eq/peak) if peak else 1
        if not c.DD_ENABLE: return 1.
        if dd >= c.DD_L3: return .1
        if dd >= c.DD_L2: return .3
        if dd >= c.DD_L1: return .5
        return 1.

    def layer(p, price, fraction, eq):
        nonlocal cash
        qty = max(0.,eq)*c.POSITION_PCT*c.LEVERAGE*fraction/price
        fee = qty*price*fee_rate
        cash -= fee
        p['layers'].append({'price':price,'qty':qty,'fee':fee})

    def close(p, price, i, reason, ts):
        nonlocal cash, last_exit
        qty = sum(l['qty'] for l in p['layers'])
        avg = sum(l['price']*l['qty'] for l in p['layers'])/qty
        gross = p['dir']*qty*(price-avg)
        entry_fee = sum(l['fee'] for l in p['layers'])
        exit_fee = qty*price*fee_rate
        cash += gross-exit_fee
        trades.append(dict(entry_idx=p['i'],exit_idx=i,
            entry_date=datetime.fromtimestamp(bars[p['i']][0],BJ_TZ).strftime('%Y-%m-%d %H:%M'),
            exit_date=datetime.fromtimestamp(ts,BJ_TZ).strftime('%Y-%m-%d %H:%M'),
            entry_price=avg,exit_price=price,direction=p['dir'],quantity=qty,
            pnl_pct=p['dir']*(price/avg-1),pnl=gross-entry_fee-exit_fee,
            fees=entry_fee+exit_fee,cum_drop_pct=0.,reason=reason,holding_bars=i-p['i']+1))
        positions.remove(p)
        last_exit = i

    for i in indices:
        ts,o,h,l,cl = bars[i]
        bar_end = (ts//period+1)*period-60
        # Resting protective orders take precedence over new orders at a gap.
        for p in positions[:]:
            d=p['dir']
            if p['sl'] is not None and d*(o-p['sl']) <= 0:
                close(p,o,i,'SL',ts)
            elif p['tp'] is not None and not c.USE_TRAIL and d*(o-p['tp']) >= 0:
                close(p,p['tp'],i,'TP',ts)
        eq=mark(o);peak=max(peak,eq)
        warmup=max(c.CUM_N, c.MA_PERIOD if c.USE_MA_FILTER else 0)
        if i >= warmup and eq > 0 and i-last_exit >= c.COOLDOWN:
            cum=float(np.sum(engine.rets[i-c.CUM_N:i]))
            for d in [1,-1]:
                signal=(d==1 and c.DIRECTION in ('buy','both') and cum<=c.CUM_THRESH) or (d==-1 and c.DIRECTION in ('sell','both') and cum>=c.CUM_UP_THRESH)
                if c.USE_MA_FILTER:
                    signal=signal and np.isfinite(ma_line[i-1]) and ((engine.closes[i-1]<ma_line[i-1]) if c.MA_ENTRY_BELOW else (engine.closes[i-1]>ma_line[i-1]))
                if signal and not any(p['dir']==d for p in positions):
                    p=dict(dir=d,i=i,layers=[],first=o,high=o,low=o,triggered=False,
                           sl=o*(1-d*c.SL_PCT) if c.USE_SL else None,
                           tp=o*(1+d*c.TP_PCT) if c.TP_PCT>0 else None)
                    layer(p,o,scale(eq),eq);positions.append(p)
        for p in positions[:]:
            d=p['dir']
            if p['i']<i and len(p['layers'])<c.PYRAMID_LAYERS:
                target=p['first']*(1+d*c.PYRAMID_STEP*len(p['layers']))
                if d*(engine.closes[i-1]-target)>=0:
                    layer(p,o,(.5**len(p['layers']))*scale(mark(o)),mark(o))
            sl,tp=p['sl'],p['tp']
            price=reason=None
            if sl is not None and ((d==1 and l<=sl) or (d==-1 and h>=sl)):
                price,reason=sl,'SL'
            # Trailing thresholds use extrema known before this bar.
            if price is None and p['triggered']:
                trail=p['high']*(1-c.TP_TRAIL_PCT) if d==1 else p['low']*(1+c.TP_TRAIL_PCT)
                if (d==1 and l<=trail) or (d==-1 and h>=trail):
                    price,reason=(min(o,trail) if d==1 else max(o,trail)),'TRAIL'
            if price is None and tp is not None and ((d==1 and h>=tp) or (d==-1 and l<=tp)):
                if c.USE_TRAIL and c.TP_TRAIL_PCT>0:p['triggered']=True;p['tp']=None
                else:price,reason=tp,'TP'
            if price is None and i-p['i']+1>=c.HOLD_BARS:price,reason=cl,'HOLD'
            if price is not None:close(p,price,i,reason,bar_end)
            else:p['high']=max(p['high'],h);p['low']=min(p['low'],l)
        eq=mark(cl);peak=max(peak,eq)
        curve.append(eq);timestamps.append(bar_end)
    if indices:
        for p in positions[:]:close(p,bars[indices[-1]][4],indices[-1],'END',timestamps[-1])
        curve[-1]=cash
    ec=np.asarray(curve)
    daily={}
    for ts,eq in zip(timestamps,curve):daily[datetime.fromtimestamp(ts,BJ_TZ).date()]=eq
    de=np.asarray(list(daily.values()));rets=np.diff(de)/de[:-1] if len(de)>1 else np.array([])
    sharpe=float(np.mean(rets)/np.std(rets)*np.sqrt(252)) if len(rets)>1 and np.std(rets)>0 else 0.
    wins=[t for t in trades if t['pnl']>0];losses=[t for t in trades if t['pnl']<=0]
    wp=sum(t['pnl'] for t in wins);lp=-sum(t['pnl'] for t in losses)
    reasons={}
    for t in trades:reasons[t['reason']]=reasons.get(t['reason'],0)+1
    return dict(total_return=cash/c.INITIAL_CAPITAL-1,sharpe=sharpe,
        max_drawdown=float(np.max(1-ec/np.maximum.accumulate(ec))),n_trades=len(trades),
        win_rate=100*len(wins)/len(trades) if trades else 0,
        avg_win=float(np.mean([t['pnl_pct'] for t in wins])) if wins else 0.,
        avg_loss=float(np.mean([t['pnl_pct'] for t in losses])) if losses else 0.,
        profit_factor=wp/lp if lp else (float('inf') if wp else 0.),
        avg_trade_ret=float(np.mean([t['pnl_pct'] for t in trades])) if trades else 0.,
        reasons=reasons,trades=trades,equity_curve=ec,equity_timestamps=timestamps,
        total_fees=sum(t['fees'] for t in trades))

"""Measure observed minutes; do not infer zero-trade candles or fill missing data."""
import json,sqlite3
from pathlib import Path
from datetime import datetime,timezone,timedelta
import numpy as np
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'outputs/institutional_validation_20260905';TZ=timezone(timedelta(hours=8))
result={};lsr={}
for sym in ['BTC','ETH','SOL']:
    table='eth_usdt_1m' if sym=='ETH' else sym.lower()+'usdt_1m'
    with sqlite3.connect((ROOT/'data'/(sym.lower()+'_usdt')/'klines.db').as_uri()+'?mode=ro',uri=True) as c:
        ts=np.fromiter((r[0] for r in c.execute(f'SELECT timestamp FROM "{table}" ORDER BY timestamp')),dtype=np.int64)
        names=[r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND lower(name) LIKE '%lsr%'")]
        lsr[sym]={}
        for name in names:
            quoted=name.replace('"','""')
            count,first,last=c.execute(f'SELECT COUNT(*),MIN(timestamp),MAX(timestamp) FROM "{quoted}"').fetchone()
            lsr[sym][name]={'rows':count,'first':datetime.fromtimestamp(first,TZ).isoformat() if first else None,
                            'last':datetime.fromtimestamp(last,TZ).isoformat() if last else None}
    result[sym]={}
    for year in range(2020,2027):
        s=int(datetime(year,1,1,tzinfo=TZ).timestamp());e=int(datetime(year+1,1,1,tzinfo=TZ).timestamp())
        if year==2026:e=int(datetime(2026,7,1,tzinfo=TZ).timestamp())
        grids=np.arange(s,e,14400,dtype=np.int64)
        left=np.searchsorted(ts,grids-172800);right=np.searchsorted(ts,grids)
        count=right-left
        result[sym][str(year)]={'observed_minutes':int(np.searchsorted(ts,e)-np.searchsorted(ts,s)),
           'calendar_minutes':int((e-s)/60),'signal_grids':len(grids),
           'complete_48h_grids':int(np.sum(count==2880)),
           'fraction_complete':float(np.mean(count==2880)),
           'fraction_99pct_coverage':float(np.mean(count>=.99*2880)),
           'median_48h_minutes':float(np.median(count))}
(OUT/'minute_coverage_by_year.json').write_text(json.dumps(result,indent=2),encoding='utf8')
(OUT/'lsr_coverage.json').write_text(json.dumps(lsr,indent=2),encoding='utf8')
print({s:{y:round(v['fraction_complete'],3) for y,v in d.items()} for s,d in result.items()})

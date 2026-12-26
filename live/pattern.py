# -*- coding: utf-8 -*-
"""
📱 Quant 手机端极简仪表盘  v3.0
================================
纯只读监控 —— 无 Token / 无登录 / 无远程控制按钮。
风格贴近 live_gui.py 截图: 深色、顶部状态行 + 三品种纵向卡 + skip_reasons。
"""
import os, sys, json, time, threading, glob
from datetime import datetime, timezone, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

try:
    from config import PATHS, MODE, RunMode, BJ_TZ
    _STATE_DIR    = PATHS.get("state_dir")     or os.path.join(_HERE, "state", MODE.value.lower())
    _TRADE_DIR    = PATHS.get("trade_log_dir") or os.path.join(_HERE, "trades", MODE.value.lower())
    _MODE_LABEL   = MODE.value
    _START_TS_KEY = "__mon_start_ts"
except Exception:
    BJ_TZ = timezone(timedelta(hours=8))
    _STATE_DIR    = os.path.join(_HERE, "state", "paper_local")
    _TRADE_DIR    = os.path.join(_HERE, "trades", "paper_local")
    _MODE_LABEL   = "PAPER_LOCAL"
    _START_TS_KEY = "__mon_start_ts"

STATE_JSON = os.path.join(_STATE_DIR, "state.json")
MON_START_TS = int(time.time())

try:
    from flask import Flask, request, jsonify, Response
except ImportError:
    import subprocess as _sp
    _sp.check_call([sys.executable, "-m", "pip", "install", "flask", "-q"])
    from flask import Flask, request, jsonify, Response

SERVER_CHAN_SENDKEY = os.environ.get("QUANT_SCT_KEY", "")
DD_WARN_PCT = float(os.environ.get("QUANT_DD_WARN", "0.10"))
DD_CRIT_PCT = float(os.environ.get("QUANT_DD_CRIT", "0.20"))

FLASK_HOST = os.environ.get("QUANT_WEB_HOST", "0.0.0.0")
FLASK_PORT = int(os.environ.get("QUANT_WEB_PORT", "8080"))

app = Flask(__name__, static_folder=None)
app.config["JSON_AS_ASCII"] = False

# ========== 工具 ==========
def bjnow(): return datetime.now(BJ_TZ)
def bjfmt():  return bjnow().strftime("%Y-%m-%d %H:%M:%S")
def now_ts(): return int(time.time())

def fmt_hms(secs: int) -> str:
    secs = max(0, int(secs))
    d, r = divmod(secs, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    if d: return f"{d}d {h}h{m:02d}m"
    return f"{h}h{m:02d}m{s:02d}s"

# ========== Server酱告警 ==========
_alert_cd = {"info": 0, "warn": 0, "crit": 0}
def serverchan_push(title, desp="", level="info"):
    cd_map = {"info": 300, "warn": 600, "crit": 300}
    cd_end = _alert_cd.get(level, 0)
    if not SERVER_CHAN_SENDKEY or now_ts() < cd_end: return False
    try:
        r = __import__("requests").post(
            f"https://sctapi.ftqq.com/{SERVER_CHAN_SENDKEY}.send",
            data={"title": title, "desp": desp[:32000]}, timeout=5)
        ok = r.status_code == 200
        if ok: _alert_cd[level] = now_ts() + cd_map[level]
        print(f"[告警] {'OK' if ok else 'FAIL'} [{level}] {title}", flush=True)
        return ok
    except Exception as e:
        print(f"[告警] FAIL: {e}", flush=True)
        return False

# ========== 状态读取 ==========
_state_cache = {"obj": None, "mtime": 0, "read": 0}
def read_state() -> dict:
    n = now_ts()
    try: mt = os.path.getmtime(STATE_JSON)
    except OSError:
        _state_cache["obj"] = None; _state_cache["mtime"] = 0; return {}
    if _state_cache["mtime"] == mt and (n - _state_cache["read"]) < 1:
        return _state_cache["obj"] or {}
    try:
        with open(STATE_JSON, "r", encoding="utf-8") as f:
            _state_cache["obj"] = json.load(f)
            _state_cache["mtime"] = mt; _state_cache["read"] = n
    except Exception: _state_cache["obj"] = None
    return _state_cache["obj"] or {}

def _read_jsonl(p, max_lines=None, filter_fn=None):
    if not p or not os.path.isfile(p): return []
    out = []
    try:
        sz = os.path.getsize(p)
        with open(p, "rb") as f:
            if sz > 2*1024*1024:
                f.seek(max(0, sz - 512*1024)); f.readline()
            for raw in f:
                line = raw.decode("utf-8", errors="ignore").strip()
                if not line: continue
                try: rec = json.loads(line)
                except: continue
                if filter_fn and not filter_fn(rec): continue
                out.append(rec)
                if max_lines and len(out) > max_lines*2: out = out[-max_lines:]
    except: return []
    if max_lines: return out[-max_lines:]
    return out

def _fl_latest(prefix, suffix, dir=_TRADE_DIR):
    if not os.path.isdir(dir): return None
    last = None; last_p = None
    for fn in os.listdir(dir):
        if fn.startswith(prefix) and fn.endswith(suffix):
            try: mt = os.path.getmtime(os.path.join(dir, fn))
            except: continue
            if last is None or mt > last: last = mt; last_p = os.path.join(dir, fn)
    return last_p

def read_equity(hours=72, max_pts=800, filepath=None, mode_q=None):
    if filepath:
        f = filepath
    elif mode_q:
        f = _fl_latest("equity_", ".jsonl", dir=os.path.join(_HERE, "trades", mode_q))
    else:
        f = _fl_latest("equity_", ".jsonl")
    if not f: return []
    cutoff = now_ts() - hours*3600
    lines = _read_jsonl(f, max_lines=max_pts*2,
                        filter_fn=lambda r: r.get("ts", 0) >= cutoff)
    return [{"ts":r.get("ts"),"dt":r.get("dt",""),"equity":r.get("equity",0),
             "peak":r.get("peak") or r.get("equity",0),"dd_pct":r.get("dd_pct",0)} for r in lines[-max_pts:]]

def read_trades(limit=40):
    lines = _read_jsonl(_fl_latest("trades_", ".jsonl"), max_lines=limit*3)
    return lines[-limit:][::-1]

# ========== API ==========
@app.route("/health")
def health():
    s = read_state()
    return jsonify({"ok": True, "state": bool(s), "heartbeat_ts": s.get("ts") if s else 0})

def _state_path_for(mode_q=None):
    base = os.path.join(_HERE, "state")
    if mode_q and mode_q in ("paper_local", "paper_testnet", "real"):
        p = os.path.join(base, mode_q, "state.json")
        return p if os.path.exists(p) else STATE_JSON
    return STATE_JSON

@app.route("/api/state")
def api_state():
    mode_q = request.args.get("mode", "paper_local").lower()
    sp = _state_path_for(mode_q)
    try:
        import json as _j
        with open(sp, "r", encoding="utf-8") as _f: s = _j.load(_f)
    except Exception as _e:
        return jsonify({"error": f"state.json read fail: {_e}"}), 404
    if not s:
        return jsonify({"error": "state.json empty"}), 404
    s["mode"] = mode_q.upper()
    s["mon_mode"] = mode_q.upper()
    # Clear cache to not interfere with multi-mode

    if not s:
        return jsonify({"error": "state.json 不存在，LivePortfolio 尚未启动或还没跑 heartbeat。等它写出即可。"}), 404
    eq = s.get("equity", 0); peak = s.get("peak_equity", eq) or eq
    dd = (peak - eq) / peak * 100 if peak > 0 else 0
    ts = s.get("ts", 0)
    hb_age = now_ts() - ts if ts else 999999
    # 整理: 每个品种 upl_pct / 估算$浮盈 (等权 1/3)
    pos = s.get("positions") or {}
    sigs = s.get("signals") or {}
    # FIX: convert sigs[sym].orders (number) → array from sigs[sym].order_details
    # state.json stores order_details array, but legacy frontend reads sig.orders as array
    for _sym in list(sigs.keys()):
        _s = sigs[_sym] or {}
        _details = _s.get("order_details") or _s.get("order_detail") or []
        if isinstance(_details, list) and _details:
            # Build an orders array that frontend expects: [{direction, type, price, R}]
            _arr = []
            for _d in _details:
                if not _d: continue
                _arr.append({
                    "direction":  int(_d.get("direction") or 0),
                    "type":       "Limit",
                    "price":      float(_d.get("price") or 0),
                    "R":          float(_d.get("R") or 0),
                    "sl_price":   float(_d.get("sl_price") or 0),
                    "tp_price":   float(_d.get("tp_price") or 0),
                    "qty":        float(_d.get("qty") or 0),
                })
            sigs[_sym] = dict(_s)
            sigs[_sym]["orders"] = _arr  # override number → array
        # If sigs[sym].orders is still a number (no order_details), make it []
        if isinstance(sigs[_sym].get("orders"), (int, float)):
            sigs[_sym]["orders"] = []

    # FIX: group pending_orders by symbol (state.json has flat list, frontend expects dict[sym])
    pending_raw = s.get("pending_orders") or []
    if isinstance(pending_raw, dict):
        pending_grouped = pending_raw
    elif isinstance(pending_raw, list):
        pending_grouped = {}
        for _o in pending_raw:
            if not _o: continue
            _sym = _o.get("symbol") or _o.get("sym") or _o.get("contract") or ""
            if not _sym and len(pending_raw) > 0:
                # Try match from signals - but fallback: don't drop it
                pass
            _s = _sym.upper()
            if _s not in pending_grouped: pending_grouped[_s] = []
            pending_grouped[_s].append(_o)
    else:
        pending_grouped = {}

    upl = {}
    positions_clean = {}
    for sym, p in pos.items():
        pc = dict(p) if p else None
        if not pc:
            positions_clean[sym] = None; upl[sym] = None; continue
        for _k in ("entry_ts", "_futures"): pc.pop(_k, None)
        # 直接用 portfolio_engine heartbeat 写入的 upl_pct / upl_usd_est
        # （口径: v.qty * ret，和 live_gui 完全一致）
        _pct = pc.get("upl_pct")
        _usd = pc.get("upl_usd_est")
        if _pct is None or _usd is None:
            # 兜底: 旧 state.json 没这字段时临时算一下
            entry = float(pc.get("entry_price") or 0)
            sig = sigs.get(sym, {})
            mark = float(sig.get("close") or pc.get("mark_price") or pc.get("exit_mark") or entry)
            d = int(pc.get("direction") or 0)
            if entry > 0 and mark > 0 and d != 0:
                _pct = round((mark - entry) / entry * d * 100, 3)
                _usd = round(float(pc.get("qty") or 0) * (mark - entry) / entry * d, 2)
            else:
                _pct = 0; _usd = 0
            pc["upl_pct"] = _pct
            pc["upl_usd_est"] = _usd
        upl[sym] = round(_pct, 3) if _pct is not None else None
        positions_clean[sym] = pc
    # 未实现盈亏总计 (直接累加 upl_usd_est)
    total_upl = 0.0
    for sym, pc in positions_clean.items():
        if pc and pc.get("upl_usd_est"):
            total_upl += float(pc["upl_usd_est"])
    # 实现盈亏: 今天 trades 加总
    realized = 0.0
    for t in read_trades(limit=200):
        rp = t.get("realized_pnl")
        if isinstance(rp, (int, float)): realized += rp
    # 运行时长: 优先用 state.json 里的 start_ts (LivePortfolio.__init__ 写入)
    start_ts = s.get("start_ts") or 0
    runtime_s = max(0, ts - start_ts) if (ts and start_ts and ts > start_ts) else 0
    return jsonify({
        "mode": s.get("mode", _MODE_LABEL),
        "broker": s.get("broker", ""),
        "mon_mode": _MODE_LABEL,
        "dt": s.get("dt", ""),
        "ts": ts,
        "heartbeat_age_s": int(hb_age),
        "heartbeat_alive": bool(hb_age < 120),
        "equity": round(eq, 2),
        "peak":   round(peak, 2),
        "dd_pct": round(dd, 3),
        "unrealized_pnl": round(total_upl, 2),
        "realized_pnl":  round(realized, 2),
        "runtime_hms":   fmt_hms(runtime_s),
        "positions": positions_clean,
        "pending":   pending_grouped,
        "signals":   sigs,
        "upl_pct":   upl,
        "consec_sl_count": s.get("consec_sl_count", 0),
        "consec_sl_cooldown": s.get("consec_sl_cooldown_until", 0),
        "dd_cb_cooldown":     s.get("dd_cb_cooldown_until", 0),
    })

@app.route("/api/equity")
def api_equity():
    mode_q = request.args.get("mode", "paper_local").lower()
    base = os.path.join(_HERE, "trades", mode_q)
    candidates = []
    if os.path.isdir(base):
        candidates = glob.glob(os.path.join(base, "equity_*.jsonl")) + glob.glob(os.path.join(base, "equity_curve_*.jsonl"))
    equity_file = max(candidates, key=os.path.getmtime) if candidates else None
    return jsonify(read_equity(hours=72, max_pts=800, filepath=equity_file, mode_q=mode_q))

@app.route("/api/trades")
def api_trades():
    return jsonify(read_trades(limit=50))

@app.route("/api/logs")
def api_logs():
    """Tail today's run log, last N lines (default 60)."""
    mode = os.environ.get("QUANT_MODE", "paper_local").lower()
    log_dir = os.path.join(_PROJECT_ROOT, "live", "logs", mode)
    today = datetime.now().strftime("%Y%m%d")
    log_file = os.path.join(log_dir, f"{today}.log")
    try:
        n = int(request.args.get("n", 60))
        if not os.path.exists(log_file):
            return jsonify({"file": log_file, "found": False, "lines": []})
        with open(log_file, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        tail = lines[-n:] if len(lines) > n else lines
        return jsonify({"file": log_file, "found": True, "total": len(lines), "lines": tail})
    except Exception as e:
        return jsonify({"file": log_file, "found": False, "error": str(e), "lines": []}), 500

# ========== 后台 DD 告警 ==========
def _alert_loop():
    last_dd_lvl, last_ts = "ok", 0
    while True:
        try:
            s = read_state()
            eq = s.get("equity", 0); peak = s.get("peak_equity") or eq
            ts = s.get("ts", 0)
            dd = (peak - eq) / peak if peak > 0 else 0
            lvl = "ok"
            if   dd >= DD_CRIT_PCT: lvl = "crit"
            elif dd >= DD_WARN_PCT: lvl = "warn"
            if lvl != last_dd_lvl and lvl != "ok":
                msg = (f"{'🔴' if lvl=='crit' else '🟡'} Quant DD={dd*100:.1f}%\n"
                       f"eq=${eq:,.0f} peak=${peak:,.0f}\n"
                       f"warn={DD_WARN_PCT*100:.0f}% crit={DD_CRIT_PCT*100:.0f}%\n"
                       f"mode={_MODE_LABEL} {s.get('dt','')}")
                serverchan_push(f"Quant DD 告警 {dd*100:.1f}%", msg, lvl)
                last_dd_lvl = lvl
            if last_ts != ts and (now_ts() - ts) > 120 and last_ts > 0:
                serverchan_push("🔴 Quant 心跳停",
                    f"state.ts 距今 {now_ts()-ts}s > 120s  last {s.get('dt','')}", level="warn")
                last_ts = ts
            else: last_ts = ts
        except: pass
        time.sleep(20)

# ========== 极简 UI HTML (贴近 live_gui 截图风格) ==========
INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="theme-color" content="#0a0a0a">
<title>Quant Live Monitor</title>
<style>
/* ===== DESIGN TOKENS ===== */
:root{
  --bg:#0a0a0a;          /* page bg pure black */
  --card:#111111;        /* card bg */
  --card2:#151515;       /* inner block bg */
  --border:#262626;      /* subtle border */
  --border-strong:#333;  /* stronger border (equity-big) */
  --label:#737373;       /* k label text */
  --label-dim:#525252;   /* dimmer */
  --text:#e5e5e5;        /* main value text */
  --text-dim:#a3a3a3;    /* secondary text */
  --up:#22c55e;          /* green */
  --up-dim:#16a34a;
  --dn:#ef4444;          /* red */
  --gold:#f59e0b;
  --btc:#f59e0b; --eth:#60a5fa; --sol:#c084fc;
}
*{box-sizing:border-box;margin:0;padding:0}
html,body{background:var(--bg);color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","SF Pro Text","Helvetica Neue",Arial,sans-serif;
  -webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;
  font-size:14px;min-height:100vh;overscroll-behavior:none}
body{padding:12px 14px 28px;letter-spacing:.15px}

/* --- 顶部状态头 --- */
.hd{background:var(--card);
  border:1px solid var(--border);border-radius:12px;padding:14px 16px;margin-bottom:12px;
  display:grid;grid-template-columns:repeat(auto-fit, minmax(150px, 1fr));gap:10px 14px;line-height:1.7}
.hd .t{grid-column:1/-1;display:flex;justify-content:space-between;align-items:center;
  margin-bottom:4px;border-bottom:1px dashed var(--border);padding-bottom:8px;min-width:0}
.hd .t .logo{font-weight:800;font-size:15px;letter-spacing:.3px;color:#d4d4d4;white-space:nowrap}
.hd .t .mode{font-size:12px;display:flex;gap:8px;align-items:center;flex-shrink:0}
.hd .t .mode .tag{background:#1a1a1a;border:1px solid var(--border);border-radius:7px;padding:3px 10px;color:#d4d4d4;font-weight:700;letter-spacing:.4px;flex-shrink:0}
.hd .t .mode .tag.paper{color:var(--gold);border-color:#3a2a0a;background:#1a1410}
.hd .t .mode .tag.real{color:#f87171;border-color:#3f1212;background:#1a1010}
.pulse{width:9px;height:9px;border-radius:50%;background:var(--up);box-shadow:0 0 10px #22c55e66;animation:p 1.6s infinite;display:inline-block;margin-right:6px;flex-shrink:0}
.pulse.off{background:#525252;box-shadow:none;animation:none}
@keyframes p{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.4;transform:scale(1.2)}}
/* ↓ 关键：不截断，完整显示 */
.hd > div{min-width:0;display:flex;flex-direction:column;gap:2px;overflow:visible}
.hd .k{color:var(--label);text-transform:uppercase;font-size:11px;font-weight:600;letter-spacing:.9px;white-space:nowrap}
.hd .v{color:var(--text);font-weight:700;font-size:16px;white-space:nowrap;word-break:normal}
.hd .v.up{color:var(--up)}.hd .v.dn{color:var(--dn)}
.hd .v.eq{color:var(--up);font-size:26px;font-weight:800;letter-spacing:.4px}
.hd .v.dd{color:var(--gold);font-size:20px;font-weight:800}
.hd .v.dd.bad{color:var(--dn)}

/* --- 品种卡 --- */
.sym{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px 16px;margin-bottom:12px;overflow:hidden}
.sym-h{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;padding-bottom:8px;border-bottom:1px dashed var(--border);min-width:0;gap:8px;flex-wrap:wrap}
.sym-h > div:first-child{min-width:0;display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.sym-h .n{font-size:22px;font-weight:800;letter-spacing:.4px;flex-shrink:0}
.sym-h .n.btc{color:var(--btc)}.sym-h .n.eth{color:var(--eth)}.sym-h .n.sol{color:var(--sol)}
.sym-h .s{font-size:11px;color:var(--label);letter-spacing:.5px;white-space:nowrap;flex-shrink:0;margin-left:auto}
.sym-kv{display:grid;grid-template-columns:repeat(4,1fr);gap:8px 12px;margin-bottom:10px}
.sym-kv .k{font-size:11px;color:var(--label);letter-spacing:.5px;text-transform:uppercase;font-weight:600;white-space:nowrap}
.sym-kv .v{font-size:16px;font-weight:700;color:var(--text);white-space:nowrap}
.sym-kv .v.up{color:var(--up)}.sym-kv .v.dn{color:var(--dn)}
.sym-kv .v.r-big{font-size:20px;font-weight:800}
.tag-sm{display:inline-block;padding:2px 9px;border-radius:6px;font-size:11px;font-weight:700;letter-spacing:.4px}
.tag-sm.long{background:#0f2a1a;color:var(--up);border:1px solid #166534}
.tag-sm.short{background:#2a1010;color:var(--dn);border:1px solid #7f1d1d}
.tag-sm.flat{background:#1a1a1a;color:#737373;border:1px solid #2a2a2a}
.tag-sm.buy{background:#0f1a2a;color:#60a5fa;border:1px solid #1e3a5f}
.tag-sm.sell{background:#1a102a;color:var(--sol);border:1px solid #4c1d95}

/* --- 挂单 / 持仓 block --- */
.bk{background:var(--card2);border:1px solid var(--border);border-radius:8px;padding:10px 12px;margin-bottom:8px}
.bk .h{font-size:12px;color:#a3a3a3;font-weight:700;margin-bottom:4px;letter-spacing:.3px;text-transform:uppercase}
.bk .l{font-size:12px;color:var(--text-dim);line-height:1.65;white-space:pre-wrap;word-break:break-all}
.pos-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px 12px}
.pos-grid .k{font-size:11px;color:var(--label);letter-spacing:.3px;text-transform:uppercase;white-space:nowrap}
.pos-grid .v{font-size:14px;font-weight:700;color:var(--text);white-space:nowrap}

/* --- 权益曲线 / 成交表 板块 --- */
.sec{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px 16px;margin-bottom:12px}
.sec-h{font-size:12px;color:var(--label);font-weight:700;letter-spacing:.8px;text-transform:uppercase;margin-bottom:8px;display:flex;justify-content:space-between}
canvas{width:100%;display:block}
/* 权益曲线 放大板 — 纯黑 + 细绿描边 */
.sec.equity-big{border-color:var(--up-dim);border-width:1px;background:#0c0c0c;padding:16px 16px 12px}
.sec.equity-big .sec-h{color:var(--up);font-size:13px}
.sec.equity-big canvas{height:170px}
table{width:100%;border-collapse:collapse;font-size:13px}
th{color:var(--label);font-size:11px;text-transform:uppercase;letter-spacing:.6px;text-align:left;padding:7px 6px;border-bottom:1px solid var(--border);font-weight:700}
td{padding:6px;border-bottom:1px solid var(--border);color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:140px}
td.up{color:var(--up);font-weight:700}td.dn{color:var(--dn);font-weight:700}
tr td.pad{padding:20px;text-align:center;color:var(--label-dim);max-width:none;white-space:normal}
.foot{text-align:center;color:var(--label-dim);font-size:11px;margin:18px 0 10px;letter-spacing:1.5px}
/* run log tail box */
.log-box{margin:0;padding:10px 12px;background:#050505;border:1px solid #1f1f1f;border-radius:8px;
  color:#a3a3a3;font-family:"Menlo","Monaco","Consolas","SF Mono",monospace;
  font-size:11px;line-height:1.55;white-space:pre-wrap;word-break:break-all;
  max-height:280px;overflow-y:auto;tab-size:2}

/* ===== 手机端 (≤768px) ===== */
@media (max-width:768px){
  body{padding:12px 14px 32px}
  /* 顶部状态头 → auto-fit 自动排 (每格至少 130px) */
  .hd{padding:12px 14px;gap:10px 14px;margin-bottom:14px;
      grid-template-columns:repeat(auto-fit, minmax(130px, 1fr))}
  .hd .t{padding-bottom:10px;margin-bottom:6px;grid-column:1/-1}
  .hd .t .logo{font-size:15px;letter-spacing:.2px}
  .hd .t .mode{font-size:12px;gap:8px;flex-shrink:0}
  .hd .t .mode .tag{font-size:11px;padding:2px 9px}
  .pulse{width:11px;height:11px;box-shadow:0 0 12px #22c55e88;margin-right:8px}
  .hd .k{font-size:12px;letter-spacing:.7px}
  .hd .v{font-size:19px}
  .hd .v.eq{font-size:28px;letter-spacing:.4px}
  .hd .v.dd{font-size:22px}
  /* 品种卡 sym-h 让 tag 自动换行不挤 */
  .sym{padding:12px 14px;border-radius:14px;margin-bottom:14px}
  .sym-h .n{font-size:26px}
  .sym-h .s{order:2;margin-left:auto}
  .sym-kv{grid-template-columns:repeat(auto-fit, minmax(120px, 1fr));gap:8px 14px;margin-bottom:10px}
  .sym-kv .k{font-size:12px}
  .sym-kv .v{font-size:17px}
  .sym-kv .v.r-big{font-size:22px}
  .tag-sm{padding:3px 11px;font-size:12px}
  /* block */
  .bk{padding:11px 13px;margin-bottom:10px}
  .bk .h{font-size:13px}
  .bk .l{font-size:13px;line-height:1.75}
  .pos-grid{grid-template-columns:repeat(auto-fit, minmax(110px, 1fr));gap:8px 14px}
  .pos-grid .v{font-size:15px}
  .pos-grid .k{font-size:12px}
  /* section */
  .sec{padding:12px 14px;margin-bottom:14px}
  .sec.equity-big{padding:14px 14px 10px}
  .sec.equity-big canvas{height:200px}
  table{font-size:14px}
  th{font-size:12px;padding:8px 4px}
  td{padding:8px 4px}
  .foot{font-size:12px}
  .log-box{font-size:12px;line-height:1.6;max-height:320px;padding:10px 12px}
  /* K线板块 */
  .kline-grid{display:grid;grid-template-columns:1fr;gap:12px;margin-bottom:14px}
  @media(min-width:600px){.kline-grid{grid-template-columns:repeat(3,1fr)}}
  .k-card{background:#111;border-radius:14px;padding:12px 14px;border:1px solid #222}
  .k-card .kh{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}
  .k-card .kh .kn{font-size:18px;font-weight:700}
  .k-card .kh .kp{font-size:20px;font-weight:700;font-variant-numeric:tabular-nums}
  .k-card .kp.up{color:#4ade80}
  .k-card .kp.dn{color:#f87171}
  .k-card .kp.flat{color:#e5e5e5}
  .k-card .chg{font-size:12px;margin-left:6px}
  .k-card .k-canvas{width:100%;height:140px}
  .k-card .k-sub{font-size:11px;color:#737373;margin-top:4px;display:flex;justify-content:space-between}
}
</style>
<script src="https://cdn.jsdelivr.net/npm/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></script>
</head>
<body>
<div class="hd">
  <div class="t">
    <div class="logo">QUANT LIVE · BTC / ETH / SOL  1 : 1 : 1</div>
    <div class="mode">
      <span class="tag paper" id="mode-paper" onclick="switchMode('paper_local')" style="cursor:pointer">PAPER</span>
      <span class="tag real" id="mode-real" style="cursor:pointer" onclick="switchMode('real')">REAL</span>
      <span class="pulse" id="pulse"></span>
      <span id="hb" style="color:#737373;font-size:11px">—</span>
    </div>
  </div>
  <div><span class="k">EQUITY</span><span class="v eq" id="eq">$0</span></div>
  <div><span class="k">PEAK</span><span class="v" id="peak">$0</span></div>
  <div><span class="k">DRAWDN</span><span class="v dd" id="dd">—</span></div>
  <div><span class="k">REALIZED|FEE</span><span class="v" id="pnl-fee">—</span></div>
  <div><span class="k">UNREAL</span><span class="v" id="upl">—</span></div>
</div>

<div class="sec equity-big">
  <div class="sec-h"><span>EQUITY · 72h</span></div>
  <canvas id="eq-chart" style="width:100%;height:150px"></canvas>
</div>
<div class="sec">
  <div class="sec-h" style="color:#ef4444"><span>DRAWDOWN · 72h</span><span id="dd-n">—</span></div>
  <canvas id="dd-chart" style="width:100%;height:100px"></canvas>
</div>

<div id="kline-section" class="kline-grid"></div>

<div id="sym-cards"></div>

<div class="sec">
  <div class="sec-h"><span>RECENT TRADES</span><span id="tr-n">—</span></div>
  <table><thead><tr><th>TIME</th><th>SYM</th><th>TYPE</th><th>PRICE</th><th>PnL</th></tr></thead>
  <tbody id="tr-body"><tr><td class="pad" colspan="5">loading…</td></tr></tbody></table>
</div>

<div class="sec">
  <div class="sec-h"><span>RUN LOG · tail</span><span id="log-n">—</span></div>
  <pre id="log-box" class="log-box">loading…</pre>
</div>

<div class="foot">QUANT MONITOR · v3 · read-only</div>

<script>
const $ = id => document.getElementById(id);
const SYM_COLORS = {BTC:"#f7931a", ETH:"#627eea", SOL:"#14f195"};
const KLINE_CONTRACTS = {BTC:"BTC_USDT", ETH:"ETH_USDT", SOL:"SOL_USDT"};
const klineState = {}; // {BTC:{chart, series, priceEl, chgEl, firstPrice}, ...}

// ---------- K线初始化 ----------
function initKlines(){
  const host = $("kline-section");
  if (!host || host.children.length) return;
  const syms = ["BTC","ETH","SOL"];
  for (const sym of syms){
    const col = SYM_COLORS[sym];
    const cid = "k-"+sym;
    host.insertAdjacentHTML("beforeend",
      `<div class="k-card">
        <div class="kh">
          <div class="kn" style="color:${col}">${sym}</div>
          <div><span class="kp flat" id="kp-${sym}">—</span><span class="chg" id="kc-${sym}"></span></div>
        </div>
        <div class="k-canvas" id="${cid}"></div>
        <div class="k-sub"><span>FUTURES · 1m</span><span id="kt-${sym}">—</span></div>
      </div>`);
    const chart = LightweightCharts.createChart($(cid), {
      width: $(cid).clientWidth, height: 140,
      layout: { background:{type:"solid", color:"transparent"}, textColor:"#737373" },
      grid: { vertLines:{color:"#1a1a1a"}, horzLines:{color:"#1a1a1a"} },
      rightPriceScale: { borderColor:"#222", scaleMargins:{top:0.1, bottom:0.1} },
      timeScale: { borderColor:"#222", timeVisible:true, secondsVisible:false, rightOffset:2, barSpacing:6 },
      crosshair: { mode:0, vertLine:{color:"#333"}, horzLine:{color:"#333"} },
    });
    const series = chart.addCandlestickSeries({
      upColor:"#4ade80", downColor:"#f87171",
      borderUpColor:"#4ade80", borderDownColor:"#f87171",
      wickUpColor:"#4ade80", wickDownColor:"#f87171",
    });
    klineState[sym] = { chart, series, priceEl:$("kp-"+sym), chgEl:$("kc-"+sym), firstPrice:null };
  }
  // resize 自适应
  window.addEventListener("resize", () => {
    for (const sym of syms){
      const c = klineState[sym];
      if (c && c.chart){
        const el = $("k-"+sym);
        c.chart.applyOptions({ width: el.clientWidth });
      }
    }
  });
}

// ---------- 拉 Gate.io 合约 K 线 ----------
async function fetchKlines(sym){
  try {
    const c = KLINE_CONTRACTS[sym];
    const url = `https://api.gateio.ws/api/v4/futures/usdt/candlesticks?contract=${c}&interval=1m&limit=120`;
    const res = await fetch(url);
    if (!res.ok) return null;
    const arr = await res.json();
    if (!Array.isArray(arr) || !arr.length) return null;
    // Gate 返回 [{t, o, h, l, c, v}, ...] 注意是最新在前还是最旧在前？要确认
    // 先按时间排序升序
    arr.sort((a,b) => Number(a.t) - Number(b.t));
    return arr.map(x => ({
      time: Math.floor(Number(x.t)) + 8*3600,
      open: parseFloat(x.o), high: parseFloat(x.h),
      low: parseFloat(x.l), close: parseFloat(x.c),
    }));
  } catch(e){ return null; }
}

async function refreshKlines(){
  for (const sym of ["BTC","ETH","SOL"]){
    const data = await fetchKlines(sym);
    const st = klineState[sym];
    if (!data || !st) continue;
    st.series.setData(data);
    const last = data[data.length-1];
    const first = data[0];
    if (!st.firstPrice) st.firstPrice = first.open; // 首次基准价
    const p = last.close;
    const pct = st.firstPrice ? (p - st.firstPrice)/st.firstPrice*100 : 0;
    st.priceEl.textContent = p.toLocaleString("en-US", {minimumFractionDigits: p<100?2:0, maximumFractionDigits: p<100?4:2});
    st.priceEl.className = "kp " + (pct>0?"up":pct<0?"dn":"flat");
    st.chgEl.textContent = (pct>=0?"+":"") + pct.toFixed(2) + "%";
    const _td = new Date(last.time*1000);
    const _pad = (n) => n.toString().padStart(2,'0');
    $("kt-"+sym).textContent = `${_pad(_td.getUTCHours())}:${_pad(_td.getUTCMinutes())}:${_pad(_td.getUTCSeconds())}`;
  }
}

const SYM_COLORS_FALLBACK = {BTC:"btc", ETH:"eth", SOL:"sol"};
const fmtUSD = (n, d=2) => {
  if (!isFinite(n)) return "$—";
  return (n<0?"-":"") + "$" + Math.abs(n).toLocaleString("en-US", {minimumFractionDigits:d, maximumFractionDigits:d});
};

// === 模式切换 ===
(function initMode(){
  const urlMode = new URLSearchParams(location.search).get("mode");
  const saved   = localStorage.getItem("quant_mode");
  const mode    = (urlMode || saved || "paper_local").toLowerCase();
  localStorage.setItem("quant_mode", mode);
})();

function switchMode(mode){
  localStorage.setItem("quant_mode", mode);
  const url = new URL(location.href);
  url.searchParams.set("mode", mode);
  history.replaceState(null, "", url);
  refreshAll();
}

async function refreshAll(){
  try {
    const s = await fetch("/api/state?mode=" + (localStorage.getItem("quant_mode") || "paper_local")).then(r => r.json());
    renderHead(s); renderSyms(s);
  } catch(e){ /* ignore */ }
  try {
    renderTrades(await fetch("/api/trades?mode=" + (localStorage.getItem("quant_mode") || "paper_local")).then(r => r.json()));
  } catch {}
  try {
    renderEquity(await fetch("/api/equity?mode=" + (localStorage.getItem("quant_mode") || "paper_local")).then(r => r.json()));
  } catch {}
  try {
    renderLogs(await fetch("/api/logs?n=60").then(r => r.json()));
  } catch {}
}
refreshAll(); setInterval(refreshAll, 5000);
// K线：DOM ready 后 init + 立即拉一次 + 30s 刷新
window.addEventListener("DOMContentLoaded", () => {
  initKlines();
  refreshKlines();
  setInterval(refreshKlines, 30000);
});
// 如果 DOM 已经 ready（script 在底部），直接跑
if (document.readyState !== "loading"){ initKlines(); refreshKlines(); setInterval(refreshKlines, 30000); }

function renderHead(s){
  if (s.error){ $("hb").textContent="waiting state.json"; $("pulse").className="pulse off";
    document.getElementById("sym-cards").innerHTML =
      `<div class="sec" style="color:#fca5a5">${s.error}</div>`; return; }
  // 模式
  const m = (s.mode || s.mon_mode || "PAPER_LOCAL").toUpperCase();
  $("mode-paper").style.display = "";  // always show both, highlighted below
  $("mode-real").style.display  = "";
  // Highlight active one, dim the other
  const activeMode = m.includes("REAL") ? "real" : "paper_local";
  $("mode-paper").style.opacity = (activeMode==="paper_local") ? "1" : "0.35";
  $("mode-paper").style.borderStyle = (activeMode==="paper_local") ? "solid" : "dashed";
  $("mode-real").style.opacity  = (activeMode==="real") ? "1" : "0.35";
  $("mode-real").style.borderStyle  = (activeMode==="real") ? "solid" : "dashed";
  $("mode-paper").textContent = (s.broker ? s.broker : "PAPER_LOCAL");
  $("mode-real").textContent  = "REAL";
  // 心跳
  $("pulse").className = "pulse " + (s.heartbeat_alive?"":"off");
  $("hb").textContent = (s.heartbeat_alive ? "LIVE ":"⚠ ") + s.heartbeat_age_s + "s";
  $("eq").textContent   = fmtUSD(s.equity);
  $("peak").textContent = fmtUSD(s.peak);
  const dd = s.dd_pct||0;
  const ddEl = $("dd"); ddEl.textContent = dd.toFixed(2) + "%";
  ddEl.className = "v dd " + (dd>=20?"bad":(dd>=10?"bad":""));
  const u = s.unrealized_pnl||0, r = s.realized_pnl||0;
  const up = $("upl"); up.textContent = (u>=0?"+":"") + fmtUSD(u);
  up.className = "v " + (u>=0?"up":"dn");
  $("pnl-fee").innerHTML =
    `<span class="${r>=0?'up':'dn'}">${(r>=0?'+':'')+fmtUSD(r)}</span>` +
    `<span style="color:#737373">| FEE </span><span>—</span>`;
}

function fmtNum(n, d=2, d2=null){
  if (n==null || !isFinite(n)) return "—";
  if (Math.abs(n) >= 1000) return Number(n).toLocaleString("en-US",{maximumFractionDigits: d2||0});
  return Number(n).toFixed(d);
}

function renderSyms(s){
  if (s.error) return;
  const syms = Object.keys(s.positions || {});
  const host = $("sym-cards"); host.innerHTML = "";
  for (const sym of syms){
    const pos = s.positions[sym];
    const sig = s.signals[sym] || {};
    const pct = s.upl_pct && s.upl_pct[sym];
    const pending = (s.pending && s.pending[sym]) || [];
    host.insertAdjacentHTML("beforeend", symCard(sym, pos, sig, pct, pending));
  }
}
function symCard(sym, pos, sig, pct, pending){
  const c = (SYM_COLORS[sym]||"");
  // 方向标签：LONG / SHORT（2 个，激活状态由 allow_buy / allow_sell 控制）
  let longTag, shortTag;
  if (sig && sig.allow_buy)   longTag  = `<span class="tag-sm long">LONG</span>`;
  else                        longTag  = `<span class="tag-sm flat">LONG</span>`;
  if (sig && sig.allow_sell) shortTag = `<span class="tag-sm short">SHORT</span>`;
  else                        shortTag = `<span class="tag-sm flat">SHORT</span>`;
  // 策略子名
  const sub = "";
  const skipList = (sig && sig.skips && sig.skips.length) ? sig.skips : [];
  const orders   = (sig && sig.orders) ? sig.orders : 0;
  let ordersHtml = "(no orders)";
  if (orders && orders.length){
    ordersHtml = orders.map(o => {
      const d = (o.direction>0) ? "LONG" : "SHORT";
      const dColor = o.direction>0 ? "#4ade80" : "#f87171";
      const priceStr = fmtNum(o.price, o.price<100 ? 4 : 2);
      const slStr = o.sl_price ? `<span style="color:#f87171">SL ${fmtNum(o.sl_price, o.sl_price<100 ? 4 : 2)}</span>` : "";
      const tpStr = o.tp_price ? `<span style="color:#4ade80">TP ${fmtNum(o.tp_price, o.tp_price<100 ? 4 : 2)}</span>` : "";
      const rStr = o.R && o.R > 0 ? `<span style="color:#fbbf24">R ${fmtNum(o.R, 2)}</span>` : "";
      return `<div style="display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;line-height:1.7">
        <span style="color:${dColor};font-weight:700">${d}</span>
        <span style="font-weight:600">@ ${priceStr}</span>
        ${slStr} ${tpStr} ${rStr}
      </div>`;
    }).join("");
  } else if (skipList.length){
    ordersHtml = "FILTERED:\n  " + skipList.map(x=>"• "+x).join("\n  ");
  }
  const closeNum = sig && sig.close ? sig.close : 0;
  const close  = fmtNum(closeNum, closeNum < 100 ? 4 : 2);
  const Rnum   = sig && sig.R ? sig.R : 0;
  const R      = Rnum > 0 ? fmtNum(Rnum, 2) : "—";
  const ADXnum = sig && sig.ADX ? sig.ADX : 0;
  const ADX    = ADXnum > 0 ? fmtNum(ADXnum, 1) : "—";
  const RSI    = fmtNum(sig && sig.RSI, 0);
  // 真实 broker 已挂挂单
  let pendingHtml = `<div class="bk"><div class="h">PENDING · BROKER</div><div class="l">—</div></div>`;
  if (pending && pending.length){
    const rows = pending.map(o => {
      const d = (o.direction>0) ? `<span style="color:#4ade80;font-weight:700">LONG</span>` : `<span style="color:#f87171;font-weight:700">SHORT</span>`;
      const priceStr = fmtNum(o.price, o.price<100 ? 4 : 2);
      const slStr = o.sl_price ? `<span style="color:#f87171">SL ${fmtNum(o.sl_price, o.sl_price<100 ? 4 : 2)}</span>` : "";
      const tpStr = o.tp_price ? `<span style="color:#4ade80">TP ${fmtNum(o.tp_price, o.tp_price<100 ? 4 : 2)}</span>` : "";
      return `<div style="display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;line-height:1.7">
        ${d} @ <b>${priceStr}</b> ${slStr} ${tpStr}
      </div>`;
    }).join("");
    pendingHtml = `<div class="bk" style="border-color:rgba(250,204,21,0.4)"><div class="h" style="color:#fbbf24">PENDING · BROKER <span style="color:#9ca3af;font-weight:normal">${pending.length}</span></div><div class="l">${rows}</div></div>`;
  }
  // 持仓显示（参考 OKX/币安合约持仓面板: 3行×3列 整齐对齐, 去掉 R）
  let posHtml = `<div class="bk" style="border-color:rgba(34,197,94,0.4)"><div class="h" style="color:#4ade80">当前持仓</div><div class="l">空仓</div></div>`;
  if (pos){
    const entry = fmtNum(pos.entry_price, 2);
    const mark  = fmtNum(pos.mark_price || pos.exit_mark || pos.entry_price, 2);
    const sl    = fmtNum(pos.sl_price, 0);
    const tp    = fmtNum(pos.tp_price, 0);
    const qty   = fmtNum(pos.qty, 0);
    const dirColor = pos.direction > 0 ? "#4ade80" : "#f87171";
    const dirText  = pos.direction > 0 ? "LONG" : "SHORT";
    const pctStr = (pct!=null) ? ((pct>=0?'+':'') + Number(pct).toFixed(2) + "%") : "—";
    const pctCls = (pct||0) >= 0 ? "up" : "dn";
    const u = fmtNum(pos.upl_usd_est, 2);
    const uCls = (pos.upl_usd_est||0)>=0 ? "up" : "dn";
    const be = fmtNum(pos.breakeven || pos.entry_price, 2);
    posHtml =
      `<div class="bk pos-bk" style="border-color:rgba(34,197,94,0.4)">
        <div class="h" style="color:#4ade80;display:flex;justify-content:space-between;align-items:center">
          <span>当前持仓</span>
          <span style="color:${dirColor};font-size:12px;border:1px solid ${dirColor}55;padding:2px 8px;border-radius:4px;font-weight:700;letter-spacing:1px">${dirText}</span>
        </div>
        <div class="pos-grid">
          <div><div class="k">合约价值</div><div class="v">$${qty}</div></div>
          <div><div class="k">开仓价</div><div class="v">${entry}</div></div>
          <div><div class="k">数量</div><div class="v">${qty}</div></div>
          <div><div class="k">标记价</div><div class="v">${mark}</div></div>
          <div><div class="k">止损</div><div class="v dn">${sl}</div></div>
          <div><div class="k">止盈</div><div class="v up">${tp}</div></div>
          <div><div class="k">盈亏%</div><div class="v ${pctCls}">${pctStr}</div></div>
          <div><div class="k">未实现盈亏</div><div class="v ${uCls}">$${u}</div></div>
          <div><div class="k">保本价</div><div class="v">${be}</div></div>
        </div>
      </div>`;
  }
  return `<div class="sym">
    <div class="sym-h">
      <div><span class="n ${c}">${sym}</span> <span class="s">${sub}</span> ${longTag} ${shortTag}</div>
      <span class="s">${sig && (sig.orders && sig.orders.length) ? sig.orders.length + " orders" : (skipList.length?skipList.length+" filtered":"idle")}</span>
    </div>
    <div class="sym-kv">
      <div><div class="k">CLOSE</div><div class="v">${close}</div></div>
      <div><div class="k">R</div><div class="v">${R}</div></div>
      <div><div class="k">ADX</div><div class="v">${ADX}</div></div>
      <div><div class="k">RSI</div><div class="v">${RSI}</div></div>
    </div>
    ${pending && pending.length ? pendingHtml : `<div class="bk"><div class="h">ORDERS ${sig && sig.orders && sig.orders.length || 0}</div><div class="l">${ordersHtml}</div></div>`}
    ${posHtml}
  </div>`;
}

function renderTrades(rows){
  $("tr-n").textContent = rows.length + " rows";
  const host = $("tr-body");
  if (!rows.length){ host.innerHTML = `<tr><td class="pad" colspan="5">no trades yet</td></tr>`; return; }
  host.innerHTML = rows.slice(0,30).map(r => {
    const t = (r.type||"").toUpperCase();
    const d = (r.direction||r.side||"").toString().toUpperCase();
    const pnl = r.realized_pnl;
    const cls = pnl==null ? "" : (pnl>=0?"up":"dn");
    const pnlStr = pnl==null ? "—" : ((pnl>=0?"+":"") + "$" + Number(pnl).toFixed(2));
    const px = r.entry_price || r.exit_price || r.price || 0;
    return `<tr>
      <td>${(r.dt||"").slice(5,16)}</td>
      <td><b>${r.symbol||""}</b></td>
      <td>${t}${d?"·"+d:""}</td>
      <td>${fmtNum(px,2)}</td>
      <td class="${cls}">${pnlStr}</td>
    </tr>`;
  }).join("");
}

async function renderDD(pts){
  const c = $("dd-chart"); if (!c) return;
  const W = c.clientWidth, H = c.clientHeight || 100;
  if (W<=2){ requestAnimationFrame(()=>renderDD(pts||[])); return; }
  const dpr = window.devicePixelRatio||1;
  c.width = W*dpr; c.height = H*dpr;
  const ctx = c.getContext("2d"); ctx.scale(dpr,dpr); ctx.clearRect(0,0,W,H);
  if (!pts || pts.length < 2){
    ctx.fillStyle="#525252"; ctx.font="10px sans-serif";
    ctx.fillText("DD — waiting…", 6, H/2+4); return;
  }
  let peak = 0;
  const ddPts = pts.map(p => {
    peak = Math.max(peak, p.equity);
    const dd = peak > 0 ? ((peak - p.equity)/peak)*100 : 0;
    return { ts: p.ts, dd };
  });
  let maxDD = Math.max(...ddPts.map(p=>p.dd));
  if (maxDD < 2.0) maxDD = 2.0;
  // --- ALIGNMENT WITH EQUITY: same padX=44, same right-edge W-4 ---
  const padX = 44;
  const rightEdge = W - 4;
  const drawW = rightEdge - padX;
  const padBot = 18;
  // --- DD-specific: 0% BASELINE IN THE MIDDLE ---
  const yCenter = H / 2;   // ← 0% 基线在正中间
  const yBottom = H - padBot;
  ctx.fillStyle="#ef4444"; ctx.font="9px Consolas, monospace";
  $("dd-n").textContent = "max=" + maxDD.toFixed(2) + "%";
  // horizontal 0% baseline — light gray dashed
  ctx.strokeStyle="#3f3f46"; ctx.lineWidth=1; ctx.setLineDash([3,3]);
  ctx.beginPath(); ctx.moveTo(padX, yCenter); ctx.lineTo(rightEdge, yCenter); ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle="#3f3f46"; ctx.font="9px Consolas, monospace";
  ctx.fillText("0%", 2, yCenter+3);
  // top of DD area is yCenter — no curve goes above it
  // bottom labels
  ctx.fillText(maxDD.toFixed(2)+"%", 2, yBottom+3);
  // DD curve — 0% at center, maxDD at bottom
  ctx.strokeStyle="#ef4444"; ctx.lineWidth=1.2; ctx.beginPath();
  ddPts.forEach((p,i)=>{
    const x = padX + drawW*(i/(ddPts.length-1));
    const y = yCenter + (yBottom - yCenter)*(p.dd/Math.max(maxDD,0.001));
    i===0 ? ctx.moveTo(x,y) : ctx.lineTo(x,y);
  });
  ctx.stroke();
  // fill area from curve up to 0% baseline
  ctx.lineTo(rightEdge, yCenter); ctx.lineTo(padX, yCenter); ctx.closePath();
  const g = ctx.createLinearGradient(0, yCenter, 0, yBottom);
  g.addColorStop(0, "rgba(239,68,68,0.0)");
  g.addColorStop(1, "rgba(239,68,68,0.18)");
  ctx.fillStyle = g; ctx.fill();
  // X time labels (same padX/rightEdge as Equity)
  const N = ddPts.length;
  const fmtTs = (ts) => {
    const d = new Date(ts*1000 + 28800000);
    return `${d.getUTCHours().toString().padStart(2,'0')}:${d.getUTCMinutes().toString().padStart(2,'0')}`;
  };
  ctx.fillStyle="#525252"; ctx.font="9px Consolas, monospace"; ctx.textAlign="center";
  for (let t=0; t<5; t++){
    const idx = Math.round(t*(N-1)/4);
    const x = padX + drawW*(idx/(N-1));
    ctx.fillText(fmtTs(ddPts[idx].ts), x, H-4);
  }
  ctx.textAlign="start";
}
function renderEquity(pts){
  const c = $("eq-chart"); const W = c.clientWidth, H = c.clientHeight || 170;
  const dpr = window.devicePixelRatio||1;
  c.width = W*dpr; c.height = H*dpr;
  const ctx = c.getContext("2d"); ctx.scale(dpr,dpr); ctx.clearRect(0,0,W,H);
  if (pts.length < 3){ ctx.fillStyle="#525252"; ctx.font="11px sans-serif";
    ctx.fillText("waiting more equity points...", 10,20); return; }
  const eqs = pts.map(p=>p.equity);
  const base = pts[0].equity;
  const peakEq = Math.max(...eqs);
  const lowEq = Math.min(...eqs);
  const upRoom = Math.max(peakEq - lowEq, base * 0.005) * 0.6;
  const lowRoom = Math.max(peakEq - lowEq, base * 0.005) * 0.6;
  const mx = peakEq + upRoom;
  const mn = lowEq - lowRoom;
  const rng = mx - mn;
  const padX=44, padY=14, padBot=20;
  ctx.fillStyle="#525252"; ctx.font="10px Consolas, monospace";
  ctx.fillText("$"+Math.round(mx).toLocaleString(), 2, padY+3);
  ctx.fillText("$"+Math.round(mn).toLocaleString(), 2, H-padBot+3);
  // X-axis sparse time labels (BJ)
  const N = pts.length;
  if (N >= 2) {
    const fmtTs = (ts) => {
      const d = new Date(ts*1000 + 28800000);
      const hh = d.getUTCHours().toString().padStart(2,'0');
      const mm = d.getUTCMinutes().toString().padStart(2,'0');
      const today = new Date(); today.setUTCHours(0,0,0,0);
      const isToday = d.getUTCFullYear()===today.getUTCFullYear() && d.getUTCMonth()===today.getUTCMonth() && d.getUTCDate()===today.getUTCDate();
      return isToday ? `${hh}:${mm}` : `${(d.getUTCMonth()+1).toString().padStart(2,'0')}-${d.getUTCDate().toString().padStart(2,'0')} ${hh}:${mm}`;
    };
    for (let t=0; t<5; t++) {
      const idx = Math.round(t*(N-1)/4);
      const x = padX + (W-padX-4)*(idx/(N-1));
      ctx.fillStyle="#525252"; ctx.font="10px Consolas, monospace"; ctx.textAlign="center";
      ctx.fillText(fmtTs(pts[idx].ts), x, H-4);
      ctx.strokeStyle="rgba(38,38,38,0.4)"; ctx.lineWidth=1;
      ctx.beginPath(); ctx.moveTo(x, padY); ctx.lineTo(x, H-padBot); ctx.stroke();
    }
    ctx.textAlign="start";
  }
  // grid
  ctx.strokeStyle="#1f1f1f"; ctx.lineWidth=1;
  ctx.beginPath(); ctx.moveTo(padX,H-padBot); ctx.lineTo(W-4,H-padBot); ctx.stroke();
  // BASE baseline (guaranteed in range: mn < base < mx)
  const yBase = padY + (H-padY-padBot)*(1 - (base-mn)/rng);
  ctx.strokeStyle = "rgba(100,116,139,0.5)";
  ctx.setLineDash([4, 3]);
  ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(padX, yBase); ctx.lineTo(W-padX, yBase); ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle = "#64748b"; ctx.font = "10px Consolas, monospace";
  ctx.fillText("BASE $" + Math.round(base).toLocaleString(), W - padX - 90, yBase - 4);
  // peak equity dashed line
  if (peakEq > base) {
    const yPeak = padY + (H-padY-padBot)*(1 - (peakEq-mn)/rng);
    ctx.strokeStyle = "rgba(245,158,11,0.45)";
    ctx.setLineDash([3, 3]);
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(padX, yPeak); ctx.lineTo(W-padX, yPeak); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = "#f59e0b"; ctx.font = "10px Consolas, monospace";
    ctx.fillText("PEAK $" + Math.round(peakEq).toLocaleString(), padX + 4, yPeak - 4);
  }
  // curve
  ctx.strokeStyle="#22c55e"; ctx.lineWidth=1.5; ctx.beginPath();
  pts.forEach((p,i)=>{
    const x = padX + (W-padX-4)*(i/(pts.length-1));
    const y = padY + (H-padY-padBot)*(1 - (p.equity-mn)/rng);
    i===0 ? ctx.moveTo(x,y) : ctx.lineTo(x,y);
  }); ctx.stroke();
  // fill
  const g = ctx.createLinearGradient(0,0,0,H);
  g.addColorStop(0,"rgba(34,197,94,0.22)"); g.addColorStop(1,"rgba(34,197,94,0.02)");
  ctx.lineTo(W-4, H-padBot); ctx.lineTo(padX, H-padBot);
  ctx.closePath(); ctx.fillStyle = g; ctx.fill();
}
window.addEventListener("resize", ()=>{ renderEquity(window.__lastEq||[]) });
// 保存最近权益用于resize
const _oldRe = renderEquity;
renderEquity = async function(pts){
  window.__lastEq = pts; await _oldRe(pts);
  try { renderDD(pts); } catch(e){}
};

function renderLogs(r){
  const box = $("log-box");
  if (!r || !r.lines || !r.found){
    box.textContent = r && r.error ? ("log error: "+r.error) : (r && r.found===false ? "no log yet" : "loading…");
    $("log-n").textContent = "—"; return;
  }
  const data = r.lines;
  // 简单着色: HEARTBEAT 绿 / ERROR|FAIL|WARN 红 / signal 灰
  box.innerHTML = data.map(ln => {
    let c = "#a3a3a3";
    if (/HEARTBEAT/i.test(ln) || /\[HEARTBEAT\]/.test(ln)) c = "#22c55e";
    else if (/ERROR|FAIL|WARN|DD=|CRIT/i.test(ln)) c = "#ef4444";
    else if (/signal:/.test(ln)) c = "#737373";
    else if (/order|OPEN|CLOSE|fill/i.test(ln)) c = "#60a5fa";
    return `<span style="color:${c}">${ln.replace(/[<>]/g, m=>m==="<"?"&lt;":"&gt;")}</span>`;
  }).join("\n");
  $("log-n").textContent = `${data.length}/${r.total||"?"}`;
}
</script>
</body>
</html>
"""

@app.route("/")
def index():
    return Response(INDEX_HTML, mimetype="text/html")

def main():
    print("="*64, flush=True)
    print(f"📱 Quant 极简手机仪表盘 v3 (只读 · 无Token · 无控制)")
    print(f"   地址      :  http://{FLASK_HOST}:{FLASK_PORT}")
    print(f"   state.json: {STATE_JSON}")
    print(f"   mode      : {_MODE_LABEL}")
    print(f"   Server酱  : {'✅ 已配置' if SERVER_CHAN_SENDKEY else '未配置 (不影响监控)'}")
    print(f"   DD阈值    : warn={DD_WARN_PCT*100:.0f}%  crit={DD_CRIT_PCT*100:.0f}%")
    print("="*64, flush=True)
    threading.Thread(target=_alert_loop, daemon=True).start()
    app.run(host=FLASK_HOST, port=FLASK_PORT, debug=False, use_reloader=False, threaded=True)

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=FLASK_HOST)
    ap.add_argument("--port", type=int, default=FLASK_PORT)
    a = ap.parse_args()
    FLASK_HOST, FLASK_PORT = a.host, a.port
    main()

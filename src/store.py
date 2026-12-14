#!/usr/bin/env python3
"""SQLite WAL storage, config/hooks, process/version helpers & read-only legacy migrator."""
import contextlib, ctypes, functools, json, os, re, sqlite3, sys, time, uuid
from datetime import datetime, timezone
from pathlib import Path
POOL_KEYS, _KS = ("gemini_5h", "gemini_weekly", "claude_gpt_5h", "claude_gpt_weekly"), ("g5", "gw", "c5", "cw")
VALID_RATE_PRESETS, HOOK_KEY = ("none", "ultra_5x", "ultra_20x"), "antigravity-quota-tracker"
_LOCAL_TZ, _APP_VER = datetime.now().astimezone().tzinfo, {"ts": 0.0, "info": None}
_APP_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?:\.\d+)?\].*Starting app \(v([^)]+)\)", re.M)
_TCOLS = ("conv_uuid,start_ts,end_ts,ws_id,model_id,status,term_reason,app_ver,invocations,"
          "in_tok,cr_tok,out_tok,billed_steps,compactions,step_start,step_end,flags,step_models,pools")
_MCOLS = "ts,ok,g5,gw,c5,cw,dg5,dgw,dc5,dcw,idle_sec,local_active,r_g5,r_gw,r_c5,r_cw,events,poll_gap,flags"
_Q19, _MUPD, _jd = ",".join("?" * 19), ",".join(f"{c}=excluded.{c}" for c in _MCOLS.split(",")[1:]), lambda x: json.dumps(x, separators=(",", ":"))
_SCHEMA = """PRAGMA page_size=1024; PRAGMA auto_vacuum=INCREMENTAL; PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA busy_timeout=3000;
CREATE TABLE IF NOT EXISTS models(id INTEGER PRIMARY KEY,name TEXT UNIQUE); CREATE TABLE IF NOT EXISTS workspaces(id INTEGER PRIMARY KEY,name TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS turns(id INTEGER PRIMARY KEY,conv_uuid TEXT,start_ts REAL,end_ts REAL,ws_id INT,model_id INT,status TEXT,term_reason TEXT,
app_ver TEXT,invocations INT,in_tok INT,cr_tok INT,out_tok INT,billed_steps INT,compactions INT,step_start INT,step_end INT,flags INT,step_models TEXT,
pools TEXT); CREATE INDEX IF NOT EXISTS idx_turns_end_ts ON turns(end_ts); CREATE INDEX IF NOT EXISTS idx_turns_conv ON turns(conv_uuid);
CREATE TABLE IF NOT EXISTS monitor(ts REAL PRIMARY KEY,ok INT,g5 REAL,gw REAL,c5 REAL,cw REAL,dg5 REAL,dgw REAL,dc5 REAL,dcw REAL,
  idle_sec REAL,local_active INT,r_g5 INT,r_gw INT,r_c5 INT,r_cw INT,events TEXT,poll_gap REAL,flags INT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sync_cursor(conv_uuid TEXT PRIMARY KEY,mtime_ns INT,size INT,byte_offset INT,last_step_idx INT,ws_id INT) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_sc_m ON sync_cursor(mtime_ns,size,byte_offset,ws_id); PRAGMA temp_store=MEMORY;
CREATE TABLE IF NOT EXISTS active_turns(conv_uuid TEXT PRIMARY KEY,ws_id INT,ws_path TEXT,model_id INT,transcript_path TEXT,
  start_step_idx INT,start_offset INT,start_ts REAL,invocations INT,start_quota TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY,val TEXT NOT NULL) WITHOUT ROWID; INSERT OR IGNORE INTO kv VALUES('_tcnt','0'),('_mcnt','0');
CREATE TRIGGER IF NOT EXISTS tr_ta AFTER INSERT ON turns BEGIN UPDATE kv SET val=CAST(val AS INT)+1 WHERE key='_tcnt'; END;
CREATE TRIGGER IF NOT EXISTS tr_td AFTER DELETE ON turns BEGIN UPDATE kv SET val=CAST(val AS INT)-1 WHERE key='_tcnt'; END;
CREATE TRIGGER IF NOT EXISTS tr_ma AFTER INSERT ON monitor BEGIN UPDATE kv SET val=CAST(val AS INT)+1 WHERE key='_mcnt'; END;
CREATE TRIGGER IF NOT EXISTS tr_md AFTER DELETE ON monitor BEGIN UPDATE kv SET val=CAST(val AS INT)-1 WHERE key='_mcnt'; END;"""
_env = lambda k: (os.environ.get(k) or "").strip()
get_db_path = lambda data_dir=None: os.path.join(data_dir or get_data_dir(), "usage.db")
get_data_dir = lambda: os.path.expanduser(v) if (v := _env("AGY_USAGE_DATA_DIR")) else os.path.join(
    os.path.expanduser((os.environ.get("LOCALAPPDATA") if os.name == "nt" else (os.environ.get("XDG_DATA_HOME") or "~/.local/share")) or "~"), "agy-usage")
def get_brain_dir() -> str:
    if "AGY_BRAIN_DIR" in os.environ:
        return os.path.expanduser(v) if (v := _env("AGY_BRAIN_DIR")) else ""
    rs = [os.path.join(os.path.expanduser(v), "brain") for k in ("ANTIGRAVITY_APP_DATA_DIR", "ANTIGRAVITY_EXECUTABLE_DATA_DIR") if (v := _env(k))]
    return next((p for p in rs if os.path.isdir(p)), rs[0] if rs else os.path.join(os.path.expanduser("~/.gemini/antigravity"), "brain"))
def get_hooks_json_path() -> str:
    c = str(Path(__file__).resolve().parents[2])
    fb = c if os.path.isfile(os.path.join(c, "plugin.json")) else "~/.gemini/config/plugins/usage-monitor"
    return os.path.expanduser(v) if (v := _env("AGY_HOOKS_JSON_PATH")) else os.path.join(os.path.expanduser(_env("AGY_USAGE_PLUGIN_DIR") or fb), "hooks.json")
def atomic_write_text(path: str, content: str, retries: int = 5) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(tmp := f"{path}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp").write_text(content, encoding="utf-8")
    for i in range(max(1, int(retries)) if os.name == "nt" else 1):
        with contextlib.suppress(PermissionError):
            return os.replace(tmp, path)
        time.sleep(0.02 * (i + 1))
    raise PermissionError(Path(tmp).unlink(missing_ok=True) or path)
_write_json = lambda p, o: atomic_write_text(p, json.dumps(o, indent=2, ensure_ascii=False) + "\n")
def _jload(s: str, is_path: bool = False):
    with contextlib.suppress(Exception):
        return json.loads(Path(s).read_text("utf-8", "replace") if is_path else s)
_read_json = lambda path: _jload(path, True)
def _parse_iso(s):
    if isinstance(s, str) and s.strip():
        with contextlib.suppress(Exception):
            return datetime.fromisoformat(re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], s.strip().replace("Z", "+00:00"), count=1))
parse_iso_epoch = lambda iso_str: dt.timestamp() if (dt := _parse_iso(iso_str)) is not None else None
parse_local_naive = lambda iso_str: None if (dt := _parse_iso(iso_str)) is None else (dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt)
epoch_to_utc_iso = functools.lru_cache(256)(lambda ep: "" if ep is None else datetime.fromtimestamp(float(ep), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
epoch_to_local_iso = lambda ep: "" if ep is None else datetime.fromtimestamp(float(ep), _LOCAL_TZ).isoformat(timespec="seconds")
def repair_mojibake_text(text: str) -> str:
    with contextlib.suppress(OSError, UnicodeEncodeError, UnicodeDecodeError):
        if text and isinstance(text, str) and not text.isascii() and not os.path.exists(text) and len(r := text.encode("gbk").decode("utf-8")) < len(text):
            return r if any("\u4e00" <= c <= "\u9fff" for c in r) and r.encode("utf-8").decode("gbk") == text else text
    return text
def _win_proc(pid, fn):
    with contextlib.suppress(Exception):
        if int(pid) > 0 and (h := (k := ctypes.windll.kernel32).OpenProcess(0x1000, False, int(pid))):
            return (fn(k, h), k.CloseHandle(h))[0]
def is_pid_alive(pid: int) -> bool:
    try:
        return (bool(_win_proc(pid, lambda k, h: k.GetExitCodeProcess(h, ctypes.byref(c := ctypes.c_ulong(0))) and c.value == 259))
                if os.name == "nt" else (int(pid) > 0 and (os.kill(int(pid), 0) or True)))
    except OSError as e:
        return isinstance(e, PermissionError)
def get_process_creation_time(pid: int):
    ft = [ctypes.c_uint64(0) for _ in range(4)]
    return ft[0].value if os.name == "nt" and _win_proc(pid, lambda k, h: k.GetProcessTimes(h, *(ctypes.byref(x) for x in ft))) else None
is_parent_alive = lambda parent_pid, parent_ctime=None: (
    int(parent_pid) > 1 and is_pid_alive(parent_pid)
    and (parent_ctime is None or os.name != "nt" or (cur := get_process_creation_time(parent_pid)) is None or int(cur) == int(parent_ctime)))
def detect_antigravity_app_version() -> dict:
    if _APP_VER["info"] is not None and (time.time() - _APP_VER["ts"]) < 60.0:
        return _APP_VER["info"]
    b = "~/Library/Logs" if sys.platform == "darwin" else (_env("APPDATA") or "~") if os.name == "nt" else (_env("XDG_CONFIG_HOME") or "~/.config")
    lp = Path(os.path.expanduser(b), "Antigravity", "main.log" if sys.platform == "darwin" else "logs/main.log")
    es = _APP_RE.findall(lp.read_text("utf-8", "replace")) if lp.is_file() else []
    cur = es[-1][1].strip() if es else ""
    s = next((es[i][0] for i in range(len(es) - 1, -1, -1) if es[i][1].strip() == cur and (i == 0 or es[i - 1][1].strip() != cur)), "")
    ts = datetime.strptime(s, "%Y-%m-%d %H:%M:%S").timestamp() if s else None
    return _APP_VER.update(ts=time.time(), info={"version": cur, "sinceTs": ts, "sinceIso": s}) or _APP_VER["info"]
def is_current_app_version_row(row: dict, app_ver_info) -> bool:
    ver, rv, st = str((app_ver_info or {}).get("version") or "").strip(), str((row or {}).get("appVersion") or "").strip(), (app_ver_info or {}).get("sinceTs")
    return (not ver or rv == ver) if (not ver or rv) else (
        st is None or float((row or {}).get("startTs") or (row or {}).get("ts") or parse_iso_epoch((row or {}).get("endIso")) or 0.0) >= float(st))
normalize_tracking_since = lambda raw: (
    "" if (not (s := str(raw or "").strip()) or s.lower() in ("none", "null", "clear", "off", "all"))
    else datetime.strptime(s[:10], "%Y-%m-%d").strftime("%Y-%m-%d"))
def load_config(data_dir=None) -> dict:
    c = {"ratePreset": "none", "trackingSince": "", **(r if isinstance(r := _read_json(os.path.join(data_dir or get_data_dir(), "config.json")), dict) else {})}
    c["ratePreset"], ts = (c["ratePreset"] if c.get("ratePreset") in VALID_RATE_PRESETS else "none"), ""
    with contextlib.suppress(ValueError):
        ts = normalize_tracking_since(c.get("trackingSince"))
    return {**c, "trackingSince": ts}
def save_config(cfg: dict, data_dir=None) -> dict:
    base = load_config(data_dir=data_dir)
    if "ratePreset" in cfg and (p := str(cfg["ratePreset"] or "none").strip()) not in VALID_RATE_PRESETS:
        raise ValueError(f"Invalid rate preset: {p!r}")
    base.update({k: (str(cfg[k] or "none").strip() if k == "ratePreset" else normalize_tracking_since(cfg[k]))
                 for k in ("ratePreset", "trackingSince") if k in cfg})
    return _write_json(os.path.join(data_dir or get_data_dir(), "config.json"), {k: v for k, v in base.items() if k != "trackingSince" or v}) or base
get_hook_enabled = lambda hooks_json_path=None: isinstance(
    r := _read_json(hooks_json_path or get_hooks_json_path()), dict) and isinstance(h := r.get(HOOK_KEY), dict) and h.get("enabled", True) is not False
def set_hook_enabled(enable: bool, hooks_json_path=None) -> bool:
    if not isinstance(c := _read_json(p := hooks_json_path or get_hooks_json_path()), dict) or HOOK_KEY not in c:
        return False
    return _write_json(p, {**c, HOOK_KEY: {**c[HOOK_KEY], "enabled": bool(enable)}}) or bool(enable)
init_db = lambda conn: conn.executescript(_SCHEMA)
def open_db(db_path=None) -> sqlite3.Connection:
    c = (Path(p := db_path or get_db_path()).parent.mkdir(parents=True, exist_ok=True), sqlite3.connect(p, timeout=3.0))[1]
    return (init_db(c) if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='kv'").fetchone() else
            c.executescript("PRAGMA busy_timeout=3000; PRAGMA temp_store=MEMORY; PRAGMA synchronous=NORMAL;")) and None or c
def _intern(c: sqlite3.Connection, tbl: str, val: str) -> int:
    return c.execute(f"INSERT OR IGNORE INTO {tbl}(name) VALUES(?)", (val,)) and int(c.execute(f"SELECT id FROM {tbl} WHERE name=?", (val,)).fetchone()[0])
intern_model = lambda conn, name: _intern(conn, "models", str(name or "auto").strip() or "auto")
intern_workspace = lambda conn, name: _intern(conn, "workspaces", repair_mojibake_text(str(name or "-").strip()) or "-")
load_dicts = lambda conn: (dict(conn.execute("SELECT id,name FROM models")), dict(conn.execute("SELECT id,name FROM workspaces")))
get_kv = lambda conn, key, default=None: r[0] if (r := conn.execute("SELECT val FROM kv WHERE key=?", (key,)).fetchone()) is not None else default
set_kv = lambda conn, key, val: conn.execute("INSERT INTO kv(key,val) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET val=excluded.val", (key, str(val)))
def get_db_version(conn: sqlite3.Connection):
    kv, q = dict(conn.execute("SELECT key,val FROM kv WHERE key IN ('_tcnt','_mcnt')")), lambda s: conn.execute(s).fetchone()[0]
    return (int(kv.get("_tcnt") or q("SELECT COUNT(*) FROM turns")), int(q("SELECT COALESCE(MAX(id),0) FROM turns")),
            int(kv.get("_mcnt") or q("SELECT COUNT(*) FROM monitor")), float(q("SELECT COALESCE(MAX(ts),0.0) FROM monitor")))
def _turn_tuple(r: dict, m_fn, w_fn, sfn=None):
    tok, ps = (r["tokens"] if isinstance(r.get("tokens"), dict) else {}), (r["pools"] if isinstance(r.get("pools"), dict) else {})
    e_ts = float(r["ts"] if r.get("ts") is not None else (r.get("end_ts") or parse_iso_epoch(r.get("endIso")) or 0.0))
    s_ts = float(r["startTs"] if r.get("startTs") is not None else (r.get("start_ts") or parse_iso_epoch(r.get("startIso")) or e_ts))
    m, ws = str(r.get("model") or "auto").strip() or "auto", repair_mojibake_text(str(r.get("workspace") or "-").strip()) or "-"
    fl = (int(r.get("flags") or 0) | (8 * bool(r.get("preReservationSuspected")))
          | sum(b * (int(tok.get(k) or 0) > 0) for b, k in ((1, "searchWebCalls"), (2, "errorSteps"), (4, "subagentCalls"))))
    sm = r.get("stepModels") if isinstance(r.get("stepModels"), dict) else (sfn(r.get("tokenSteps"), m) if sfn else None)
    sm_d = {str(m_fn(k)): [v["count"], v["input"], v["cacheRead"], v["output"], v.get("compactions", 0)] for k, v in sm.items()} if sm else None
    parr = [[p.get("start"), p.get("end"), round(float(p.get("delta") or 0), 6), int(bool(p.get("reset"))), int(round(ep)) if
             (ep := p.get("resetsEp") if p.get("resetsEp") is not None else parse_iso_epoch(p.get("resetsAt"))) is not None else None]
            if isinstance(p := ps.get(pk), dict) and (p.get("start") is not None or p.get("end") is not None) else None for pk in POOL_KEYS]
    cid = str(r.get("conv_uuid") or r.get("conversationUuid") or r.get("conversationId") or "").strip()
    return (cid, s_ts, e_ts, w_fn(ws), m_fn(m), str(r.get("status") or "ok"), str(r.get("terminationReason") or r.get("term_reason") or ""),
            str(r.get("appVersion") or r.get("app_ver") or ""), int(r.get("invocations") or 1), int(r.get("in_tok", tok.get("input", 0)) or 0),
            int(r.get("cr_tok", tok.get("cacheRead", 0)) or 0), int(r.get("out_tok", tok.get("output", 0)) or 0),
            int(r.get("billedSteps", r.get("billed_steps", tok.get("billedSteps", 0))) or 0), int(r.get("compactions", tok.get("compactions", 0)) or 0),
            r.get("stepStart", r.get("step_start", tok.get("stepStart"))), r.get("stepEnd", r.get("step_end", tok.get("stepEnd"))), fl,
            _jd(sm_d) if sm_d else None, _jd(parr) if any(parr) else None)
def insert_turn(conn: sqlite3.Connection, row: dict) -> int:
    sfn = __import__("collector").split_steps_by_model if (not isinstance(row.get("stepModels"), dict) and row.get("tokenSteps")) else None
    tup = _turn_tuple(row, lambda m: intern_model(conn, m), lambda w: intern_workspace(conn, w), sfn)
    return int(conn.execute(f"INSERT INTO turns({_TCOLS}) VALUES({_Q19})", tup).lastrowid)
def _mon_tuple(r: dict):
    res, rep, ok = r.get("resets") or {}, r.get("resetsEp") or {}, int(bool(r.get("ok")))
    ts = float(r["ts"] if r.get("ts") is not None else (parse_iso_epoch(r.get("iso")) or 0.0))
    ri = lambda k: (int(round(ep)) if (v := rep.get(k) if rep.get(k) is not None else res.get(k)) not in (None, "")
                    and (ep := v if isinstance(v, (int, float)) else parse_iso_epoch(v)) is not None else None)
    nz = lambda k: None if (r.get(k) is None or abs(float(r.get(k))) <= 1e-9) else float(r.get(k))
    evs, fl = r.get("events"), int(r.get("flags") or 0) | int(bool(r.get("changed"))) | (2 if r.get("billingMode") == "paygo" else 0)
    ev_s = "|".join(str(e) for e in evs) if isinstance(evs, list) and evs else (evs if isinstance(evs, str) and evs else None)
    return (ts, ok, *(nz(k) if ok else None for k in _KS), *(nz("d" + k) for k in _KS), r.get("idleSec", r.get("idle_sec")),
            int(r.get("localActive", r.get("local_active", 0)) or 0), *(ri(k) for k in _KS), ev_s, r.get("pollGap", r.get("poll_gap")), fl)
insert_monitor = lambda conn, row: conn.execute(f"INSERT INTO monitor({_MCOLS}) VALUES({_Q19}) ON CONFLICT(ts) DO UPDATE SET {_MUPD}", _mon_tuple(row))
def query_turns(conn: sqlite3.Connection, since_ts=None) -> list:
    ms, ws, w, el, eu, jl = *load_dicts(conn), (" WHERE end_ts >= ?" if since_ts is not None else ""), epoch_to_local_iso, epoch_to_utc_iso, json.loads
    return [{"id": r[0], "conv_uuid": r[1], "startTs": r[2], "ts": r[3], "startIso": el(r[2]), "endIso": el(r[3]), "workspace": ws.get(r[4], "-"),
             "model": ms.get(r[5], "auto"), "status": r[6], "terminationReason": r[7], "appVersion": r[8], "invocations": r[9], "in_tok": r[10],
             "cr_tok": r[11], "out_tok": r[12], "billedSteps": r[13], "compactions": r[14], "stepStart": r[15], "stepEnd": r[16], "flags": r[17],
             "stepModels": {ms.get(int(k), "auto"): dict(zip(("count", "input", "cacheRead", "output", "compactions"), v)) for k, v in jl(r[18]).items()}
             if r[18] else None, "pools": {pk: {"start": s[0], "end": s[1], "delta": s[2], "reset": bool(s[3]), "resetsAt": eu(s[4]), "resetsEp": s[4]}
             for pk, s in zip(POOL_KEYS, jl(r[19])) if s} if r[19] else {}}
            for r in conn.execute(f"SELECT id,{_TCOLS} FROM turns{w} ORDER BY end_ts,start_ts,id", (float(since_ts),) if w else ())]
def query_monitor(conn: sqlite3.Connection, since_ts=None) -> list:
    w, el, eu = (" WHERE ts >= ?" if since_ts is not None else ""), epoch_to_local_iso, epoch_to_utc_iso
    return [{"ts": r[0], "iso": el(r[0]), "ok": bool(r[1]), **{k: float(r[2 + i] or 0.0) for i, k in enumerate(_KS)},
             **{"d" + k: r[6 + i] or 0.0 for i, k in enumerate(_KS)}, "idleSec": r[10], "localActive": r[11], "pollGap": r[17], "changed": bool(r[18] & 1),
             "events": r[16].split("|") if r[16] else [], "billingMode": "paygo" if (r[18] & 2) else "",
             "resets": {k: eu(r[12 + i]) for i, k in enumerate(_KS)}, "resetsEp": {k: r[12 + i] for i, k in enumerate(_KS)}}
            for r in conn.execute(f"SELECT {_MCOLS} FROM monitor{w} ORDER BY ts", (float(since_ts),) if w else ())]
def _iter_jsonl(path: str):
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            yield from (o for ln in f if ln.strip() and isinstance(o := _jload(ln), dict))
def migrate_legacy_jsonl(data_dir=None, db_path=None) -> dict:
    lp, mp, sp = (os.path.join(dd := data_dir or get_data_dir(), n) for n in ("ledger.jsonl", "monitor.jsonl", "transcript_sync_state.json"))
    fsig = lambda p: (os.stat(p).st_size, os.stat(p).st_mtime_ns) if os.path.isfile(p) else (0, 0)
    with contextlib.closing(open_db(db_path or get_db_path(dd))) as conn:
        if get_kv(conn, "legacy_migrated_sig") == (sig := f"{fsig(lp)}|{fsig(mp)}"):
            return {"skipped": True, "turns": 0, "monitor": 0, "cursors": 0}
        (mc, wc), sfn = ({v: k for k, v in d.items()} for d in load_dicts(conn)), __import__("collector").split_steps_by_model
        gid = lambda d, fn, k: d[k] if k in d else d.setdefault(k, fn(conn, k))
        seen, tb, mstep, ws_map = {(r[0], round(r[1], 3), round(r[2], 3)) for r in conn.execute("SELECT conv_uuid,start_ts,end_ts FROM turns")}, [], {}, {}
        for o in _iter_jsonl(lp):
            t = _turn_tuple(o, lambda s: gid(mc, intern_model, s), lambda s: gid(wc, intern_workspace, s), sfn)
            t[15] is not None and mstep.__setitem__(t[0], max(mstep.get(t[0], -1), int(t[15]))) or (t[3] and t[0] and ws_map.__setitem__(t[0], t[3]))
            (k := (t[0], round(t[1], 3), round(t[2], 3))) not in seen and not seen.add(k) and tb.append(t)
        mb = [_mon_tuple(o) for o in _iter_jsonl(mp)]
        cb = [(str(c), int(p[0]), int(p[1]), int(p[1]), mstep.get(str(c), -1), ws_map.get(str(c), 0))
              for c, p in ((_read_json(sp) or {}).get("files") or {}).items() if isinstance(p, list) and len(p) == 2]
        with conn:
            for s, r in ((f"INSERT INTO turns({_TCOLS}) VALUES({_Q19})", tb), (f"INSERT OR IGNORE INTO monitor({_MCOLS}) VALUES({_Q19})", mb),
                         ("INSERT OR IGNORE INTO sync_cursor VALUES(?,?,?,?,?,?)", cb)):
                conn.executemany(s, r)
            set_kv(conn, "legacy_migrated_sig", sig) and conn.execute("DELETE FROM kv WHERE key LIKE 'dash:%'")
        return conn.execute("PRAGMA wal_checkpoint(TRUNCATE)") and {"skipped": False, "turns": len(tb), "monitor": len(mb), "cursors": len(cb)}

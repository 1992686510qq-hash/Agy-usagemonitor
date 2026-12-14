#!/usr/bin/env python3
"""Antigravity Usage Monitor v2 Sidecar daemon & Extensions Web UI HTTP server."""
import contextlib, json, os, signal, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
fcntl, msvcrt = (__import__("fcntl"), None) if os.name != "nt" else (None, __import__("msvcrt"))
(SRC_DIR := os.path.dirname(os.path.realpath(__file__))) not in sys.path and sys.path.insert(0, SRC_DIR)
import collector, store
TICK_SEC, SYNC_SEC, WATCH_SEC = 60.0, 300.0, 5.0
ST = {"stop": threading.Event(), "lock": threading.Lock(), "mon": {}, "dash": {}, "tick_ts": 0.0, "tick_iso": "",
      "sync_ts": 0.0, "port": 0, "tok": "", "preload": b"// preload unavailable\n", "ppid": 0, "pct": None, "sct": None, "watch": False}
_HTTPServer = type("_HTTPServer", (ThreadingHTTPServer,), {"allow_reuse_address": True, "daemon_threads": True})
_os_lock = lambda fh, lock: (fcntl.flock(fh.fileno(), (fcntl.LOCK_EX | fcntl.LOCK_NB) if lock else fcntl.LOCK_UN) if fcntl is not None else
    ((lock and fh.seek(0, os.SEEK_END) == 0 and fh.write(b"\0")), fh.seek(0), msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK if lock else msvcrt.LK_UNLCK, 1)))
def _try_lock(path: str):
    try:
        _os_lock(fh := open(path, "a+b"), True)
        return fh
    except OSError:
        locals().get("fh") and fh.close()
_has_takeover = lambda: (isinstance(o := store._read_json(os.path.join(store.get_data_dir(), "sidecar_takeover.json")), dict)
    and 0 < (rp := int(o.get("requestedByPid") or 0)) != os.getpid() and (time.time() - float(o.get("ts") or 0.0)) <= 30.0 and store.is_pid_alive(rp))
def _acquire_lock(bind_port: int):
    os.makedirs(dd := store.get_data_dir(), exist_ok=True)
    pid, (lp, rp, tp) = os.getpid(), (os.path.join(dd, n) for n in ("sidecar_daemon.lock", "sidecar_runtime.json", "sidecar_takeover.json"))
    def _clr(o=None):
        with contextlib.suppress(OSError):
            os.path.isfile(tp) and (o is None or int((store._read_json(tp) or {}).get("requestedByPid") or 0) == o) and os.unlink(tp)
    _wait = lambda n: next((_clr(pid) or fh for _ in range(n) if time.sleep(0.2) is None and (fh := _try_lock(lp)) is not None), None)
    if (fh := _try_lock(lp)) is not None:
        return _clr() or fh
    old, mng = store._read_json(rp) or {}, any(store._env(k) for k in ("ANTIGRAVITY_SIDECAR_WEB_PORT", "ANTIGRAVITY_SIDECAR_UI_TOKEN"))
    opid, oport, oppid = int(old.get("pid") or 0), int(old.get("port") or 0), int(old.get("parentPid") or 0)
    dead = oppid > 0 and not store.is_parent_alive(oppid, old.get("parentCtime"))
    if not (dead or (mng and opid != pid and ((oppid > 0 and oppid != ST["ppid"]) or (bind_port > 0 and oport > 0 and oport != bind_port)))):
        return print(f"[sidecar] active instance (pid={opid}, port={oport}) running; exiting.", file=sys.stderr)
    with contextlib.suppress(Exception):
        store._write_json(tp, {"requestedByPid": pid, "parentPid": ST["ppid"], "ts": round(time.time(), 3)})
    if (fh := _wait(20)) is None and 0 < opid != pid and store.is_pid_alive(opid) and (os.name != "nt" or (
            (sct := old.get("selfCtime")) and store.get_process_creation_time(opid) == int(sct))):
        with contextlib.suppress(OSError):
            os.kill(opid, signal.SIGTERM)
        fh = _wait(10)
    return fh if fh is not None else _clr(pid)
def _load_preload_js() -> bytes:
    with contextlib.suppress(OSError):
        ps = [store.Path(os.path.expanduser(store._env(k) if k else "~/.gemini/antigravity"), "lib", "node_modules", "sidecar_sdk", "preload.js")
              for k in ("ANTIGRAVITY_APP_DATA_DIR", "ANTIGRAVITY_EXECUTABLE_DATA_DIR", "") if not k or store._env(k)]
        return next((p.read_bytes() for p in ps if p.is_file()), b"// preload unavailable\n")
    return b"// preload unavailable\n"
def _get_live_snap(fresh: bool = False):
    with ST["lock"]:
        snap, ts = ST["mon"].get("live_snap"), float(ST["mon"].get("live_ts") or 0.0)
    if new_s := (None if (not fresh and snap and time.time() - ts <= 15.0) else collector.fetch_ls_quota(timeout_sec=4.0)):
        with ST["lock"]:
            ST["mon"].update(live_snap=new_s, live_ts=time.time())
    return new_s or snap
def _serve_dashboard(window: str, recent: int, live: bool) -> bytes:
    with contextlib.closing(store.open_db()) as conn:
        cfg, lsnap = store.load_config(), (_get_live_snap(False) if live else None)
        ckey = (window, recent, live, store.get_db_version(conn), cfg["ratePreset"], cfg["trackingSince"], int(time.time() // 60),
                collector.get_live_overlay_sig(conn, time.time() - 8.0 * 86400.0), (lsnap or {}).get("updatedAt", ""))
        if (hit := ST["dash"].get(ckey)) is not None:
            return hit
        res = __import__("engine").build_dashboard_payload(window=window, recent_n=recent, live=live, live_snap=lsnap, conn=conn)
        body = (json.dumps(res, ensure_ascii=False) + "\n").encode("utf-8")
        ST["dash"] = {**(ST["dash"] if len(ST["dash"]) < 8 else {}), ckey: body}
        return body
class SidecarHandler(BaseHTTPRequestHandler):
    log_message = lambda self, *a: None
    _json = lambda self, c, o: self._send(c, (json.dumps(o, ensure_ascii=False) + "\n").encode("utf-8"), "application/json; charset=utf-8")
    _err = lambda self, c, e: self._json(c, {"ok": False, "error": e})
    _authed = lambda self, p: (not ST["tok"]) or (self.headers.get("x-sidecar-token") or (parse_qs(p.query).get("token") or [""])[0]) == ST["tok"]
    _dash = lambda self, w, r, l: self._run(lambda: self._send(200, _serve_dashboard(str(w or "24h"), int(r or 25), l), "application/json; charset=utf-8"))
    def _send(self, code: int, body: bytes, ctype: str):
        with contextlib.suppress(OSError):
            self.send_response(code)
            [self.send_header(k, v) for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"))]
            self.end_headers() or self.wfile.write(body)
    def _run(self, fn):
        try:
            fn()
        except Exception as e:
            self._err(500, str(e))
    def do_GET(self):
        p, qs = (parsed := urlparse(self.path)).path, parse_qs(parsed.query)
        if p in ("/", "/index.html", "/ui.html", "/preload.js"):
            b, ct = (ST["preload"], "application/javascript") if p == "/preload.js" else (__import__("dashboard_ui").DASHBOARD_HTML.encode(), "text/html")
            return self._send(200, b, f"{ct}; charset=utf-8")
        if p == "/health":
            return self._json(200, {"ok": True, "pid": os.getpid(), "parentPid": ST["ppid"], "watchParent": ST["watch"],
                                    "port": ST["port"], "lastTickIso": ST["tick_iso"], "syncIntervalSec": int(SYNC_SEC), "webUi": True})
        if p == "/quota":
            return self._json(200, s) if (s := _get_live_snap((qs.get("fresh") or [""])[0] in ("1", "true"))) else self._err(503, "ls_quota_unavailable")
        if p == "/api/dashboard":
            return self._dash((qs.get("window") or ["24h"])[0], (qs.get("recent") or ["25"])[0],
                              (qs.get("live") or ["1"])[0].lower() not in ("0", "false", "no")) if self._authed(parsed) else self._err(401, "unauthorized")
        self._err(404, "not_found")
    def do_POST(self):
        if not self._authed(parsed := urlparse(self.path)):
            return self._err(401, "unauthorized")
        n = min(int(self.headers.get("Content-Length") or 0), 1048576)
        data = r if isinstance(r := (store._jload(self.rfile.read(n).decode("utf-8", errors="replace")) if n > 0 else {}), dict) else {}
        if parsed.path == "/api/dashboard":
            return self._dash(data.get("window"), data.get("recent"), bool(data.get("live", True)))
        if parsed.path != "/api/action":
            return self._err(404, "not_found")
        self._run(lambda: self._json(200, (__import__("engine").perform_action(str(data.get("action") or ""), data), ST.__setitem__("dash", {}))[0]))
_stop_srv = lambda srv: (ST["stop"].set(), threading.Thread(target=srv.shutdown, daemon=True).start())
def _ticker_loop(server):
    with contextlib.closing(store.open_db()) as conn:
        jobs = (("sync_ts", SYNC_SEC, lambda: collector.sync_untracked_transcripts(conn=conn)),
                ("tick_ts", TICK_SEC, lambda: ST.__setitem__("tick_iso", str((collector.run_monitor_tick(conn, ST["mon"]) or {}).get("iso") or ""))))
        while not ST["stop"].is_set():
            if (ST["watch"] and not store.is_parent_alive(ST["ppid"], ST["pct"])) or _has_takeover():
                return _stop_srv(server)
            for tk, iv, fn in jobs:
                if ST[tk] <= 0.0 or time.time() - ST[tk] >= iv:
                    with contextlib.suppress(Exception):
                        fn()
                    ST[tk] = time.time()
            ST["stop"].wait(WATCH_SEC)
def main():
    ov, mng = store._env("AGY_SIDECAR_WATCH_PARENT").lower(), any(store._env(k) for k in ("ANTIGRAVITY_SIDECAR_WEB_PORT", "ANTIGRAVITY_SIDECAR_UI_TOKEN"))
    ST.update(ppid=os.getppid(), pct=store.get_process_creation_time(os.getppid()), sct=store.get_process_creation_time(os.getpid()),
              watch=False if ov in ("0", "false", "no", "off") else (True if ov in ("1", "true", "yes", "on") else mng),
              tok=store._env("ANTIGRAVITY_SIDECAR_UI_TOKEN"), preload=_load_preload_js())
    if not (lock_fh := _acquire_lock(bind_port := int(pe) if (pe := store._env("ANTIGRAVITY_SIDECAR_WEB_PORT")).isdigit() else 0)):
        return
    dd, sp, server = (d := store.get_data_dir()), os.path.join(d, "sidecar_runtime.json"), None
    with contextlib.suppress(Exception):
        any(os.path.isfile(os.path.join(dd, f)) for f in ("ledger.jsonl", "monitor.jsonl")) and store.migrate_legacy_jsonl(dd)
    try:
        ST["port"] = int((server := _HTTPServer(("127.0.0.1", bind_port), SidecarHandler)).server_address[1])
        store._write_json(sp, {"pid": os.getpid(), "port": ST["port"], "parentPid": ST["ppid"], "parentCtime": ST["pct"],
                               "selfCtime": ST["sct"], "webUi": True, "startedAt": store.epoch_to_local_iso(time.time())})
        print(f"[sidecar] listening on 127.0.0.1:{ST['port']}", flush=True)
        for sn, h in (("SIGPIPE", signal.SIG_IGN), ("SIGTERM", lambda *_: _stop_srv(server)), ("SIGINT", lambda *_: _stop_srv(server))):
            with contextlib.suppress(Exception):
                signal.signal(getattr(signal, sn), h)
        threading.Thread(target=_ticker_loop, args=(server,), name="agy-monitor-ticker", daemon=True).start()
        server.serve_forever(poll_interval=2.0)
    finally:
        ST["stop"].set() or (server and server.server_close())
        with contextlib.suppress(OSError):
            int((store._read_json(sp) or {}).get("pid") or 0) == os.getpid() and os.unlink(sp)
        with contextlib.suppress(OSError):
            _os_lock(lock_fh, False)
        lock_fh.close()
if __name__ == "__main__":
    main()

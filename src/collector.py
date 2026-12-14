#!/usr/bin/env python3
"""LS RPC quota client, 60s change-only monitor, byte-offset transcript sync & Hook handlers."""
import contextlib, json, os, re, time, urllib.request, store
CANONICAL_POOLS = ("gemini_5h", "gemini_weekly", "gemini_argon_5h", "gemini_argon_weekly", "claude_gpt_5h", "claude_gpt_weekly")
_3P, _3PB, _GEM = ("claude", "gpt", "o1", "o3", "o4"), ("3p", "claude", "gpt"), ("gemini", "carbon", "neon", "hydrogen")
_PK = (("g5", "gemini_5h"), ("gw", "gemini_weekly"), ("c5", "claude_gpt_5h"), ("cw", "claude_gpt_weekly"))
_MARKERS = ('"input_tokens"', '"cache_read_tokens"', '"output_tokens"', '"USER_INPUT"', '"tool_calls"', '"ERROR"', '"error"', '"CHECKPOINT"')
_BMAP = {"gemini_5h": ("gemini_5h", "gemini", "5h"), "gemini_weekly": ("gemini_weekly", "gemini", "weekly"),
         "3p_5h": ("claude_gpt_5h", "claude_gpt", "5h"), "3p_weekly": ("claude_gpt_weekly", "claude_gpt", "weekly")}
_is3p, _bdir = (lambda s: any(t in str(s or "").lower() for t in _3P)), (lambda d: store.get_brain_dir() if d is None else d)
_tp = lambda b, c="": os.path.join(b, str(c or ""), ".system_generated", "logs", "transcript.jsonl")
_is_seen = lambda x, r, w: any(a <= x["step"] <= b for a, b in r) or (x["ep"] is not None and any(a <= x["ep"] <= b for a, b in w))
_use_conn = lambda c: contextlib.closing(store.open_db()) if c is None else contextlib.nullcontext(c)
resolve_checkpoint_model = lambda exp, idx, fb="": next(
    (exp[j] for j in (*range(idx + 1, len(exp)), *range(idx - 1, -1, -1)) if exp[j] and not _is3p(exp[j])),
    fb.strip() if (fb and fb.strip() and not _is3p(fb)) else "auto")
def _assign_models(ds: list, fb: str = "") -> list:
    exp, lm = [str(s.get("model") or "").strip() for s in ds], ""
    return [(lm := m) if exp[i] else m for i, s in enumerate(ds) for m in (exp[i] or (
        resolve_checkpoint_model(exp, i, fb) if s.get("type") == "CHECKPOINT" else (lm or next((x for x in exp if x), "") or fb or "auto")),)]
def split_steps_by_model(steps: list, hook_model: str):
    ds, hm, groups = [s for s in (steps or []) if isinstance(s, dict)], str(hook_model or "auto").strip(), {}
    exp = [str(s.get("model") or "").strip() for s in ds]
    if ds and (any(exp) or (_is3p(hm) and any(s.get("type") == "CHECKPOINT" and not exp[i] for i, s in enumerate(ds)))):
        [groups.setdefault(sm, []).append(s) for sm, s in zip(_assign_models(ds, hm), ds)]
        groups = {} if len(groups) == 1 and next(iter(groups)) == hm else groups
    elif hm == "gemini-flash-worker-agy" and len(ds) >= 2:
        cut = next((k for k, (a, b) in enumerate(zip(ds, ds[1:]), 1) if "CHECKPOINT" not in (a.get("type"), b.get("type"))
                    and int(a.get("in") or 0) + int(a.get("cache") or 0) - int(b.get("in") or 0) - int(b.get("cache") or 0) > 15000), None)
        groups = {"gemini-pro-orchestrator": ds[:cut], "gemini-flash-worker-agy": ds[cut:]} if cut is not None else {}
    return {mk: {"count": len(sl), "input": sum(int(x.get("in") or 0) for x in sl), "cacheRead": sum(int(x.get("cache") or 0) for x in sl), "output":
            sum(int(x.get("out") or 0) for x in sl), "compactions": sum(x.get("type") == "CHECKPOINT" for x in sl)} for mk, sl in groups.items()} or None
def _classify_bucket(bid: str, grp: str = "", win=None):
    n, s = str(bid or "").strip().lower().replace("-", "_"), f"{bid or ''} {grp or ''}".lower().replace("-", "_")
    cad = win if win in ("5h", "weekly") else ("5h" if "_5h" in n else ("weekly" if "weekly" in n else "other"))
    slug, fam = re.sub(r"[^a-z0-9]+", "_", n).strip("_"), ("argon" if "argon" in s else (
        "claude_gpt" if any(t in s for t in _3PB) else ("gemini" if any(t in s for t in _GEM) else "other")))
    return ((f"gemini_argon_{cad}" if cad in ("5h", "weekly") else slug or "gemini_argon"), "argon", cad) if fam == "argon" else next(
        (v for k, v in _BMAP.items() if k in n), (slug or f"{fam}_{cad}", fam, cad))
def _parse_ls_quota(data):
    resp, pools = (data["response"] if isinstance(data, dict) and isinstance(data.get("response"), dict) else data), {}
    if not isinstance(resp, dict) or not isinstance(resp.get("groups"), list):
        return None
    for gl, b in ((str(g.get("displayName") or g.get("name") or g.get("id") or ""), b)
                  for g in resp["groups"] if isinstance(g, dict) for b in (g.get("buckets") or ()) if isinstance(b, dict)):
        raw = b["remainingFraction"] if b.get("remainingFraction") is not None else (b.get("remaining") or {}).get("remainingFraction")
        with contextlib.suppress(TypeError, ValueError):
            if (bid := str(b.get("bucketId") or "")) and raw is not None and not isinstance(raw, bool) and (rem := float(raw)) == rem:
                rem, (k, f, c) = max(0.0, min(1.0, rem)), _classify_bucket(bid, gl, b.get("window"))
                pools[k] = {"bucketId": bid, "groupLabel": gl, "family": f, "cadence": c, "usedPercent": round((1 - rem) * 100, 6),
                            "remainingPercent": round(rem * 100, 6), "resetsAt": str(b.get("resetTime") or ""),
                            "description": str(b.get("description") or ""), "disabled": b.get("disabled") is True}
    return {"source": "ls_rpc", "billingMode": "subscription" if pools else "unknown", "plan": "", "updatedAt": store.epoch_to_local_iso(time.time()),
            "pools": pools, "poolOrder": [k for k in CANONICAL_POOLS if k in pools] + sorted(k for k in pools if k not in CANONICAL_POOLS)}
def _http_json(url: str, data=None, hdrs=None, timeout: float = 4.0):
    with urllib.request.urlopen(urllib.request.Request(url, data, hdrs or {}, method="POST" if data is not None else "GET"), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="replace")) if r.status == 200 else None
def fetch_ls_quota(ls_addr=None, csrf_token=None, timeout_sec: float = 4.0, force_refresh: bool = True):
    addr, csrf, t, empty = ls_addr or os.environ.get("ANTIGRAVITY_LS_ADDRESS"), csrf_token or os.environ.get("ANTIGRAVITY_CSRF_TOKEN"), timeout_sec, None
    hdrs, base = {"Content-Type": "application/json", "x-codeium-csrf-token": csrf or ""}, f"http://{addr}/exa.language_server_pb.LanguageServerService/"
    for body, to in (([(b'{"forceRefresh":true}', t), (b"{}", min(1.0, t))] if force_refresh else [(b"{}", t)]) if (addr and csrf) else ()):
        with contextlib.suppress(Exception):
            if (p := _parse_ls_quota(_http_json(base + "RetrieveUserQuotaSummary", body, hdrs, to))) and p.get("pools"):
                return p
            empty = p if p is not None else empty
    with contextlib.suppress(Exception):
        if empty is not None and (st := _http_json(base + "GetUserStatus", b"{}", hdrs, min(2.0, t)) or {}):
            empty.update(plan=(tid := str(((st.get("userStatus") or {}).get("userTier") or {}).get("id") or "")),
                         billingMode="paygo" if tid == "agy-business-paygo-tier" else empty["billingMode"])
    return empty
def fetch_sidecar_quota(timeout_sec: float = 2.5, data_dir=None):
    i = store._read_json(os.path.join(data_dir or store.get_data_dir(), "sidecar_runtime.json")) or {}
    with contextlib.suppress(Exception):
        if 0 < (pid := int(i.get("pid") or 0)) != os.getpid() and (port := int(i.get("port") or 0)) > 0 and store.is_pid_alive(pid):
            return d if isinstance(d := _http_json(f"http://127.0.0.1:{port}/quota", timeout=timeout_sec), dict) and (
                d.get("pools") or d.get("billingMode") == "paygo") else None
def fetch_quota_best(timeout_sec: float = 4.0):
    t0, fns = time.time(), (lambda: fetch_ls_quota(timeout_sec=min(4.0, timeout_sec)), lambda: fetch_sidecar_quota(timeout_sec=min(4.5, timeout_sec)))
    return next((s for f in fns if (s := f()) and (s.get("pools") or s.get("billingMode") == "paygo")), None), int(round((time.time() - t0) * 1000))
_IDLE = {"d": "", "ts": 0.0, "fs": 0.0, "dm": 0, "all": set(), "hot": set(), "mx": 0.0}
def _set_idle(d, ts, rs, ex=(), full=False):
    ms, dm = [s.st_mtime for _, _, s in rs], (ds.st_mtime_ns if (ds := _stat(d)) else 0)
    return _IDLE.update(d=d, ts=ts, fs=ts if full else _IDLE["fs"], dm=dm, all={c for c, _, _ in rs} | set(ex),
                        hot={c for c, _, s in rs if ts - s.st_mtime <= 7200} | set(ex), mx=max(ms, default=0.0)) or ms
def _stat(p: str):
    with contextlib.suppress(OSError):
        return os.stat(p)
def _iter_transcripts(bdir: str, skip=(), keep=None, cut: float = 0.0):
    with contextlib.suppress(OSError), os.scandir(bdir or "") as it:
        yield from ((e.name, tp, st) for e in it if e.is_dir() and e.name not in skip
                    and (keep is None or e.name in keep or (ds := e.stat()).st_mtime >= cut or ds.st_ctime >= cut) and (st := _stat(tp := _tp(bdir, e.name))))
def get_local_idle(now_ts, brain_dir=None, extra=()):
    if _IDLE["d"] != (bdir := _bdir(brain_dir)) or abs(now_ts - _IDLE["ts"]) >= 600.0 or not _IDLE["all"]:
        ms = _set_idle(bdir, now_ts, list(_iter_transcripts(bdir)))
    else:
        if (dm := ds.st_mtime_ns if (ds := _stat(bdir)) else 0) != _IDLE["dm"]:
            with contextlib.suppress(OSError), os.scandir(bdir or "") as it:
                (_IDLE["all"].update(new := {e.name for e in it if e.is_dir()} - _IDLE["all"]), _IDLE["hot"].update(new), _IDLE.__setitem__("dm", dm))
        ms = (_IDLE["hot"].update(extra), [st.st_mtime for c in _IDLE["hot"] if (st := _stat(_tp(bdir, c)))])[1]
        _IDLE["mx"] = max(_IDLE["mx"], max(ms, default=0.0))
    return (round(max(0.0, now_ts - _IDLE["mx"]), 1), sum(now_ts - x <= 65.0 for x in ms)) if _IDLE["mx"] > 0 else (None, 0)
def run_monitor_tick(conn, mem: dict, now_ts=None, probe_fn=None) -> dict:
    now, (snap, _) = float(now_ts if now_ts is not None else time.time()), (probe_fn() if probe_fn else fetch_quota_best(6.0))
    idle, act = get_local_idle(now, extra=(r[0] for r in conn.execute("SELECT conv_uuid FROM active_turns")))
    if "recent_ok" not in mem:
        r25 = conn.execute("SELECT ts FROM monitor WHERE ok=1 ORDER BY ts DESC LIMIT 1 OFFSET 24").fetchone()
        rs = [r for r in store.query_monitor(conn, r25[0] if r25 else None) if r["ok"]][-25:]
        mem.update(recent_ok=rs, last_ok_ts=(t := rs[-1]["ts"] if rs else None), last_w=t or 0.0, last_ok=True if rs else None, post_chg=0, last_skip=None)
    pgap, last_w = (round(now - mem["last_ok_ts"], 3) if mem.get("last_ok_ts") else None), float(mem.get("last_w") or 0.0)
    rec = {**{p + k: 0.0 for p in ("", "d") for k in store._KS}, "ts": round(now, 3), "iso": store.epoch_to_local_iso(now), "ok": bool(snap),
           "idleSec": idle, "localActive": act, "pollGap": pgap, "events": [], "changed": False, "resets": dict.fromkeys(store._KS, ""),
           "resetsEp": dict.fromkeys(store._KS, None), "billingMode": "paygo" if (snap and snap.get("billingMode") == "paygo") else ""}
    sw, chg_ev = (mem.get("last_ok") is not bool(snap) or (now - last_w) >= 900.0), False
    if snap and rec["billingMode"] != "paygo":
        rev, pools = mem["recent_ok"][::-1], snap.get("pools") or {}
        st = next((i for i, r in enumerate(rev) if not any(e.startswith("stale_replica:") for e in r["events"])), len(rev))
        rst = st >= 2 and any(e.startswith("reset:") for o in rev[st : st + 5] for e in o["events"])
        prev = rev[0 if (not st or st >= 4 or st >= len(rev) or rst) else st] if rev else None
        for k, pk in _PK:
            cv, rs = round(float((p := pools.get(pk) or {}).get("usedPercent") or 0.0), 6), str(p.get("resetsAt") or "")
            rec[k], rec["resets"][k], rec["resetsEp"][k] = cv, rs, (int(round(ce)) if (ce := store.parse_iso_epoch(rs)) is not None else None)
            if prev is not None:
                pv, pe = float(prev.get(k) or 0.0), prev["resetsEp"].get(k)
                raw_d, stale = round(cv - pv, 6), (ce is not None and pe is not None and ce < pe - 120.0)
                if not stale and ce and pe is None and pv < 1.0:
                    ek = [(rr["resetsEp"].get(k), float(rr.get(k) or 0.0)) for rr in mem["recent_ok"]]
                    stale = any(not e and v < 1 and (m := max((x for x, _ in ek[:i] if x), default=0)) and abs(ce - m) <= 120 for i, (e, v) in enumerate(ek))
                r_ev = (pv > 3.0 and cv < 1.0 and pe and not ce) or (ce and pe and abs(ce - pe) > 120.0 and not stale and (pv > 1e-6 or cv > 1e-6))
                ev = f"stale_replica:{k}" if stale else (f"reset:{k}" if r_ev else (f"rollback:{k}({raw_d:+.4f}%)" if raw_d < -1e-6 else ""))
                rec["events"], rec["d" + k] = rec["events"] + ([ev] if ev else []), (0.0 if stale else (cv if r_ev else raw_d))
                rec["changed"] = rec["changed"] or (not stale and (abs(raw_d) > 1e-4 or r_ev))
        sw |= (chg_ev := rec["changed"] or bool(rec["events"])) or mem.get("post_chg", 0) > 0
    if sw:
        with conn:
            chg_ev and mem.get("last_skip") and mem["last_skip"]["ts"] > last_w + 90 and store.insert_monitor(conn, mem["last_skip"])
            store.insert_monitor(conn, rec)
    return mem.update(live_snap=snap or mem.get("live_snap"), live_ts=now if snap else mem.get("live_ts", 0.0), last_w=now if sw else last_w,
                      last_skip=None if sw else (rec if rec["ok"] else mem.get("last_skip")), last_ok_ts=now if rec["ok"] else mem.get("last_ok_ts"),
                      last_ok=rec["ok"], post_chg=(2 if chg_ev else max(0, mem.get("post_chg", 0) - 1)) if sw else mem.get("post_chg", 0),
                      recent_ok=(mem["recent_ok"] + [rec])[-25:] if (rec["ok"] and rec["billingMode"] != "paygo") else mem["recent_ok"]) or rec
def _scan_transcript(path: str, offset: int = 0):
    if not path or not os.path.isfile(path):
        return [], 0, 0
    with open(path, "rb") as bf:
        raw = (bf.seek(start := offset if 0 <= offset <= os.path.getsize(path) else 0), bf.read())[1]
    new_off, items, by_step, fl = start + (nl + 1 if (nl := raw.rfind(b"\n")) >= 0 else 0), [], {}, 0
    for o in (o for ln in raw[: new_off - start].decode("utf-8", errors="replace").splitlines()
              if any(mk in ln for mk in _MARKERS) and isinstance(o := store._jload(ln), dict) and o.get("step_index") is not None):
        with contextlib.suppress(TypeError, ValueError):
            si, err = int(o["step_index"]), str(o.get("status") or "").upper() == "ERROR" or bool(o.get("error"))
            tcs = {str(t.get("name") or t.get("tool") or "").strip().lower() for t in (o.get("tool_calls") or ()) if isinstance(t, dict)}
            fl |= (1 if "search_web" in tcs else 0) | (2 if err else 0) | (4 if "invoke_subagent" in tcs else 0)
            tv = (int(o.get("input_tokens") or 0), int(o.get("cache_read_tokens") or 0), int(o.get("output_tokens") or 0))
            it = {"step": si, "at": (at := str(o.get("created_at") or "").strip()), "ep": (ep := store.parse_iso_epoch(at)), "billed": (bl := any(tv)),
                  "type": str(o.get("type") or ""), "model": str(o.get("model") or "").strip(), "in": tv[0], "cache": tv[1], "out": tv[2]}
            p = items[pi] if (pi := by_step.get(si)) is not None else None
            if p is None or (at != p["at"] and not (not p["billed"] and bl and (ep is None or p["ep"] is None or abs(ep - p["ep"]) <= 60))):
                by_step.__setitem__(si, len(items)) or items.append(it)
            elif not p["billed"] and bl:
                items[pi] = it
    return items, new_off, fl
def _build_turn(cid, s_ep, e_ep, ws, model, status, term, steps, invs=None, flags=0, pools=None, app_ver="", split=True, _el=store.epoch_to_local_iso):
    return {"id": 0, "conv_uuid": cid, "startTs": round(s_ep, 3), "ts": round(e_ep, 3), "startIso": _el(s_ep), "endIso": _el(e_ep), "workspace": ws,
            "model": model, "status": status, "terminationReason": term, "appVersion": app_ver, "invocations": len(steps) if invs is None else invs,
            "in_tok": sum(x["in"] for x in steps), "cr_tok": sum(x["cache"] for x in steps), "out_tok": sum(x["out"] for x in steps), "flags": flags,
            "billedSteps": len(steps), "compactions": sum(x["type"] == "CHECKPOINT" for x in steps), "stepStart": steps[0]["step"] if steps else None,
            "stepEnd": steps[-1]["step"] if steps else None, "stepModels": split_steps_by_model(steps, model) if split else None, "pools": pools or {}}
_upsert_cursor = lambda c, cid, st, off, si, w: c.execute("REPLACE INTO sync_cursor VALUES(?,?,?,?,?,?)", (cid, st.st_mtime_ns, st.st_size, off, si, w))
def _dirty_transcripts(conn, bdir: str, min_age=None, cutoff_ts=None, skip=(), force: bool = False, cur_ts=None):
    now, cut = float(cur_ts if cur_ts is not None else time.time()), float(cutoff_ts - 60.0) if cutoff_ts else 0.0
    if cutoff_ts and not force:
        cs = {r[0]: r[1:] for r in conn.execute("SELECT conv_uuid,mtime_ns,size,byte_offset,0,ws_id FROM sync_cursor WHERE mtime_ns>=?", (int(cut * 1e9),))}
        rs = list(_iter_transcripts(bdir, skip, set(cs) | {r[0] for r in conn.execute("SELECT conv_uuid FROM active_turns")}, cut))
    else:
        cs, rs = {r[0]: r[1:] for r in conn.execute("SELECT * FROM sync_cursor")}, list(_iter_transcripts(bdir, skip))
        rs and _set_idle(bdir, now, rs, skip, full=True)
    return sorted([(cid, tp, st, cs.get(cid)) for cid, tp, st in rs
                   if (min_age is None or now - st.st_mtime >= min_age) and (not cutoff_ts or st.st_mtime >= cut)
                   and (force or not (c := cs.get(cid)) or c[0] != st.st_mtime_ns or c[1] != st.st_size)], key=lambda x: x[0])
def _conv_seen(conn, cid: str):
    rs = conn.execute("SELECT start_ts,end_ts,step_start,step_end,ws_id FROM turns WHERE conv_uuid=?", (cid,)).fetchall()
    return ([(int(a), int(b)) for _, _, a, b, _ in rs if a is not None and b is not None],
            [(s - 3.0, e + 3.0) for s, e, _, _, _ in rs], next((w for *_, w in reversed(rs) if w), 0))
def sync_untracked_transcripts(conn=None, brain_dir=None, min_age_sec=90.0, now_ts=None, stale_active_sec=3600.0, force_full=False) -> dict:
    bdir, cur_ts = _bdir(brain_dir), float(now_ts if now_ts is not None else time.time())
    if not bdir or not os.path.isdir(bdir):
        return {"addedTurns": 0, "addedSteps": 0, "scannedFiles": 0}
    with _use_conn(conn) as db:
        act = db.execute("SELECT conv_uuid,transcript_path,start_ts FROM active_turns").fetchall()
        stale = [(c,) for c, tp, s in act if cur_ts - float(s) >= stale_active_sec
                 and (not os.path.isfile(p := tp or _tp(bdir, c)) or cur_ts - os.path.getmtime(p) >= stale_active_sec)]
        stale and db.executemany("DELETE FROM active_turns WHERE conv_uuid=?", stale) and db.commit()
        skip, (_, wss) = {r[0] for r in act} - {r[0] for r in stale}, store.load_dicts(db)
        cut = (cur_ts - 86400.0) if (not force_full and _IDLE["d"] == bdir and _IDLE["fs"] > 0 and abs(cur_ts - _IDLE["fs"]) < 1800.0) else None
        added_t, added_s, dirty = 0, 0, _dirty_transcripts(db, bdir, min_age_sec, cut, skip, force_full, cur_ts)
        with db:
            for cid, tp, st, cur in dirty:
                items, new_off, fl = _scan_transcript(tp, 0 if (force_full or not cur or st.st_size < cur[2]) else cur[2])
                rngs, wins, wid = _conv_seen(db, cid)
                ws_n, uep, gs, pu, pe = wss.get((wid := wid or (cur[4] if cur else 0)), "-"), 0, [], None, None
                for x in items:
                    uep += x["type"] == "USER_INPUT"
                    if x["billed"] and not _is_seen(x, rngs, wins):
                        (not gs or pu is None or uep != pu or (pe is not None and x["ep"] is not None and x["ep"] - pe > 120)) and gs.append([])
                        pu, pe = uep, (gs[-1].append(x) or x["ep"])
                    elif x["billed"]:
                        pu = pe = None
                for eps, g in ((e, g) for g in gs if (e := [x["ep"] for x in g if x["ep"] is not None])):
                    m = next((x["model"] for x in reversed(g) if x["model"]), "auto")
                    store.insert_turn(db, _build_turn(cid, min(eps), max(eps), ws_n, m, "transcript_only", "TRANSCRIPT_SYNC", g, flags=fl))
                    added_t, added_s = added_t + 1, added_s + len(g)
                _upsert_cursor(db, cid, st, new_off, max((x["step"] for x in items if x["billed"]), default=cur[3] if cur else -1), wid)
        return {"addedTurns": added_t, "addedSteps": added_s, "scannedFiles": len(dirty)}
get_live_overlay_sig = lambda conn, cutoff_ts, brain_dir=None: ";".join(
    f"{c}:{st.st_mtime_ns}:{st.st_size}" for c, _, st, _ in _dirty_transcripts(conn, _bdir(brain_dir), cutoff_ts=cutoff_ts))
def collect_live_unrecorded_turns(conn, cutoff_ts: float, brain_dir=None) -> list:
    _, wss, out = *store.load_dicts(conn), []
    for cid, tp, st, c in _dirty_transcripts(conn, _bdir(brain_dir), cutoff_ts=cutoff_ts):
        if billed := [x for x in _scan_transcript(tp, c[2] if (c and 0 < c[2] <= st.st_size) else 0)[0] if x["billed"]]:
            rngs, wins, wid = _conv_seen(conn, cid)
            ws, by_hm = wss.get(wid or (c[4] if c else 0), "-"), {}
            for x, m in zip(billed, _assign_models(billed)):
                if ((ep := float(x["ep"] if x["ep"] is not None else st.st_mtime)) >= cutoff_ts or cutoff_ts <= 0) and not _is_seen(x, rngs, wins):
                    by_hm.setdefault((store.datetime.fromtimestamp(ep).strftime("%Y-%m-%d %H"), m), []).append((x, ep))
            out.extend({**_build_turn(cid, min(p[1] for p in g), max(p[1] for p in g), ws, m, "in_flight", "IN_FLIGHT_OVERLAY",
                                      [p[0] for p in g], split=False), "source": "live_transcript"} for (_, m), g in by_hm.items())
    return out
read_turn_steps = lambda conv_uuid, step_start=None, step_end=None, brain_dir=None: [
    {k: x[k] for k in ("step", "at", "type", "model", "in", "cache", "out")} for x in _scan_transcript(_tp(_bdir(brain_dir), conv_uuid), 0)[0]
    if x["billed"] and (step_start is None or x["step"] >= int(step_start)) and (step_end is None or x["step"] <= int(step_end))]
def _resolve_tp(payload: dict, cid: str) -> str:
    t = os.path.expanduser(tp) if (tp := str(payload.get("transcriptPath") or "")) else ""
    cs = ([t[:-21] + "transcript.jsonl", t] if t.endswith("transcript_full.jsonl") else ([t] if t else [])) + (
        [_tp(os.path.expanduser(a))] if (a := str(payload.get("artifactDirectoryPath") or "")) else []) + (
        [_tp(bd, cid)] if cid and cid != "default" and (bd := store.get_brain_dir()) else [])
    return next((p for p in cs if os.path.isfile(p)), cs[0] if cs else "")
def compute_pool_delta(sp, ep) -> dict:
    if not sp or not ep:
        return {"start": None, "end": None, "delta": 0.0, "reset": False, "resetsAt": ""}
    sv, ev, sr, er = float(sp.get("usedPercent") or 0.0), float(ep.get("usedPercent") or 0.0), sp.get("resetsAt") or "", ep.get("resetsAt") or ""
    rst = sv > 1e-5 and ((sr and er and sr != er) or (ev <= 0.1 and sr and not er) or (ev < sv - 1e-5))
    return {"start": round(sv, 6), "end": round(ev, 6), "delta": round(max(0.0, ev if rst else ev - sv), 6), "reset": bool(rst), "resetsAt": er}
def handle_pre_invocation(payload: dict, conn=None, probe_fn=None) -> None:
    with _use_conn(conn) as c, c:
        cid, now, mn = str(payload.get("conversationId") or "default"), time.time(), str(payload.get("modelName") or "")
        tp, r = _resolve_tp(payload, cid), c.execute("SELECT * FROM active_turns WHERE conv_uuid=?", (cid,)).fetchone()
        if r and (now - float(r[7])) < 2700.0:
            m = store.intern_model(c, mn) if mn and mn != "auto" else r[3]
            return c.execute("UPDATE active_turns SET invocations=?,model_id=?,transcript_path=? WHERE conv_uuid=?", (r[8] + 1, m, r[4] or tp, cid)) and None
        q = (probe_fn() if probe_fn else fetch_quota_best(4.5))[0] or {"source": "offline", "billingMode": "unknown", "plan": "", "pools": {}}
        ws_p = str((payload.get("workspacePaths") or [payload.get("cwd") or ""])[0]).rstrip("/\\")
        c.execute("REPLACE INTO active_turns VALUES(?,?,?,?,?,?,?,?,?,?)", (
            cid, store.intern_workspace(c, os.path.basename(ws_p) or "-"), ws_p, store.intern_model(c, mn or "auto"),
            tp, -1, os.path.getsize(tp) if tp and os.path.isfile(tp) else 0, now, 1, store._jd(q)))
def handle_stop(payload: dict, conn=None, probe_fn=None, settle_sec: float = 1.2):
    with _use_conn(conn) as c:
        if not (row := c.execute("SELECT * FROM active_turns WHERE conv_uuid=?", (cid := str(payload.get("conversationId") or "default"),)).fetchone()):
            return None
        _, ws_id, _, mid, tp0, _, s_off, s_ts, invs, sq_s = row
        c.execute("DELETE FROM active_turns WHERE conv_uuid=?", (cid,)) and c.commit()
        (on := (s_q := store._jload(sq_s or "") or {}).get("source") != "offline") and settle_sec > 0 and time.sleep(settle_sec)
        end_s, end_ts = ((probe_fn() if probe_fn else fetch_quota_best(4.5))[0]) or {}, time.time()
        term, tp = str(payload.get("terminationReason") or "NO_TOOL_CALL"), tp0 or _resolve_tp(payload, cid)
        items, new_off, fl = _scan_transcript(tp, int(s_off or 0))
        if settle_sec > 0 and on and sum(x["billed"] for x in items) < invs and term == "NO_TOOL_CALL":
            items, new_off, fl = time.sleep(0.4) or _scan_transcript(tp, int(s_off or 0))
        sp, ep = s_q.get("pools") or {}, end_s.get("pools") or {}
        deltas, steps = {k: compute_pool_delta(sp.get(k), ep.get(k)) for k in store.POOL_KEYS}, [x for x in items if x["billed"]]
        dur, g5, gw, (ms, ws) = max(0.0, end_ts - s_ts), deltas["gemini_5h"], deltas["gemini_weekly"], store.load_dicts(c)
        st = "long_gap" if dur > 900.0 and dur / max(1, invs) > 300.0 else ("window_reset" if any(d["reset"] for d in deltas.values()) else "ok")
        pr = g5["start"] is not None and gw["start"] is not None and not (g5["reset"] or gw["reset"]) and gw["delta"] - g5["delta"] * 0.25 >= 0.45
        ent = _build_turn(cid, s_ts, end_ts, ws.get(ws_id, "-"), str(payload.get("modelName") or ms.get(mid, "auto") or "auto"), st, term,
                          steps, invs, fl | (8 if pr else 0), deltas, (store.detect_antigravity_app_version() or {}).get("version") or "")
        with c:
            store.insert_turn(c, ent) and tp and os.path.isfile(tp) and _upsert_cursor(c, cid, os.stat(tp), new_off, steps[-1]["step"] if steps else -1, ws_id)
        return ent
handle_hook_event = lambda payload, conn=None, probe_fn=None, settle_sec=1.2: (
    {"decision": "stop"} if (ev := str((payload or {}).get("hookEventName") or "")) == "Stop" and (handle_stop(payload, conn, probe_fn, settle_sec) or True)
    else (handle_pre_invocation(payload, conn, probe_fn) or {} if ev == "PreInvocation" else {}))

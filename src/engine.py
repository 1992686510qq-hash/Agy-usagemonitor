#!/usr/bin/env python3
"""Core quota reconciliation, PR#4 rate calibration, PR#5 denoiser & dashboard engine."""
import base64, bisect, contextlib, functools, heapq, itertools, json, math, os, statistics, sys, zlib, _strptime, collector, store
from datetime import datetime, timedelta
VERSION, CEILING_CLAMP_PCT, DEFAULT_FIVE_H_RATIO, PRESET_SCALE = "2.0.0", 99.999, 4.0, {"ultra_5x": 1.0, "ultra_20x": 0.25}
POOL_KEYS, MON_KEYS, VALID_RATE_PRESETS = store.POOL_KEYS, ("g5", "gw", "c5", "cw"), store.VALID_RATE_PRESETS
_G5, _GW, _C5, _CW, _CG = *POOL_KEYS, "claude_gpt"
PRIORS = ((("gemini-4-carbon",), 2.0), (("gemini-pro-orchestrator",), 1.0), (("gemini-4-neon",), 0.5), (("gemini-4-hydrogen", "gemini-flash-worker-agy"), 0.25))
POOL_LABELS = {_G5: "Gemini 5h", _GW: "Gemini Weekly", "gemini_argon_5h": "Argon 5h", "gemini_argon_weekly": "Argon Weekly",
               _C5: "Claude/GPT 5h", _CW: "Claude/GPT Weekly"}
_OFF_LIVE = {"source": "offline", "billingMode": "offline", "plan": "", "ms": 0, "poolOrder": [], "pools": {}}
_RST_BAD, _pln, clear_caches = ("_mid_reset", "_false_reset", "_between_reset"), store.parse_local_naive, (_RAM := {}).clear
_f, _p = lambda d, k: float(d.get(k) or 0), lambda r, pk: (r.get("pools") or {}).get(pk) or {}
_r4, _r6, _pct = lambda v: round(float(v), 4), lambda v: round(float(v), 6), lambda a, b: round(100.0 * a / b, 1) if b > 1e-6 else 0.0
_ok_s, _near = lambda p: p.get("start") is not None and p.get("end") is not None, lambda a, b: a is not None and b is not None and abs(a - b) <= 120
_gt, _lt = lambda a, b: a is not None and b is not None and a > b + 120, lambda a, b: a is not None and b is not None and a < b - 120
fmt_tok = lambda n: f"{int(n or 0) / 1e6:.2f}M" if int(n or 0) >= 1e6 else (f"{int(n or 0) / 1e3:.1f}k" if int(n or 0) >= 1e3 else str(int(n or 0)))
short_model = lambda m: functools.reduce(lambda x, kv: x.replace(*kv), (("pro-orchestrator", "pro-orchestr"), ("flash-worker-agy", "flash-worker"),
    ("-medium", "-med"), ("-high", "-hi"), ("-low", "-lo"), ("-tiered", "-tier")),
    (s[9:] if (s := str(m or "-").strip()).startswith("gemini-4-") else s[7:] if s.startswith("gemini-") else s))[:16]
is_third_party_model = _is3p = functools.lru_cache(maxsize=256)(lambda m: any(k in str(m or "").lower() for k in ("claude", "gpt", "o1", "o3", "o4")))
_tok = lambda r: (int(r["in_tok"] or 0), int(r["cr_tok"] or 0), int(r["out_tok"] or 0), int(r.get("billedSteps") or 0), int(r.get("compactions") or 0))
def eq_input_1m(tok, m=None):
    i, c, o = (0, 0, 0) if not tok else (tok[:3] if isinstance(tok, tuple) else (_f(tok, "input"), _f(tok, "cacheRead"), _f(tok, "output")))
    return (i + (0.04 if (m and _is3p(m)) else 0.05) * c + (4.0 if (m and _is3p(m)) else 5.0) * o) / 1e6
_ep = lambda v: None if v in (None, "") else (float(v) if isinstance(v, (int, float)) else store.parse_iso_epoch(v))
_mts = lambda r: float(r["ts"]) if r.get("ts") is not None else (_ep(r.get("iso")) or 0.0)
_tep = lambda r, end=False: (float(r[k]) if r.get(k := "ts" if end else "startTs") is not None else _ep(r.get("endIso" if end else "startIso")))
_mep = lambda r, pk: float(ep) if (ep := (r.get("resetsEp") or {}).get(pk)) is not None else _ep((r.get("resets") or {}).get(pk))
_rep = lambda p: _ep(p["resetsEp"] if p.get("resetsEp") is not None else p.get("resetsAt"))
_pok = lambda p: bool(p and p.get("start") is not None and not any(p.get(f) for f in _RST_BAD)
    and all(p.get(k) is None or float(p[k]) < CEILING_CLAMP_PCT for k in ("start", "end")))
_valid_ok = lambda r: isinstance(r, dict) and (r.get("billingMode") == "paygo" or any((r.get("resets") or {}).values())
    or any(_f(r, k) > 0 for k in MON_KEYS) or any(v is not None for v in (r.get("resetsEp") or {}).values())
    or any(str(e).startswith(("reset:", "rollback:", "stale_replica:")) for e in (r.get("events") or ())))
_idle_f = lambda r: int(r.get("localActive") or 0) == 0 and r.get("idleSec") is not None and float(r["idleSec"]) > 180
_rmed = lambda v: None if not v else (m if (m := statistics.median(v)) is not None and (len(v) < 4 or (d := statistics.median(abs(x - m) for x in v)) <= 1e-9)
    else (statistics.median(q) if (q := [x for x in v if abs(x - m) <= max(3.5 * d, 0.02 * abs(m))]) else m))
_sm = lambda r: r["stepModels"] if (isinstance(r.get("stepModels"), dict) and r["stepModels"]) else (
    collector.split_steps_by_model(r["tokenSteps"], str(r.get("model") or "auto")) if r.get("tokenSteps") else None)
_parts = lambda r: (({k: v for k, v in bm.items() if k and k != "auto"} or bm) if (bm := _sm(r)) else {str(r.get("model") or "auto"): _tok(r)})
row_touches_pool = lambda r, pool: any(_is3p(m) == (pool == _CG) for m in _parts(r))
lookup_preset_model_rate = lambda m, rate_preset="none": (None if ((sc := PRESET_SCALE.get(str(rate_preset or "none"))) is None
    or not (ml := str(m or "").strip().lower())) else next((_r6(b * sc) for ps, b in PRIORS if any(ml == p or ml.startswith(p + "-") for p in ps)), None))
def resolve_model_rate(m, rates, rate_preset="none", at_ts=None, rate_schedules=None):
    m, fp = (s := str(m or "auto").strip()), ("-".join(s.split("-")[:3]) + "-") if len(s.split("-")) >= 3 else ""
    src = m if m in rates else (next((fp + t for t in ("high", "medium", "xhigh", "low", "lite") if fp + t in rates),
        next((k for k in sorted(rates) if k.startswith(fp)), "")) if fp else "")
    return (rates[src], src != m, src) if src else (
        (pr, True, f"preset:{rate_preset}") if (pr := lookup_preset_model_rate(m, rate_preset)) is not None else (None, False, ""))
def _turn_est(r, rates, pool=None, preset="none", scheds=None):
    pts = [(k, v, resolve_model_rate(k, rates, preset)) for k, v in _parts(r).items() if pool is None or _is3p(k) == (pool == _CG)]
    return (None, False) if ((pool is None and any(x[2][0] is None for x in pts)) or (pts and all(x[2][0] is None for x in pts))) else (
        sum(eq_input_1m(v, k) * wr for k, v, (wr, _, _) in pts if wr is not None), any(ie for _, _, (wr, ie, _) in pts if wr is not None))
_g5_snap = lambda p5s, cnt, f5w: (max(0.0, max(float(p["end"]) for p in p5s) - min(float(p["start"]) for p in p5s)) * f5w
    if (len(p5s) == cnt and len({p.get("_win_epoch", 0) for p in p5s}) == 1) else None)
def _sandwiched(entries, min_anc, allow_tail=False):
    runs, exc, sps = [], set(), []
    for ep, tv, idx in entries:
        same = runs and ((ep is None and runs[-1][0] is None) or _near(ep, runs[-1][0]))
        (runs[-1].__setitem__(2, max(runs[-1][2], tv)), runs[-1][3].append(idx)) if same else runs.append([ep, tv, tv, [idx]])
    drp = [False] * len(runs)
    for k, (ep_k, tk_s, _, ik) in ((k, runs[k]) for k in range(2, len(runs)) if runs[k][0] is not None):
        j = next((x for x in range(k - 2, -1, -1) if not drp[x] and len(runs[x][3]) >= min_anc and _near(ep_k, runs[x][0])), None)
        if j is not None and (len(ik) >= min_anc or (allow_tail and k == len(runs) - 1 and ep_k >= tk_s - 3600)) and (
                ms := [m for m in range(j + 1, k) if not drp[m]]):
            drp[j + 1:k], sps = [True] * (k - j - 1), sps + [(runs[j + 1][1], runs[k - 1][2], runs[j][3][-1], ik[0])]
            exc.update(i for m in ms for i in runs[m][3])
    return exc, sps, {i for ri, run in enumerate(runs) if not drp[ri] for i in run[3]}
def _pair_preres(ok, wd, ratio):
    pu, n, qm = max(0.05, 1.0 - ratio), len(ok), lambda ds: abs((ds / ratio) - round(ds / ratio)) <= 0.03
    pa, uo, ur, segs = [False] * n, [0.0] * n, [0.0] * n, []
    g5m, gwm = ({it[0]: (wi, p, v1[p], it[1]) for wi, (w, v1) in enumerate(wd[k]) for p, it in enumerate(w)} for k in ("g5", "gw"))
    for i in (k for k in range(n) if k in g5m and k in gwm):
        same = segs and gwm[i][0] == gwm[segs[-1][-1]][0] and (g5m[i][0] == g5m[segs[-1][-1]][0] or gwm[i][3] - gwm[segs[-1][-1]][3] <= 300)
        segs[-1].append(i) if same else segs.append([i])
    for si in (s for s in segs if len(s) >= 2):
        g5a, gwa, tsa = [g5m[i][2] for i in si], [gwm[i][2] for i in si], [gwm[i][3] for i in si]
        g5w, idl, slots = [g5m[i][0] for i in si], [_idle_f(ok[i]) for i in si], []
        for i in range(1, (m := len(si)) - 1):
            if g5w[i - 1] == g5w[i] == g5w[i + 1] and abs(gwa[i + 1] - gwa[i - 1]) < 1e-4 and abs(g5a[i + 1] - g5a[i - 1]) < 1e-4:
                gwa[i], g5a[i] = gwa[i - 1], g5a[i - 1]
        for i in (range(1, m) if (ratio < 0.90 and any(g5a[k] > 1e-6 or _mep(ok[si[k]], "g5") is not None for k in range(m))) else ()):
            g5r, dgw = g5w[i] != g5w[i - 1], gwa[i] - gwa[i - 1]
            dinv = dgw - ratio * (dg5 := g5a[i] if g5r else g5a[i] - g5a[i - 1])
            if 0.01 < dinv <= 2.5 and ((dgw >= 0.70 and dg5 >= 0.90) if g5r else (dgw > 0.05 and dg5 > -0.05)):
                slots.append([i, tsa[i], g5w[i], dinv, dgw, dg5, idl[i], False])
            elif -2.5 <= dinv < -0.005 and dgw < -0.005:
                rgw, rg5 = -dgw, (0.0 if g5r else max(0.0, -dg5))
                best = next((s for pr in (1, 2, 3) for s in (reversed(slots) if pr < 3 else slots) if not s[7] and (dt := tsa[i] - s[1]) > 0
                    and rg5 <= max(0.0, s[5]) + 0.02 for ds in (s[3] + dinv,) if ((pr == 1 and dt <= 1800 and abs(s[4] - rgw) <= 0.005 and qm(ds))
                    or (pr == 2 and not s[6] and dt <= 300 and abs(ds) <= 0.006 and rgw <= s[4] + 0.01) or (pr == 3 and dt <= 21600
                    and not (s[6] and gwa[i] < gwa[s[0]] - 0.01 and abs(s[4] - rgw) > 0.005 and any(not idl[k] for k in range(s[0], i + 1)))
                    and ((abs(ds) <= 0.006 and rgw <= s[4] + 0.01) or (s[2] != g5w[i] and qm(ds) and (abs(s[4] - rgw) <= 0.005
                    or (round(rgw) >= 1 and abs(rgw - round(rgw)) <= 0.02 and rgw <= s[4] + 0.01 and abs(ds + ratio * round(rgw)) <= 0.02))))))), None)
                if best and all(gwa[k] - rgw >= gwa[best[0] - 1] - 0.01 for k in range(best[0], i)):
                    best[7], pa[si[best[0]]] = True, True
                    gwa[best[0]:i] = [_r6(gwa[k] - rgw) for k in range(best[0], i)]
                    g5a[best[0]:i] = [_r6(max(0.0, g5a[k] - rg5)) if g5w[k] == g5w[i] else g5a[k] for k in range(best[0], i)]
                else:
                    ur[si[i]] = _r6(rgw)
        for s in (x for x in slots if not x[7]):
            uo[si[s[0]]] = _r6(1.0 if abs(s[3] - pu) <= 0.10 else (max(1.0, round(s[3] / pu) * 1.0) if s[3] > pu + 0.10 else min(1.0, s[4])))
        for p, i in enumerate(si):
            wd["g5"][g5m[i][0]][1][g5m[i][1]], wd["gw"][gwm[i][0]][1][gwm[i][1]] = g5a[p], gwa[p]
    return pa, uo, ur
def clean_monitor_timeline(rows, five_h_to_weekly=0.25):
    ok, fb, sf = [], [], False
    for r in (x for x in (rows or ()) if isinstance(x, dict)):
        ok_r = r.get("ok") and r.get("billingMode") != "paygo" and _valid_ok(r)
        sf = False if (ok_r and not (ok.append(r) or fb.append(sf))) else (True if not r.get("ok") else sf)
    if not (n := len(ok)):
        return []
    def _ph(idx, pk, cep, mep):
        st = [1 if ((ej is not None and ej >= cep - 120) if cep is not None else ((ej is None and vj < 1) or _gt(ej, mep)))
            else (-1 if (ej is not None and ej <= mep + 120 and (cep is not None or vj > 1)) else 0)
            for j in range(idx + 1, min(n, idx + 21)) for ej, vj in ((_mep(ok[j], pk), _f(ok[j], pk)),)]
        nc, ln = st.count(1), max((i for i, x in enumerate(st) if x == 1), default=-1)
        return (nc == 0 and st.count(-1) >= 1) or ((oa := sum(x == -1 for x in st[ln + 1:])) >= 5 and oa > nc)
    kp = {}
    for pk in MON_KEYS:
        mx, rt, pv, kp[pk] = None, None, None, []
        for i, r in enumerate(ok):
            ep, v, rs = _mep(r, pk), _f(r, pk), (r.get("resets") or {}).get(pk) or ""
            if ep is not None and (_lt(ep, mx) or (rt is not None and ep <= rt + 120)):
                if not ((mc := sum(_near(_mep(ok[j], pk), ep) for j in range(i, min(n, i + 20)))) >= 4 and mc > min(n, i + 20) - i - mc):
                    continue
                mx, rt = ep, None
            elif (_gt(ep, mx) and _ph(i, pk, ep, mx)) or (ep is None and pv is not None and pv > 3 and v < 1 and mx is not None and _ph(i, pk, None, mx)):
                continue
            rt = mx if (ep is None and pv is not None and pv > 3 and v < 1 and mx is not None) else (None if _gt(ep, rt) else rt)
            ev_r = (f"reset:{pk}" in (r.get("events") or ())) and (v > 1e-6 or (pv or 0) > 1e-6)
            kp[pk].append((i, _mts(r), v, ep, ev_r, rs or (store.epoch_to_utc_iso(ep) if ep else "")))
            mx, pv = ((ep if mx is None else max(mx, ep)) if ep is not None else mx), v
    exc_u = set().union(*(ex | {m for _, _, li, ri in sps for m in range(li + 1, ri)}
        for pk in ("gw", "cw") for ex, sps, _ in (_sandwiched([(x[3], x[1], x[0]) for x in kp[pk]], 4),)))
    exc_s, wd, ws = sorted(exc_u), {}, {}
    for pk in MON_KEYS:
        wins, sws, pep, pv = [], [], None, None
        for it in (x for x in kp[pk] if x[0] not in exc_u):
            ep, v = it[3], it[2]
            rst = bool(wins) and ((_gt(ep, pep) and pv > 1e-6 and v < pv - 1e-6) or _lt(ep, pep)
                or (ep is None and pv is not None and ((pv > 3 and v < 1) or (pk in ("g5", "c5") and it[4] and pv > 0.1 and v < 0.1))))
            (wins.append([it]), sws.append(bool(rst and _lt(ep, pep)))) if (rst or not wins) else wins[-1].append(it)
            pep, pv = (ep if ep is not None else pep), v
        wd[pk], ws[pk] = [], sws
        for w in wins:
            v1, wn, i = [x[2] for x in w], len(w), 1
            while i < wn:
                if v1[i] < v1[i - 1] - 1e-5 and not (i >= 2 and v1[i - 1] > v1[i - 2] + 0.01 and abs(v1[i] - v1[i - 2]) <= 1e-4):
                    k = next((k for k in (1, 2) if i + k < wn and v1[i + k] >= v1[i - 1] - 1e-5), 0)
                    pn = next((p for p in range(i + k + 1, min(wn, i + k + 7)) if abs(v1[p] - v1[i + k]) >= 0.02), wn) if k else wn
                    if k and not (pn < wn and v1[pn] < v1[i + k] - 0.05):
                        v1[i:i + k], i = [v1[i - 1]] * k, i + k - 1
                i += 1
            wd[pk].append((w, v1))
    pa, uo, ur = _pair_preres(ok, wd, float(five_h_to_weekly or 0.25))
    pp, er_f, init_p = {pk: [None] * n for pk in MON_KEYS}, [False] * n, (0.0, 0.0, 0.0, False, False, "", True)
    for pk in MON_KEYS:
        lcv, lts, loi = 0.0, None, None
        for wi, (w, v1) in enumerate(wd[pk]):
            wn, is_sw = len(v1), bool(ws[pk][wi])
            al = list(smin := list(itertools.accumulate(reversed(v1), min))[::-1])
            if pk in ("gw", "cw") and wn >= 3:
                idl, anc = [_idle_f(ok[x[0]]) for x in w], sorted({0, wn - 1} | {k for k in range(wn) if v1[k] <= smin[k] + 1e-4})
                for a, b in zip(anc, anc[1:]):
                    if b > a + 1 and smin[b] > smin[a] + 1e-5 and idl[a + 1] and (fa := next((k for k in range(a + 1, b + 1) if not idl[k]), None)) is not None:
                        al[a + 1:fa], al[fa:b + 1] = [smin[a]] * (fa - a - 1), [max(smin[a], min(al[k], smin[b])) for k in range(fa, b + 1)]
            for i, (oi, ts, _, _, _, rs) in enumerate(w):
                cv, wr = al[i], (wi > 0 and i == 0)
                br = loi is not None and oi - loi > 1 and bool(exc_s) and bisect.bisect_right(exc_s, loi) < bisect.bisect_left(exc_s, oi)
                er_f[oi], pg = er_f[oi] or br, ok[oi].get("pollGap")
                gap = 0.0 if ((wi == 0 and i == 0) or br) else (float(pg) if pg is not None else max(0.0, ts - (lts or ts)))
                cd = 0.0 if (wi == 0 and i == 0) else ((0.0 if is_sw else max(0.0, cv)) if wr else max(0.0, cv - lcv))
                pp[pk][oi], lcv, lts, loi = (cv, cd, gap, wr, wr and not is_sw, rs, wi == 0 or wn >= 2), cv, ts, oi
        pp[pk] = list(itertools.accumulate(pp[pk], lambda p, c: c if c is not None else (p[0], 0.0, 0.0, False, False, p[5], p[6]), initial=init_p))[1:]
    return [{"ts": _mts(r), "iso": r.get("iso") or "", "idle": _idle_f(r), "localActive": int(r.get("localActive") or 0),
        "gap_sec": round(mg := max(pp[pk][i][2] for pk in MON_KEYS), 1), "excursion": (ex := i in exc_u), "excursionRecovery": (er := er_f[i]),
        "rpcGap": (rpc := (not ex) and (not er) and mg > 300 and fb[i] and not _idle_f(r)), "offline_gap": (not ex) and (not er) and (not rpc) and mg > 300,
        **{k: _r6(pp[k][i][0]) for k in MON_KEYS}, **{f"d{k}": _r6(pp[k][i][1]) for k in MON_KEYS}, "_raw": (_f(r, "g5"), _f(r, "gw")),
        "_gaps": {k: pp[k][i][2] for k in MON_KEYS}, "window_resets": {k: pp[k][i][3] for k in MON_KEYS}, "reset_flags": {k: pp[k][i][4] for k in MON_KEYS},
        "resets": {k: pp[k][i][5] for k in MON_KEYS}, "_conf": {k: bool(pp[k][i][6]) for k in MON_KEYS},
        "_pre": (pa[i], uo[i], ur[i])} for i, r in enumerate(ok)]
def summarize_clean_rows(raw_rows, full_tl, since_ts=None, until_ts=None, need_raw=True):
    sl = [c for c in (full_tl or ()) if (since_ts is None or c["ts"] >= float(since_ts)) and (until_ts is None or c["ts"] < float(until_ts))]
    att = {k: [0.0, 0.0, 0.0] for k in ("gw", "cw")}
    for c, k in ((c, k) for c in sl for k in ("gw", "cw") if c[f"d{k}"] > 0):
        att[k][0 if (c.get("excursionRecovery") or not c["idle"]) else (2 if (not c.get("rpcGap") and c["_gaps"][k] > 300) else 1)] += c[f"d{k}"]
    ok_r = [r for r in (raw_rows or ()) if isinstance(r, dict) and r.get("ok") and _valid_ok(r)] if need_raw else []
    chg = [r for r in ok_r if any(abs(_f(r, f"d{k}")) > 1e-6 for k in MON_KEYS)
        or any(str(e).startswith("reset:") and _f(r, str(e).split(":", 1)[1]) > 1e-6 for e in (r.get("events") or ()))]
    return {"total_rows": len(raw_rows or ()), "ok_rows": ok_r, "chg_rows": chg, "clean_rows": sl, "att": att,
        "pool_up": {k: sum(c[f"d{k}"] for c in sl) for k in MON_KEYS}, "pending_preres_gw": _r4(sl[-1].get("pending_preres_gw") or 0) if sl else 0.0,
        "rollbacks": [r for r in ok_r if any(str(e).startswith("rollback:") for e in (r.get("events") or ()))],
        "start_clean": {k: sl[0][k] if sl else 0.0 for k in MON_KEYS}, "end_clean": {k: sl[-1][k] if sl else 0.0 for k in MON_KEYS}}
def annotate_pool_anomalies(rows):
    res = [_sandwiched([(ep, te, i) for te, i, ep in sorted((te, i, ep) for i, r in enumerate(rows or ()) for pw in (_p(r, pk),)
        for ep, te in ((_rep(pw), _tep(r)),) if pw.get("start") is not None and ep is not None and te is not None)], 2, True) for pk in (_GW, _CW)]
    drops, spans, ancs = set().union(*(x[0] for x in res)), [(a, b) for x in res for a, b, _, _ in x[1]], set().union(*(x[2] for x in res))
    exc = drops | {i for i, r in enumerate(rows or ()) if spans and i not in drops and i not in (ancs - drops)
        and (te := _tep(r)) is not None and any(a <= te <= b for a, b in spans)}
    cur_r, hw, wep, prev_e = {}, {}, {pk: 0 for pk in POOL_KEYS}, {}
    for e_ep, s_ep, idx, r in sorted((float(_tep(r, True) or 0), float(_tep(r) or 0), i, r) for i, r in enumerate(rows or ())):
        ps, r["_is_excursion"], am, af = r.get("pools") or {}, idx in exc, False, False
        for pk, p in ((k, v) for k in POOL_KEYS if isinstance(v := ps.get(k), dict) and _ok_s(v)):
            rp, pr = _rep(p), cur_r.get(pk)
            if r["_is_excursion"]:
                p.update(_is_excursion=True, _between_reset=bool(rp and pr and not _near(rp, pr)), _mid_reset=False,
                    _false_reset=False, _stale_start=False, _win_epoch=wep[pk])
                continue
            sv, ev, rr, phw, lep = float(p["start"]), float(p["end"]), bool(p.get("reset")), hw.get(pk), prev_e.get(pk)
            rc = bool(rp is not None and pr is not None and not _near(rp, pr) and not ((phw or 0) <= 1e-6 and sv <= 1e-6 and ev <= 1e-6))
            mid = rr and (rc or ((pr is None or rp is None) and ev < 3 and sv - ev > 3))
            fls, btw = rr and not mid, (not rr) and (rc or ((pr is None or rp is None) and phw is not None and sv < 1 and phw > 3))
            idl_r = (not fls) and rp is None and phw is not None and lep is not None and s_ep - lep > 1800 and phw - sv > 0.35
            wep[pk] += int(btw or mid)
            cur_r[pk] = (rp if rp is not None else pr) if (btw or mid) else (rp if (rp is not None and pr is None) else pr)
            phw = None if (btw or mid) else (sv if idl_r else phw)
            p.update(_between_reset=btw, _mid_reset=mid, _false_reset=fls,
                _stale_start=(not (btw or mid or fls)) and phw is not None and sv < phw - 1e-5, _win_epoch=wep[pk])
            hw[pk] = ev if (mid or r.get("status") == "long_gap") else max(phw if phw is not None else (ev if fls else sv), ev)
            am, af, prev_e[pk] = am or mid, af or fls, e_ep
        r["_any_mid_reset"], r["_any_false_reset"] = am, af
def build_overlap_clusters(rows):
    ov, max_e, heap, cls = set(), None, [], []
    for s, e, i, r in sorted((s, e, i, r) for i, r in enumerate(rows or ()) for s, e in ((_tep(r), _tep(r, True)),) if s is not None and e is not None):
        while heap and heap[0][0] <= s + 2:
            heapq.heappop(heap)
        if e - s > 2:
            (ov.add(i), [ov.add(heapq.heappop(heap)[1]) for _ in range(len(heap))]) if (max_e is not None and max_e - s > 2) else heapq.heappush(heap, (e, i))
            max_e = e if max_e is None else max(max_e, e)
        (cls[-1].__setitem__(1, max(cls[-1][1], e)), cls[-1][2].append((i, r))) if (cls and cls[-1][1] - s > 2) else cls.append([s, e, [(i, r)]])
    return ov, cls
def estimate_five_h_ratio(rows, monitor_rows=None, pool="gemini", default_ratio=DEFAULT_FIVE_H_RATIO, clean_rows=None):
    tp, op, pk5, pkw, rk5, rkw = (_CG, "gemini", _C5, _CW, "c5", "cw") if pool in (_CG, "3p", "cg") else ("gemini", _CG, _G5, _GW, "g5", "gw")
    samps = [d5 / dw for d5, dw in [(_f(p5, "delta"), _f(pw, "delta")) for r in (rows or ()) if r.get("status") == "ok" and not any(
        r.get(k) for k in ("_is_excursion", "_any_mid_reset", "_any_false_reset")) and row_touches_pool(r, tp) and not row_touches_pool(r, op)
        for p5, pw in ((_p(r, pk5), _p(r, pkw)),) if _pok(p5) and _pok(pw)] + [(_f(c, f"d{rk5}"), _f(c, f"d{rkw}"))
        for c in (clean_rows if clean_rows is not None else (clean_monitor_timeline(monitor_rows) if monitor_rows else ()))
        if not (c.get("excursion") or c.get("excursionRecovery") or c["window_resets"][rk5] or c["window_resets"][rkw]
        or c["reset_flags"][rk5] or c["reset_flags"][rkw]) and _f(c, rk5) < CEILING_CLAMP_PCT and _f(c, rkw) < CEILING_CLAMP_PCT]
        if dw >= 0.01 and d5 >= 0.02 and 0.5 <= d5 / dw <= 20]
    med = _rmed(samps) if len(samps) >= 3 else None
    return (_r6(med), len(samps), True) if (med is not None and 0.5 <= med <= 20) else (float(default_ratio), len(samps), False)
def calibrate_weekly_model_rates(rows, overlapping_indices=None, all_clusters=None, monitor_rows=None, clean_rows=None,
                                 gem_ratio=None, return_schedules=False, extra_overlap_rows=None, rate_preset=None):
    gr, gn, gcal = (float(gem_ratio), 0, False) if gem_ratio is not None else estimate_five_h_ratio(rows, monitor_rows, "gemini", clean_rows=clean_rows)
    bl, br, g5w, tw = bisect.bisect_left, bisect.bisect_right, 1.0 / gr, itertools.takewhile
    mok = sorted((m for m in (monitor_rows or ()) if isinstance(m, dict) and m.get("ok") and m.get("billingMode") != "paygo"
        and m.get("gw") is not None and m.get("ts") is not None), key=lambda x: float(x["ts"]))
    mts = [float(m["ts"]) for m in mok]
    piv = {pk: sorted((s, e, (pf, i)) for pf, seq in (("r", rows), ("e", extra_overlap_rows)) for i, r in enumerate(seq or ())
        if (s := _tep(r)) is not None and (e := _tep(r, True)) is not None and any(_is3p(mk) == pk for mk in _parts(r))) for pk in (False, True)}
    pst, pmx = {pk: [x[0] for x in piv[pk]] for pk in (False, True)}, {pk: list(itertools.accumulate((x[1] for x in piv[pk]), max)) for pk in (False, True)}
    _ov = lambda s, e, p3, ex: bool(s is not None and e is not None and e - s > 2 and piv[p3] and any(piv[p3][k][2] not in ex
        and min(e, piv[p3][k][1]) - max(s, piv[p3][k][0]) > 2 for k in tw(lambda k: pmx[p3][k] > s + 2, range(bl(pst[p3], e - 2) - 1, -1, -1))))
    def _q(s, e, pw, p5, p3, wo):
        ks = (("cw", pw.get("start"), pw.get("end")),) if p3 else (("gw", pw.get("start"), pw.get("end")),)
        ks = ks if wo else ks + (("c5" if p3 else "g5", p5.get("start"), p5.get("end")),)
        if not mts or None in (s, e) or any(None in x for x in ks):
            return False
        a, b = mok[bl(mts, s - 150):br(mts, s - 1)], mok[bl(mts, e + 1):br(mts, e + 150)]
        return len(a) >= 2 and len(b) >= 2 and all(all(m.get(k) is not None for m in a + b) and max(pv := [float(m[k]) for m in a]) - min(pv) < 1e-4
            and max(qv := [float(m[k]) for m in b]) - min(qv) < 1e-4 and abs(pv[-1] - sv) < 1e-4 and abs(qv[0] - ev) < 1e-4 for k, sv, ev in ks)
    msrc = [m for m in (clean_rows or ()) if not m.get("excursion")] if clean_rows else mok
    mc, rc = max((m["ts"] for m in msrc), default=0) - 604800, max((_tep(r) or 0 for r in (rows or ()) if not r.get("_is_excursion")), default=0) - 604800
    h5 = bool((gcal and gn >= 3) or any((_mep(t, "g5") is not None or _f(t, "g5") > 1e-6) for t in reversed(msrc) if t["ts"] >= mc)
        or any(not r.get("_is_excursion") and r.get("status") == "ok" and (_tep(r) or 0) >= rc and row_touches_pool(r, "gemini")
            and _p(r, _GW).get("start") is not None and _p(r, _G5).get("start") is not None for r in (rows or ())))
    pr, reg, gold, p2c = (rate_preset if rate_preset is not None else store.load_config().get("ratePreset", "none")), {}, {}, []
    bad = lambda r: bool((int(r.get("flags") or 0) & 3) or any(int((r.get("tokens") or {}).get(k) or 0) > 0 for k in ("searchWebCalls", "errorSteps")))
    pick = lambda gp, rp: gp if (len(gp) >= 2 or (len(gp) == 1 and len(rp) <= 2)) else rp
    def _rec(m, eq, s, e, pw, p5, tr, tg, kn=0.0, p2=False):
        dw, d5, res = _f(pw, "delta"), _f(p5, "delta"), None
        if dw <= 0 if p2 else dw < 0:
            return
        if _is3p(m) and dw - kn >= 0:
            res = ((dw - kn) / eq, _q(s, e, pw, p5, True, p5.get("start") is None))
        elif (not _is3p(m)) and _ok_s(p5) and d5 >= 0 and not (d5 == 0 and dw != 0) and not (not p2 and d5 > 0 and dw <= 0) and (
                dw <= 0 or abs(d5 / dw - gr) / gr <= 0.05) and d5 * g5w - kn >= 0:
            res = ((d5 * g5w - kn) / eq, (dw <= 0 or abs(d5 / dw - gr) / gr <= 0.015) and _q(s, e, pw, p5, False, False))
        elif (not _is3p(m)) and (not _ok_s(p5)) and (not h5) and dw - kn >= 0:
            v, fp = (dw - kn) / eq, ("-".join(m.split("-")[:3]) + "-") if len(m.split("-")) >= 3 else ""
            refs = [x for src in (gold, reg) for k, a in src.items() if not _is3p(k) and (k == m or (fp and k.startswith(fp))) for x in a if x > 1e-6]
            med, pv0 = (_rmed(refs) if refs else None), (lookup_preset_model_rate(m, pr) if pr != "none" else None)
            res = None if ((med and (v > 20 * med or v < med / 20)) or (pv0 and (v > 20 * pv0 or v < pv0 / 20))) else (v, _q(s, e, pw, p5, False, True))
        if res is not None:
            tr.setdefault(m, []).append(res[0]) or (res[1] and tg.setdefault(m, []).append(res[0]))
    for i, r in ((i, r) for i, r in enumerate(rows or ()) if not (r.get("_is_excursion") or r.get("status") != "ok" or r.get("_any_mid_reset") or bad(r))):
        if (bm := _sm(r)) and len(bm) >= 2:
            p2c.append((i, r, bm))
            continue
        m = next(iter(bm)) if (bm and len(bm) == 1) else str(r.get("model") or "auto")
        eq, s, e, p3 = eq_input_1m(_tok(r), m), _tep(r), _tep(r, True), _is3p(m)
        p5, pw = _p(r, _C5 if p3 else _G5), _p(r, _CW if p3 else _GW)
        if m and m != "auto" and eq >= 0.003 and not _ov(s, e, p3, {("r", i)}) and _pok(pw) and (p3 or p5.get("start") is None or _pok(p5)):
            _rec(m, eq, s, e, pw, p5, reg, gold)
    sel = {m: ch for m in sorted(set(reg) | set(gold)) if (ch := pick(gold.get(m, []), reg.get(m, [])))}
    rates, p2r, p2g = {m: _rmed(v) for m, v in sel.items()}, {}, {}
    for i, r, bmr, s, e, p3 in ((i, r, bmr, _tep(r), _tep(r, True), p3) for i, r, bmf in p2c
            for bmr in ({k: v for k, v in bmf.items() if k and k != "auto"},) for p3 in sorted({_is3p(k) for k in bmr})):
        sub = {k: v for k, v in bmr.items() if _is3p(k) == p3}
        unk, p5, pw = [k for k in sub if k not in rates], _p(r, _C5 if p3 else _G5), _p(r, _CW if p3 else _GW)
        if len(unk) == 1 and not _ov(s, e, p3, {("r", i)}) and eq_input_1m(sub[mu := unk[0]], mu) >= 0.02 and _pok(pw) and (
                p3 or not any(p5.get(f) for f in _RST_BAD)):
            kn = sum(eq_input_1m(sub[k], k) * float(resolve_model_rate(k, rates)[0] or 0) for k in sub if k != mu)
            _rec(mu, eq_input_1m(sub[mu], mu), s, e, pw, p5, p2r, p2g, kn, True)
    for mu in (k for k in sorted(set(p2r) | set(p2g)) if k not in rates):
        if ch := pick(p2g.get(mu, []), p2r.get(mu, [])):
            sel[mu], rates[mu] = ch, _rmed(ch)
    return (rates, sel, {}) if return_schedules else (rates, sel)
def apply_local_token_correction(clean_rows, ledger_rows, weekly_rates, five_h_to_weekly=0.25, rate_preset="none", rate_schedules=None):
    rat, out = float(five_h_to_weekly or 0.25), [{**c, "pending_preres_gw": 0.0} for c in (clean_rows or ())]
    pu, ret0 = max(0.05, 1.0 - rat), (out, {"tokenCorrectedGw": 0.0, "pendingPreReservationGw": 0.0})
    s0 = next((k for k in range(len(out) - 1, 0, -1) if out[k]["window_resets"]["gw"] or out[k].get("excursionRecovery")
        or (out[k]["window_resets"]["g5"] and (out[k]["ts"] - out[k - 1]["ts"] > 300 or out[-1]["ts"] - out[k]["ts"] > 21600))), 0) if out else 0
    if len(seg := out[s0:]) < 2 or rat >= 0.90 or not any(c["_raw"][0] > 1e-6 or bool(c["resets"].get("g5")) for c in seg):
        return ret0
    rw, invs = [c["_raw"] for c in seg], [seg[0]["_raw"][1] - rat * seg[0]["_raw"][0]]
    for k in range(1, len(seg)):
        dgw, g5r = rw[k][1] - rw[k - 1][1], bool(seg[k]["window_resets"]["g5"])
        dr = dgw - rat * (rw[k][0] if g5r else rw[k][0] - rw[k - 1][0])
        invs.append(invs[-1] + (dr if (not g5r or dr < 0 or (rw[k][0] >= 0.9 and dgw >= 0.7 and dr <= 2.5)) else 0.0))
    if (ex := invs[-1] - (ib := min(invs[:-1]))) < 0.08:
        return ret0
    hi, lb = ex >= 0.45, max((k for k in range(len(seg) - 1) if invs[k] - ib <= 0.05), default=0)
    psi = min([k for k in (next((k for k in range(1, len(seg)) if all(invs[m] - ib >= (0.45 if hi else 0.08) for m in range(k, len(seg)))), None),
        next((k for k in range(lb + 1, len(seg)) if seg[k]["_pre"][1] > 0.05), None) if hi else None) if k is not None], default=None)
    if psi is None:
        return ret0
    nop, gwb, tpre, sgw = max(0.0, sum(c["_pre"][1] - c["_pre"][2] for c in seg[psi:])), seg[psi - 1]["gw"], seg[psi - 1]["ts"], seg[-1]["gw"]
    loc = sum(float(_turn_est(r, weekly_rates, "gemini", rate_preset, rate_schedules)[0] or 0) for r in (ledger_rows or ())
        if r.get("status") != "long_gap" and not r.get("_is_excursion") and row_touches_pool(r, "gemini") and (_tep(r, True) or 0) > tpre)
    ql = (float(max(1, min(max(1, int(round(ex + 0.5))), int(round((max(invs[psi:]) - ib) / pu)))))
        if (hi and abs((ex / rat) - round(ex / rat)) <= 0.14) else 0.0)
    ps = (max(ql, nop) if (ql > 0 or nop > 0.45) else 0.0) if hi else (min(min(0.95, ex / pu), nop) if nop > 0.05 else min(0.95, ex / pu))
    if hi and ql > 0 and nop > 0.45 and sgw - ql < gwb - 0.05 <= sgw - nop:
        ps, ql = nop, 0.0
    tcv = min(sgw, max(gwb + loc, max(gwb, sgw - ps)))
    if not ((ps > 0.05 and sgw > gwb + 0.05 and (ql <= 0 or (rw[-1][1] >= ql - 0.02 and sgw - ql >= gwb - 0.05))) if hi
            else (loc > 0.005 and (int(seg[-1].get("localActive") or 0) == 0 or loc > 0.01) and sgw > gwb + loc + 0.05 and tcv < sgw - 0.01)):
        return ret0
    pc = gwb
    for k in range(psi, len(seg)):
        cv = tcv if k == len(seg) - 1 else max(pc, min(max(gwb, seg[k]["gw"] - ps), tcv) if hi else min(seg[k]["gw"], tcv))
        seg[k]["pending_preres_gw"], seg[k]["gw"], pc = _r4(max(0.0, seg[k]["gw"] - cv)), _r6(cv), cv
        seg[k]["dgw"] = _r6(max(0.0, cv - (0.0 if seg[k]["window_resets"]["gw"] else seg[k - 1]["gw"])))
    return out, {"tokenCorrectedGw": 0.0, "pendingPreReservationGw": _r4(out[-1]["pending_preres_gw"])}
def detect_quota_week_start(rows, fallback_dt, monitor_rows=None, pool_key=_GW, clean_rows=None):
    mk, cr = ("gw" if pool_key == _GW else "cw"), (clean_rows if clean_rows is not None else clean_monitor_timeline(monitor_rows))
    li = max((i for i, c in enumerate(cr) if c["window_resets"].get(mk)), default=-1)
    pdt, sl = (_pln(cr[li - 1]["iso"]) if li > 0 else None), (cr[li:] if li >= 0 else cr)
    cand, ep = next(((d - timedelta(days=7), store.parse_iso_epoch(rs)) for c in reversed(sl) if (rs := c["resets"].get(mk)) and (d := _pln(rs))), (None, None))
    if cand is None:
        if li >= 0 and (ldt := _pln(cr[li]["iso"])):
            return ldt
        cand, ep = next(((d - timedelta(days=7), store.parse_iso_epoch(rs)) for r in reversed(rows or ())
            if (rs := _p(r, pool_key).get("resetsAt")) and (d := _pln(rs))), (None, None))
    if cand is None or ep is None:
        return cand or fallback_dt
    anc, hit = cand, next(((i, c) for i, c in enumerate(sl) if _near(_ep(c["resets"].get(mk)), ep)), None)
    if hit and (fdt := _pln(hit[1]["iso"])) and 0 < (anc - fdt).total_seconds() <= 300:
        p = _pln(sl[hit[0] - 1]["iso"]) if (hit[0] > 0 and _f(sl[hit[0] - 1], mk) <= 1e-6) else None
        cand = min(cand, fdt, max(p, fdt - timedelta(seconds=90)) if p else fdt)
    cand = min([cand] + [ref for r in (rows or ()) if _near(_rep(pw := _p(r, pool_key)), ep)
        and (ref := _pln(r.get("endIso") if (pw.get("reset") or pw.get("_mid_reset")) else (r.get("startIso") or r.get("endIso"))))
        and 0 < (anc - ref).total_seconds() <= 300])
    return max(cand, pdt + timedelta(seconds=1)) if pdt is not None else cand
def summarize_period(rows, since_dt, weekly_rates, until_dt=None, five_h_to_weekly=0.25, rate_preset="none", rate_schedules=None):
    st, ut, _te = since_dt.timestamp(), (until_dt.timestamp() if until_dt is not None else None), lambda r, pl: _turn_est(r, weekly_rates, pl, rate_preset)
    sel = [(round(s), round(e), r) for r in (rows or ()) for s, e in ((_tep(r), _tep(r, True)),)
        if e is not None and s is not None and round(e) >= st and (ut is None or round(e) < ut) and not r.get("_is_excursion")]
    val = sorted((x for x in sel if x[2].get("status") != "long_gap"), key=lambda x: (x[0], x[1]))
    it, ct, ot = (sum(t[k] for t in [_tok(r) for _, _, r in val]) for k in range(3))
    ge = [ev for _, _, r in val if row_touches_pool(r, "gemini") and (ev := _te(r, "gemini"))[0] is not None]
    lc = sum(float(_te(r, _CG)[0] or 0) for _, _, r in val if row_touches_pool(r, _CG))
    def _span(pk):
        wb = {}
        for pw in (p for _, _, r in val if _ok_s(p := _p(r, pk))):
            sv, ev, ek = float(pw["start"]), float(pw["end"]), pw.get("_win_epoch", 0)
            b = 0.0 if (pw.get("_mid_reset") or (pw.get("_between_reset") and len(wb) >= 1)) else (ev if pw.get("_false_reset") else sv)
            wb[ek] = [wb[ek][0], max(wb[ek][1], ev)] if ek in wb else [b, max(b, ev)]
        return sum(max(0.0, hi - lo) for lo, hi in wb.values())
    cls, act, cep, hw = [], 0.0, None, None
    for s, e, r in (x for x in val if row_touches_pool(x[2], "gemini")):
        (cls[-1].__setitem__(1, max(cls[-1][1], e)), cls[-1][2].append(r)) if (cls and cls[-1][1] - s > 2) else cls.append([s, e, [r]])
    for cr, pws in ((cr, pws) for _, _, cr in cls if (pws := [pw for r in cr if _ok_s(pw := _p(r, _GW))])):
        p5s = [p5 for r in cr if _ok_s(p5 := _p(r, _G5)) and not any(p5.get(f) for f in ("_mid_reset", "_false_reset", "_stale_start"))]
        hw = None if any(cep is not None and p.get("_win_epoch", 0) != cep and not p.get("_mid_reset") for p in pws) else hw
        lep, mid, fls = pws[-1].get("_win_epoch", 0), any(p.get("_mid_reset") for p in pws), any(p.get("_false_reset") for p in pws)
        me = max(float(p["end"]) for p in pws)
        if mid:
            act, hw, cep = act + max(0.0, me), me, lep
            continue
        es, cep = min((float(p["start"]) for p in pws if not p.get("_mid_reset") and not p.get("_false_reset")), default=None), lep
        sc_f, d5w = (es is not None and hw is not None and es < hw), _g5_snap(p5s, len(cr), five_h_to_weekly)
        rc = max(0.0, me - (hw if sc_f else es)) if es is not None else 0.0
        ce = sum(float(_te(r, "gemini")[0] or 0) for r in cr) if (fls and d5w is None) else 0.0
        act += (d5w if d5w is not None else max(rc, min(max(0.0, me - hw) if hw is not None else ce, ce))) if fls else (
            d5w if (d5w is not None and not sc_f and abs(d5w - rc) <= 0.002) else rc)
        hw = max(hw, me) if hw is not None else me
    return {"turns": len(val), "steps": sum(int(r.get("invocations", 1)) for _, _, r in val), "in_tok": it, "cr_tok": ct, "out_tok": ot,
        "long_gap_count": len(sel) - len(val), "false_reset_count": sum(bool(r.get("_any_false_reset")) for _, _, r in val),
        "local_est_gw": sum(e[0] for e in ge), "local_est_cw": lc, "has_fallback_est": any(e[1] for e in ge),
        "active_gw": act, "span_gw": _span(_GW), "span_cw": _span(_CW)}
def reconcile_shared_pools(ledger_rows, monitor_rows, weekly_rates, since_dt, until_dt=None, live_snap=None, mon_summary=None,
                           five_h_to_weekly=0.25, rate_preset="none", rate_schedules=None, first_mon_ts=None, pre_period=None):
    f5w, st = float(five_h_to_weekly or 0.25), since_dt.timestamp()
    ms = mon_summary or summarize_clean_rows(monitor_rows or [], clean_monitor_timeline(monitor_rows or [], f5w), st, None, False)
    cl, eff, cp = ms.get("clean_rows") or [], since_dt, False
    if cl and (fm := min(c["ts"] for c in cl)) > st + 300 and fm <= (first_mon_ts if first_mon_ts is not None else fm) + 1:
        eff, cp = datetime.fromtimestamp(fm), True
    ps = pre_period if (pre_period is not None and not cp) else summarize_period(ledger_rows or [], eff, weekly_rates, None, f5w, rate_preset)
    def _one(mk, loc, spn):
        tot, (a, i, o) = (_f(ms["pool_up"], mk) if cl else float(spn or 0)), ms["att"][mk]
        ext, off = max(0.0, tot - loc), min(max(0.0, tot - loc), float(o))
        idl, den = min(max(0.0, ext - off), float(i)), (tot if tot > 1e-6 else loc)
        return {"poolTotal": _r4(tot), "localEst": _r4(loc), "monActive": _r4(a), "monIdleOnline": _r4(idl), "monOffline": _r4(off),
            "externalConcurrent": _r4(max(0.0, ext - off - idl)), "externalTotal": _r4(ext), "localSharePct": _pct(min(loc, den), den),
            "externalSharePct": _pct(ext, den), "startClean": _r4(ms["start_clean"][mk]), "endClean": _r4(ms["end_clean"][mk]),
            **({"tokenCorrectedGw": 0.0, "pendingPreReservation": _r4(ms.get("pending_preres_gw") or 0)} if mk == "gw" else {})}
    return {"sinceIso": since_dt.strftime("%Y-%m-%d %H:%M"), "coveragePartial": cp, "coverageSinceIso": eff.strftime("%Y-%m-%d %H:%M"),
        "hasFallbackEst": bool(ps["has_fallback_est"]), "gemini": _one("gw", ps["local_est_gw"], ps["span_gw"]),
        _CG: _one("cw", ps["local_est_cw"], ps["span_cw"])}
def _fmt_turn(gr, mf, end_iso, ws, ctx):
    ovl, rates, f5w, preset = ctx
    it, ct, ot, billed, comps = (sum(t[k] for t in [_tok(r) for _, r in gr]) for k in range(5))
    cont, flags, m_full, steps = False, [], None, sum(int(r.get("invocations", 1)) for _, r in gr)
    wr0, ee0, _ = resolve_model_rate(mf, rates, preset) if len(gr) > 1 else (None, False, "")
    se, ee = _turn_est(gr[0][1], rates, None, preset) if len(gr) == 1 else (eq_input_1m((it, ct, ot), mf) * wr0 if wr0 is not None else None, ee0)
    ev, es = (se, f"{se:.4f}%*" if ee else f"{se:.4f}%") if (billed > 0 and se is not None) else (None, "-")
    md = (short_model(mf)[:max(1, 18 - len(f" x{len(gr)}"))] + f" x{len(gr)}") if len(gr) > 1 else short_model(mf)[:18]
    if len(gr) == 1:
        idx, r = gr[0]
        bm = ({k: v for k, v in raw.items() if k and k != "auto"} or raw) if (raw := _sm(r)) else None
        if bm and len(bm) >= 2:
            m_full = sorted(bm)
            md, flags = (("pro+flash-worker", [f"含Pro规划({bm['gemini-pro-orchestrator']['count']}步)"]) if set(bm) == {
                "gemini-pro-orchestrator", "gemini-flash-worker-agy"} else ("+".join(short_model(k)[:8] for k in m_full)[:18], [f"混合({len(bm)}模型)"]))
        elif bm:
            md = short_model(next(iter(bm)))[:18]
        if (st := r.get("status") or "ok") in ("long_gap", "transcript_only"):
            obs_s, flags = ("跨休眠" if st == "long_gap" else "仅Token"), flags + ["跨休眠剔除" if st == "long_gap" else "转录补录"]
        else:
            tg, tc = row_touches_pool(r, "gemini"), row_touches_pool(r, _CG)
            def _op(g):
                pw, p5 = _p(r, _GW if g else _CW), (_p(r, _G5) if g else {})
                ok5 = g and not (p5.get("_mid_reset") or p5.get("_false_reset")) and p5.get("start") is not None
                dw, d5w = max(0.0, _f(pw, "delta")), max(0.0, _f(p5, "delta")) * f5w
                if pw.get("_false_reset") or (g and p5.get("_false_reset") and dw <= 0):
                    return (d5w, "ok") if (pw.get("_false_reset") and ok5) else (None, "false_reset")
                return (max(0.0, _f(pw, "end")), "mid_reset") if pw.get("_mid_reset") else ((d5w if (ok5 and abs(d5w - dw) <= 0.002) else dw), "ok")
            a, b = (_op(True) if tg else (None, "ok")), (_op(False) if tc else (None, "ok"))
            ov, ok = (((None, "false_reset") if a[0] is None and b[0] is None else (float(a[0] or 0) + float(b[0] or 0),
                "mid_reset" if "mid_reset" in (a[1], b[1]) else "ok")) if (tg and tc) else (b if tc else a))
            obs_s = "水位回退" if ok == "false_reset" else f"{ov:.4f}%"
            flags += ["假重置已剔除"] if ok == "false_reset" else ((["跨周重置"] if ok == "mid_reset" else []) + (["并发重叠"] if idx in ovl else []))
            if ok != "false_reset" and ov is not None and ev and (ov - ev) > max(0.25, ev * 1.5) and not ({"并发重叠", "跨周重置"} & set(flags)):
                flags, cont = flags + ["含并发/脉冲"], True
    else:
        p3 = _is3p(mf)
        pws = [p for _, r in gr if _ok_s(p := _p(r, _CW if p3 else _GW)) and not p.get("_false_reset")]
        p5s = [p for _, r in gr if not p3 and _ok_s(p := _p(r, _G5)) and not (p.get("_false_reset") or p.get("_mid_reset"))]
        wg = max(0.0, max(float(p["end"]) for p in pws) - min(float(p["start"]) for p in pws)) if pws else 0.0
        wg = w5 if (not p3 and (w5 := _g5_snap(p5s, len(gr), f5w)) is not None and abs(w5 - wg) <= 0.002) else wg
        cont = bool(ev and (wg - ev) > max(0.25, ev * 1.5))
        obs_s, flags = f"{wg:.4f}%", [f"子代理波次({len(gr)})"] + (["含并发/脉冲"] if cont else [])
    flags += ["含压缩"] if comps > 0 else []
    ch = {"children": [_fmt_turn([(i, r)], mf, r.get("endIso") or "", ws, ctx) for i, r in gr]} if len(gr) > 1 else {}
    return {"endIso": (end_iso or "")[:19].replace("T", " "), "workspace": ws, "model": md, "fullModel": mf, "steps": steps,
        "tokens": f"{fmt_tok(it)}/{fmt_tok(ct)}/{fmt_tok(ot)}" if billed > 0 else "-", "est": es, "obs": obs_s,
        "status": "+".join(flags) if flags else "正常", "contaminated": cont, "estEstimated": ee, **({"modelsFull": m_full} if m_full else {}), **ch}
def build_recent_turns(rows, ovl, rates, f5w=0.25, preset="none", scheds=None, limit=25, expand_subagents=False):
    items, ctx = [], (ovl, rates, f5w, preset)
    for i, r in enumerate(rows or ()):
        bm = ({k: v for k, v in raw.items() if k and k != "auto"} or raw) if (raw := _sm(r)) else None
        em = next(iter(bm)) if (bm and len(bm) == 1) else str(r.get("model") or "auto")
        is_s = (not (bm and len(bm) >= 2)) and r.get("terminationReason") == "TERMINAL_STEP_TYPE" and r.get("status") == "ok"
        s, e, ws, ei = float(_tep(r) or 0), float(_tep(r, True) or 0), r.get("workspace") or "-", r.get("endIso") or ""
        if not expand_subagents and is_s and items and items[-1][0] and items[-1][1] == ws and items[-1][2] == em and s - items[-1][3] <= 60:
            items[-1][4].append((i, r))
            items[-1][3], items[-1][5] = max(items[-1][3], e), ei or items[-1][5]
        else:
            items.append([is_s, ws, em, e, [(i, r)], ei])
    return [_fmt_turn(gr, em, ei, ws, ctx) for _, ws, em, _, gr, ei in reversed(items[-limit:] if limit > 0 else [])]
def _downsample(cr, max_pts=320):
    if not (n := len(cr)):
        return []
    ef, rf = [bool(c["excursion"]) for c in cr], [bool(c["rpcGap"]) for c in cr]
    erf = [bool(c["excursionRecovery"]) or (i > 0 and ef[i - 1] and not ef[i]) for i, c in enumerate(cr)]
    key = lambda i: cr[i]["offline_gap"] or any(cr[i]["window_resets"].values()) or erf[i] or rf[i] or (i > 0 and ef[i] != ef[i - 1])
    idxs = list(range(n)) if n <= max_pts else sorted(set(range(0, n, max(1, math.ceil(n / max_pts)))) | {n - 1} | {
        j for i, c in enumerate(cr) if key(i) or any(c[f"d{k}"] > 1e-5 for k in MON_KEYS) or any(c["reset_flags"].values()) for j in (i, max(0, i - 1))})
    if len(idxs) > max_pts * 2:
        must = {0, n - 1} | {j for oi in idxs if key(oi) for j in (oi, max(0, oi - 1))}
        opt, bud = [oi for oi in idxs if oi not in must], max(0, max_pts * 2 - len(must))
        idxs = sorted(must | (set(opt[::max(1, math.ceil(len(opt) / bud))]) if (opt and bud > 0) else set()))
    return [{"ts": round(cr[i]["ts"], 3), "iso": (cr[i]["iso"] or "")[:19].replace("T", " "), **{k: _r4(cr[i][k]) for k in MON_KEYS},
        "dgw": _r4(cr[i]["dgw"]), "dcw": _r4(cr[i]["dcw"]), "idle": bool(cr[i]["idle"]), "excursion": ef[i],
        "offlineGap": bool(cr[i]["offline_gap"]) and not (ef[i] or erf[i] or rf[i]), "resetGw": bool(cr[i]["window_resets"]["gw"])} for i in idxs]
def _attach_live(pl, lc, snap, ms):
    snap, ms = collector.fetch_quota_best(timeout_sec=5.0) if snap is None else (snap, ms)
    lp, ro = dict((snap or {}).get("pools") or {}), (snap or {}).get("poolOrder") or list((snap or {}).get("pools") or ())
    for lk, pk in (zip(POOL_KEYS, MON_KEYS) if (lp and lc) else ()):
        if isinstance(p := lp.get(lk), dict) and (lc.get("_conf") or {}).get(pk) is not False:
            cs, ls = str((lc.get("resets") or {}).get(pk) or ""), str(p.get("resetsAt") or "")
            ce, le, cv, lv = _ep(cs), _ep(ls), _f(lc, pk), (float(p["usedPercent"]) if p.get("usedPercent") is not None else None)
            if _lt(le, ce) or ((not cs) and cv < 1 and le and lv is not None and lv > 3):
                lp[lk] = {**p, "usedPercent": _r6(cv), "resetsAt": cs, "staleReplicaFiltered": True}
    po = {k: {"key": k, "label": POOL_LABELS.get(k) or p.get("groupLabel") or k, "family": p.get("family") or "other", "cadence": p.get("cadence") or "other",
        "used": (u := _r4(p["usedPercent"])), "remaining": _r4(max(0.0, 100.0 - u)), "resetsAt": p.get("resetsAt") or "",
        "resetShort": rdt.strftime("%m-%d %H:%M") if (rdt := _pln(p.get("resetsAt"))) else "-", "description": p.get("description") or "",
        "disabled": bool(p.get("disabled"))} for k in [x for x in POOL_LABELS if x in ro] + [x for x in sorted(ro) if x not in POOL_LABELS]
        if isinstance(p := lp.get(k), dict) and p.get("usedPercent") is not None}
    bm = (snap or {}).get("billingMode") or ("subscription" if po else "offline")
    pl["diagnostics"]["billingMode"] = bm
    return {**pl, "live": {"source": (snap or {}).get("source") or "offline", "billingMode": bm, "plan": (snap or {}).get("plan") or "",
        "ms": int(ms or 0), "poolOrder": list(po), "pools": po}}
def build_dashboard_payload(window="24h", recent_n=25, live=True, live_snap=None, live_ms=0, conn=None, data_dir=None, expand_subagents=False):
    window, now, cfg = (window if window in ("today", "24h", "7d", "30d", "all") else "24h"), datetime.now(), store.load_config(data_dir)
    with (contextlib.closing(store.open_db(store.get_db_path(data_dir))) if conn is None else contextlib.nullcontext(conn)) as conn:
        td, pr, ss = now.replace(hour=0, minute=0, second=0, microsecond=0), cfg.get("ratePreset", "none"), cfg.get("trackingSince", "")
        sdt = datetime.strptime(ss, "%Y-%m-%d") if ss else None
        sts, ckey = (sdt.timestamp() if sdt else None), f"dash:{window}:{recent_n}" + (":exp" if expand_subagents else "")
        osig = (collector.get_live_overlay_sig(conn, max(now.timestamp() - 604800, sts or 0))
            if ((bd := store.get_brain_dir()) and os.path.isdir(bd) and any(os.scandir(bd))) else "")
        sig = [list(store.get_db_version(conn)), ss, pr, td.strftime("%Y-%m-%d"), str(osig), bool(expand_subagents)]
        rkey = (store.get_db_path(data_dir), ckey)
        okc = lambda e: e and e.get("sig") == sig and (window in ("all", "today") or abs(now.timestamp() - _f(e, "ts")) < 60)
        cached = _RAM.get(rkey) if okc(_RAM.get(rkey)) else None
        if cached is None and (rkv := store.get_kv(conn, ckey)):
            with contextlib.suppress(Exception):
                if okc(ent := json.loads(zlib.decompress(base64.b85decode(rkv[2:])).decode() if rkv.startswith("z:") else rkv)):
                    _RAM[rkey] = cached = ent
        if cached is not None:
            pl = {**json.loads(json.dumps(cached["payload"])), "generatedAt": now.strftime("%Y-%m-%d %H:%M:%S"), "hookEnabled": store.get_hook_enabled()}
            return _attach_live(pl, cached.get("lastClean"), live_snap, live_ms) if live else pl
        av, ts, ms = store.detect_antigravity_app_version(), store.query_turns(conn, sts), store.query_monitor(conn, sts)
        av_v, av_s, bc, _ = av.get("version") or "", av.get("sinceIso") or "", clean_monitor_timeline(ms, 0.25), (ts and annotate_pool_anomalies(ts))
        ov, cls = build_overlap_clusters(ts) if ts else (set(), [])
        lrw = collector.collect_live_unrecorded_turns(conn, max(now.timestamp() - 691200, sts or 0))
        (gr, gn, gcal), (cr, cn, ccal) = (estimate_five_h_ratio(ts, ms, p, clean_rows=bc) for p in ("gemini", _CG))
        f5w, (rt, msp) = 1.0 / gr, (calibrate_weekly_model_rates(ts, ov, cls, ms, bc, gr, False, lrw, pr) if ts else ({}, {}))
        mf = next((d for r in ms if r.get("ok", True) and (d := _pln(r.get("iso")))), None)
        fmt = min((r["ts"] for r in ms if r.get("ok") and _valid_ok(r) and r.get("ts") is not None), default=None)
        edt = min([d for d in (_pln(r.get("endIso") or r.get("startIso")) for r in ts) if d] + ([mf] if mf else []), default=None)
        d7, d30, adt = now - timedelta(days=7), (d30 := max(now - timedelta(days=30), sdt) if sdt else now - timedelta(days=30)), sdt or edt or d30
        w0 = {"today": td, "7d": d7, "30d": d30, "all": adt}.get(window, now - timedelta(hours=24))
        wdt, (wg, wc) = (max(w0, sdt) if sdt else w0), tuple(detect_quota_week_start(ts, d7, ms, pk, bc) for pk in (_GW, _CW))
        lov = [r for r in lrw if (_tep(r, True) or 0) >= max(now.timestamp() - 604800, min(td, wdt, wg, wc).timestamp(), sts or 0)]
        cl = apply_local_token_correction(bc if abs(f5w - 0.25) < 1e-4 else clean_monitor_timeline(ms, f5w), att := ts + lov, rt, f5w, pr)[0]
        ma = summarize_clean_rows(ms, cl)
        mw = ma if (window == "all" and sdt == adt) else summarize_clean_rows([r for r in ms if r["ts"] >= wdt.timestamp()], cl, wdt.timestamp())
        _rc = lambda dt, m, p=None: reconcile_shared_pools(att, ms, rt, dt, None, None, m, f5w, pr, None, fmt, p)
        pm, rm = {}, {}
        for k, dt in (("today", td), ("week", wg), ("days30", d30), ("all", adt), ("window", wdt)):
            if (k == "all" and adt == d30) or (k == "window" and wdt == adt):
                rm[k], _ = rm["days30" if k == "all" else "all"], (k == "all" and pm.__setitem__(k, pm["days30"]))
            else:
                k != "window" and pm.__setitem__(k, summarize_period(ts, dt, rt, None, f5w, pr))
                rm[k] = _rc(dt, mw if k == "window" else summarize_clean_rows(ms, cl, dt.timestamp(), need_raw=False), pm.get(k) if not lov else None)
        rwc, bm = (rm["week"] if wc == wg else _rc(wc, summarize_clean_rows(ms, cl, wc.timestamp(), need_raw=False))), {}
        for r in (x for x in ts if x.get("status") != "long_gap" and not x.get("_is_excursion")):
            cv, hm, sbm = store.is_current_app_version_row(r, av), str(r.get("model") or "auto"), _sm(r)
            its = ([(k, (v["input"], v["cacheRead"], v["output"]), int(k == (hm if hm in sbm else sorted(sbm)[0])), int(v["count"]))
                for k, v in sbm.items()] if sbm else [(hm, _tok(r)[:3], 1, int(r.get("invocations", 1)))])
            for mk, (ti, tc, to), at, stc in its:
                g = bm.setdefault(mk, [0, 0, 0, 0, 0, 0, 0, 0, 0.0])
                g[:5], g[5:8] = [g[0] + at, g[1] + stc, g[2] + ti, g[3] + tc, g[4] + to], ([g[5] + ti, g[6] + tc, g[7] + stc] if cv else g[5:8])
                g[8] += eq_input_1m((ti, tc, to), mk) * wr if (wr := resolve_model_rate(mk, rt, pr)[0]) is not None else 0.0
        tall = sum(g[2] + g[3] + g[4] for g in bm.values())
        mt = [(m, _CG if _is3p(m) else "gemini", g, g[2] + g[3] + g[4], g[5] + g[6], *resolve_model_rate(m, rt, pr)) for m, g in sorted(bm.items())]
        pt = {pn: sum(_r4(g[8]) for _, p, g, tot, _, wr, _, _ in mt if p == pn and wr is not None and tot > 0) for pn in ("gemini", _CG)}
        mout = sorted([{"model": m, "pool": pn, "turns": g[0], "steps": g[1], "inTok": g[2], "crTok": g[3], "outTok": g[4], "totalTok": tot,
            "hitPct": round(100 * g[6] / cp, 1) if cp > 0 else None, "cacheVerSteps": g[7], "rateWeekly": _r4(wr) if wr is not None else None,
            "estimated": ie, "rateKind": "pending" if wr is None else ("preset" if str(src).startswith("preset:") else ("sibling" if ie else "calibrated")),
            "rateSource": src, "rateShifted": False, "samples": len(msp.get(m, ())), "prevRateWeekly": None, "rateShiftIso": None,
            "estGw": (eg := _r4(g[8]) if (wr is not None and tot > 0) else None), "tokSharePct": _pct(tot, tall),
            "sharePct": _pct(eg, pt[pn]) if eg is not None else 0.0}
            for m, pn, g, tot, cp, wr, ie, src in mt], key=lambda x: (x["estGw"] is None, -(x["estGw"] or 0), -x["turns"]))
        ewk, cwl, rwk = (_pln(rm["week"]["coverageSinceIso"]) or wg).timestamp(), mw["clean_rows"], rm["week"]
        lwk = [r for r in lov if (_tep(r, True) or 0) >= ewk]
        fp = lambda s, sd=None: {**({"sinceDate": sd} if sd else {}), "turns": s["turns"], "steps": s["steps"], "inTok": s["in_tok"], "crTok": s["cr_tok"],
            "outTok": s["out_tok"], "localEst": _r4(s["local_est_gw"]), "localEstCg": _r4(s["local_est_cw"]),
            "hasFallbackEst": bool(s["has_fallback_est"]), "active": _r4(s["active_gw"]), "span": _r4(s["span_gw"])}
        fr = lambda rc: {k: rc[k] for k in ("hasFallbackEst", "coveragePartial", "coverageSinceIso", "gemini", _CG)}
        fa = lambda m: {f"{p}{u}": _r4(v) for u, (a, i, o) in (("Gw", m["att"]["gw"]), ("Cw", m["att"]["cw"]))
            for p, v in (("active", a), ("idle", i + o), ("onlineIdle", i), ("offline", o))}
        unc = sum(sum(_tok(r)[:3]) for r in att if r.get("status") != "long_gap" and (_tep(r, True) or 0) >= wdt.timestamp()
            and _turn_est(r, rt, None, pr)[0] is None)
        exc_c = sum(1 for i, c in enumerate(cwl) if (c["excursion"] or c["excursionRecovery"]) and (i == 0 or not cwl[i - 1]["excursion"]))
        pl = {"ok": True, "generatedAt": now.strftime("%Y-%m-%d %H:%M:%S"), "hookEnabled": store.get_hook_enabled(), "ratePreset": pr, "trackingSince": ss,
            "monitorSince": mf.strftime("%Y-%m-%d %H:%M") if mf else "", "dataSince": adt.strftime("%Y-%m-%d"), "cacheFilterVersion": av_v,
            "cacheFilterSince": av_s, "missingTokens": sum(1 for r in ts if _tok(r)[3] <= 0 and str(r.get("terminationReason") or "").upper() != "ERROR"),
            "live": dict(_OFF_LIVE), "periods": {"today": fp(pm["today"]), "week": fp(pm["week"]),
                "days30": fp(pm["days30"], d30.strftime("%Y-%m-%d")), "all": fp(pm["all"], adt.strftime("%Y-%m-%d"))},
            "reconciliation": {"today": fr(rm["today"]), "days30": fr(rm["days30"]), "all": fr(rm["all"]), "window": fr(rm["window"]),
                "week": {"geminiSince": rwk["sinceIso"], "coveragePartial": rwk["coveragePartial"], "coverageSinceIso": rwk["coverageSinceIso"],
                    "claudeGptSince": rwc["sinceIso"], "claudeGptCoveragePartial": rwc["coveragePartial"], "claudeGptCoverageSinceIso": rwc["coverageSinceIso"],
                    "hasFallbackEst": rwk["hasFallbackEst"], "gemini": rwk["gemini"], _CG: rwc[_CG]}},
            "liveOverlay": {"turns": len({r.get("conv_uuid") or "" for r in lwk}), "steps": sum(_tok(r)[3] for r in lwk),
                "estGw": _r4(sum(float(_turn_est(r, rt, "gemini", pr)[0] or 0) for r in lwk)),
                "estCw": _r4(sum(float(_turn_est(r, rt, _CG, pr)[0] or 0) for r in lwk)),
                "uncalibratedTok": unc, "activeHooks": conn.execute("SELECT COUNT(*) FROM active_turns").fetchone()[0]},
            "monitor": {"window": window, "totalTicksAll": ma["total_rows"], "okTicksAll": len(ma["ok_rows"]), "totalTicksWin": mw["total_rows"],
                "okTicksWin": len(mw["ok_rows"]), "changeCountWin": len(mw["chg_rows"]), "rollbackCountWin": len(mw["rollbacks"]),
                "excursionCountWin": exc_c, "excursionTicksWin": sum(bool(c["excursion"]) for c in cwl),
                "attributionWin": fa(mw), "attributionAll": fa(ma), "series": _downsample(cwl)},
            "models": mout, "recentTurns": build_recent_turns(ts, ov, rt, f5w, pr, None, recent_n, expand_subagents),
            "diagnostics": {"version": VERSION, "appVersion": av_v, "appVersionSince": av_s, "dataDir": data_dir or store.get_data_dir(),
                "platform": sys.platform, "pythonVersion": sys.version.split()[0], "billingMode": "offline", "ratePreset": pr, "trackingSince": ss,
                "geminiRatio": {"ratio": _r4(gr), "samples": gn, "calibrated": gcal}, "cgRatio": {"ratio": _r4(cr), "samples": cn, "calibrated": ccal},
                "ledgerCount": len(ts), "monitorCount": len(ms), "falseResetCount": sum(1 for r in ts if r.get("_any_false_reset")),
                "excursionLedgerCount": sum(1 for r in ts if r.get("_is_excursion")), "excursionMonitorTicks": sum(1 for c in cl if c["excursion"])}}
        _RAM[rkey] = ent = {"sig": sig, "ts": round(now.timestamp(), 3), "payload": pl,
            "lastClean": (lc := {k: cl[-1][k] for k in (*MON_KEYS, "resets", "_conf")} if cl else None)}
        with contextlib.suppress(Exception):
            store.set_kv(conn, ckey, "z:" + base64.b85encode(zlib.compress(json.dumps(ent, ensure_ascii=False, separators=(",", ":")).encode(), 9)).decode())
            conn.commit() or conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return _attach_live(pl, lc, live_snap, live_ms) if live else pl
def perform_action(action, params=None, data_dir=None):
    pm, _ok = params or {}, lambda **kw: {"ok": True, "action": action, **kw}
    _sv = lambda k, v, m: (store.save_config({**store.load_config(data_dir), k: v}, data_dir), clear_caches(), _ok(**{k: v, "message": m}))[2]
    if action == "set_preset":
        p = str(pm.get("preset") or "none").strip()
        return _sv("ratePreset", p, f"Preset: {p}") if p in VALID_RATE_PRESETS else {"ok": False, "error": f"invalid_preset:{p}"}
    if action == "set_tracking_since":
        try:
            return _sv("trackingSince", n := store.normalize_tracking_since(pm.get("since")), f"Since: {n or 'all'}")
        except ValueError as exc:
            return {"ok": False, "error": f"invalid_tracking_since:{exc}"}
    if action == "toggle_hook":
        return _ok(hookEnabled=(e := store.set_hook_enabled((not store.get_hook_enabled()) if pm.get("enabled") is None else bool(pm["enabled"]))),
            message="Hook ON" if e else "Hook OFF")
    if action == "backfill":
        r = (collector.sync_untracked_transcripts(force_full=bool(pm.get("forceFull", False))), clear_caches())[0]
        return _ok(addedTurns=(at := int(r.get("addedTurns") or 0)), addedSteps=(s := int(r.get("addedSteps") or 0)), message=f"Synced {at}t/{s}s")
    if action == "export_summary":
        p = build_dashboard_payload("all", 10, False, data_dir=data_dir)
        g, c, tw = p["reconciliation"]["week"]["gemini"], p["reconciliation"]["week"][_CG], p["periods"]["today"]
        return _ok(filename=f"agy-usage-{datetime.now().strftime('%Y-%m-%d')}.txt", content=f"Agy Usage ({p['generatedAt']}) Today:{tw['turns']}/{tw['steps']}"
            f" -{tw['localEst']:.4f}%\nWeek Gem:-{g['poolTotal']:.3f}% (Loc -{g['localEst']:.4f}% Ext -{g['externalTotal']:.4f}%) C/G:-{c['poolTotal']:.3f}%\n")
    return {"ok": False, "error": f"unknown_action:{action}"}

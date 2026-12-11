#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Structured data aggregation, bilingual in-memory summary & control actions
for the Antigravity Usage Monitor Extensions Web UI.
Zero automatic disk report exports; zero external dependencies.
"""

import importlib
import io
import math
import os
import sys
import threading
from contextlib import redirect_stdout
from datetime import datetime, timedelta

SRC_DIR = os.path.dirname(os.path.realpath(__file__))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from __init__ import __version__
import agy_monitor
import agy_usage
from common import (
    CANONICAL_POOL_ORDER,
    detect_antigravity_app_version,
    fetch_quota_best,
    is_current_app_version_row,
    parse_iso_epoch,
    parse_local_naive,
)
from paths import ACTIVE_DIR, DATA_DIR, HOOKS_JSON_PATH, LEDGER_PATH, MONITOR_LOG

DEFAULT_POOL_LABELS = {
    "gemini_5h": "Gemini 5h",
    "gemini_weekly": "Gemini Weekly",
    "gemini_argon_5h": "Argon 5h",
    "gemini_argon_weekly": "Argon Weekly",
    "claude_gpt_5h": "Claude/GPT 5h",
    "claude_gpt_weekly": "Claude/GPT Weekly",
}

_DATA_CACHE_LOCK = threading.Lock()
_MON_ROWS_CACHE = {"key": None, "rows": None}
_CLEAN_TL_CACHE = {"key": None, "rows": None}
_CORR_TL_CACHE = {"key": None, "result": None}


def _clear_caches():
    agy_usage.clear_shared_runtime_caches()
    st_mod = sys.modules.get("session_telemetry")
    if st_mod is not None and hasattr(st_mod, "clear_caches"):
        st_mod.clear_caches()
    with _DATA_CACHE_LOCK:
        _MON_ROWS_CACHE["key"] = None
        _MON_ROWS_CACHE["rows"] = None
        _CLEAN_TL_CACHE["key"] = None
        _CLEAN_TL_CACHE["rows"] = None
        _CORR_TL_CACHE["key"] = None
        _CORR_TL_CACHE["result"] = None


def _file_stat_key(path):
    return agy_usage._file_stat_key(path)


def _load_monitor_rows_cached(monitor_log):
    return agy_usage.load_monitor_rows_cached(monitor_log)


def _clean_monitor_timeline_cached(monitor_log, mon_all, five_h_to_weekly=0.25):
    return agy_usage.clean_monitor_timeline_cached(
        monitor_log, mon_all=mon_all, five_h_to_weekly=five_h_to_weekly
    )


def _apply_token_corr_cached(
    mon_key,
    ledger_key,
    raw_clean_all,
    ledger_rows,
    weekly_rates,
    five_h_to_weekly,
    rate_preset,
    rate_schedules=None,
    live_sig=None,
):
    if not raw_clean_all:
        return [], {"tokenCorrectedGw": 0.0, "pendingPreReservationGw": 0.0}
    sched_sig = tuple(
        (
            k,
            round(float(v.get("shiftTs") or 0.0), 3),
            round(float(v.get("prevRate") or 0.0), 6),
            round(float(v.get("newRate") or 0.0), 6),
        )
        for k, v in sorted((rate_schedules or {}).items())
    )
    cache_key = (
        (mon_key, ledger_key, round(float(five_h_to_weekly), 6), str(rate_preset or "none"), sched_sig, live_sig)
        if (mon_key is not None and ledger_key is not None)
        else None
    )
    if cache_key is not None:
        with _DATA_CACHE_LOCK:
            if _CORR_TL_CACHE["key"] == cache_key and _CORR_TL_CACHE["result"] is not None:
                return _CORR_TL_CACHE["result"]
    res = agy_usage.apply_local_token_correction(
        raw_clean_all,
        ledger_rows,
        weekly_rates,
        five_h_to_weekly=five_h_to_weekly,
        rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )
    if cache_key is not None:
        with _DATA_CACHE_LOCK:
            _CORR_TL_CACHE["key"] = cache_key
            _CORR_TL_CACHE["result"] = res
    return res


def _fmt_reset_short(iso_str):
    dt = parse_local_naive(iso_str)
    return dt.strftime("%m-%d %H:%M") if dt else "-"


def _is_excursion_row(c):
    return bool(c.get("excursion"))


def _is_excursion_recovery_row(c, prev_c=None):
    if c.get("excursion_recovery") or c.get("excursionRecovery"):
        return True
    if prev_c is not None and _is_excursion_row(prev_c) and not _is_excursion_row(c):
        return True
    return False


def _is_rpc_gap_row(c):
    if "rpcGap" in c or "rpc_gap" in c:
        return bool(c.get("rpcGap") or c.get("rpc_gap"))
    orig = c.get("orig_row") if isinstance(c.get("orig_row"), dict) else {}
    local_act = int(c.get("localActive") if c.get("localActive") is not None else (orig.get("localActive") or 0))
    return bool(c.get("offline_gap")) and (not c.get("idle")) and local_act > 0


def _count_excursion_segments(clean_rows):
    segs = 0
    ticks = 0
    in_exc = False
    for idx, c in enumerate(clean_rows or []):
        prev_c = clean_rows[idx - 1] if idx > 0 else None
        if _is_excursion_row(c):
            ticks += 1
            if not in_exc:
                segs += 1
                in_exc = True
        else:
            if not in_exc and _is_excursion_recovery_row(c, prev_c):
                segs += 1
            in_exc = False
    return segs, ticks


def _build_model_rows(
    rows,
    weekly_rates,
    model_samples,
    rate_preset="none",
    app_ver_info=None,
    rate_schedules=None,
):
    by_model = {}
    for r in rows:
        if r.get("status") == "long_gap" or r.get("_is_excursion"):
            continue
        is_cur_ver = is_current_app_version_row(r, app_ver_info)
        r_ts = agy_usage._turn_epoch(r)
        hook_m = str(r.get("model") or "auto")
        by_m = agy_usage.split_turn_steps_by_model(r)
        if by_m:
            turn_target = hook_m if hook_m in by_m else sorted(by_m.keys())[0]
            for m_k, tok_m in by_m.items():
                gm = by_model.setdefault(
                    m_k,
                    {
                        "turns": 0, "steps": 0, "in": 0, "cr": 0, "out": 0,
                        "cur_in": 0, "cur_cr": 0, "cur_steps": 0, "est_gw": 0.0,
                    },
                )
                if m_k == turn_target:
                    gm["turns"] += 1
                gm["steps"] += tok_m["count"]
                gm["in"] += tok_m["input"]
                gm["cr"] += tok_m["cacheRead"]
                gm["out"] += tok_m["output"]
                if is_cur_ver:
                    gm["cur_in"] += tok_m["input"]
                    gm["cur_cr"] += tok_m["cacheRead"]
                    gm["cur_steps"] += tok_m["count"]
                w_step, _, _ = agy_usage.resolve_model_rate(
                    m_k, weekly_rates, rate_preset=rate_preset, at_ts=r_ts, rate_schedules=rate_schedules
                )
                if w_step is not None:
                    eq_step = (
                        agy_usage.W_INPUT * tok_m["input"]
                        + agy_usage.W_CACHE * tok_m["cacheRead"]
                        + agy_usage.W_OUTPUT * tok_m["output"]
                    ) / 1_000_000.0
                    gm["est_gw"] += eq_step * w_step
            continue

        g = by_model.setdefault(
            hook_m,
            {
                "turns": 0, "steps": 0, "in": 0, "cr": 0, "out": 0,
                "cur_in": 0, "cur_cr": 0, "cur_steps": 0, "est_gw": 0.0,
            },
        )
        g["turns"] += 1
        st_cnt = int(r.get("invocations", 1))
        g["steps"] += st_cnt
        tok = r.get("tokens") or {}
        in_t = int(tok.get("input") or 0)
        cr_t = int(tok.get("cacheRead") or 0)
        out_t = int(tok.get("output") or 0)
        g["in"] += in_t
        g["cr"] += cr_t
        g["out"] += out_t
        if is_cur_ver:
            g["cur_in"] += in_t
            g["cur_cr"] += cr_t
            g["cur_steps"] += st_cnt
        w_turn, _, _ = agy_usage.resolve_model_rate(
            hook_m, weekly_rates, rate_preset=rate_preset, at_ts=r_ts, rate_schedules=rate_schedules
        )
        if w_turn is not None:
            eq_turn = (
                agy_usage.W_INPUT * in_t
                + agy_usage.W_CACHE * cr_t
                + agy_usage.W_OUTPUT * out_t
            ) / 1_000_000.0
            g["est_gw"] += eq_turn * w_turn

    out = []
    pool_est_totals = {}
    tot_tok_all = 0
    for m in sorted(by_model.keys()):
        g = by_model[m]
        tot_prompt = g["in"] + g["cr"]
        tot_tok = tot_prompt + g["out"]
        tot_tok_all += tot_tok
        cur_prompt = g["cur_in"] + g["cur_cr"]
        hit_pct = round(100.0 * g["cur_cr"] / cur_prompt, 1) if cur_prompt > 0 else None
        w_rate, is_est_fb, src_m = agy_usage.resolve_model_rate(
            m, weekly_rates, rate_preset=rate_preset, rate_schedules=rate_schedules
        )
        n_clean = len(model_samples.get(m, []))
        shifted_info = (rate_schedules or {}).get(src_m) if (not str(src_m).startswith("preset:")) else None
        est_gw = round(g["est_gw"], 4) if (w_rate is not None and tot_tok > 0) else None
        pool_name = "claude_gpt" if agy_usage.is_third_party_model(m) else "gemini"
        if est_gw is not None:
            pool_est_totals[pool_name] = pool_est_totals.get(pool_name, 0.0) + est_gw
        if w_rate is None:
            rate_kind = "pending"
        elif str(src_m).startswith("preset:"):
            rate_kind = "preset"
        elif is_est_fb:
            rate_kind = "sibling"
        else:
            rate_kind = "calibrated"
        out.append(
            {
                "model": m,
                "pool": pool_name,
                "turns": g["turns"],
                "steps": g["steps"],
                "inTok": g["in"],
                "crTok": g["cr"],
                "outTok": g["out"],
                "totalTok": tot_tok,
                "hitPct": hit_pct,
                "cacheVerSteps": g["cur_steps"],
                "rateWeekly": round(w_rate, 4) if w_rate is not None else None,
                "estimated": is_est_fb,
                "rateKind": rate_kind,
                "rateSource": src_m,
                "rateShifted": bool(shifted_info),
                "prevRateWeekly": round(shifted_info["prevRate"], 4) if shifted_info else None,
                "rateShiftIso": shifted_info.get("shiftIso") if shifted_info else None,
                "samples": n_clean,
                "estGw": est_gw,
            }
        )
    for row in out:
        ev = row["estGw"]
        pool_tot = pool_est_totals.get(row["pool"], 0.0)
        row["sharePct"] = round(100.0 * ev / pool_tot, 1) if (ev is not None and pool_tot > 1e-6) else 0.0
        row["tokSharePct"] = round(100.0 * row["totalTok"] / tot_tok_all, 1) if tot_tok_all > 0 else 0.0
    out.sort(key=lambda x: (x["estGw"] is None, -(x["estGw"] or 0.0), -x["turns"]))
    return out


def _build_recent_rows(
    rows,
    overlapping,
    weekly_rates,
    recent_n=25,
    five_h_to_weekly=agy_usage.FIVE_H_TO_WEEKLY,
    rate_preset="none",
    rate_schedules=None,
):
    items = agy_usage.build_recent_display_items(rows, expand_subagents=False)
    shown = items[-recent_n:] if recent_n > 0 else []
    result = []
    for item in reversed(shown):
        met = agy_usage.compute_display_item_metrics(
            item,
            overlapping,
            weekly_rates,
            five_h_to_weekly=five_h_to_weekly,
            rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )
        rec_obj = {
            "endIso": (item["endIso"] or "")[:19].replace("T", " "),
            "workspace": item["workspace"],
            "model": met["m_disp"],
            "fullModel": str(item.get("model") or met["m_disp"]),
            "steps": met["steps"],
            "tokens": met["tok_str"],
            "est": met["est_str"].strip(),
            "obs": met["obs_str"].strip(),
            "status": met["st_label"],
            "contaminated": bool(met.get("contaminated")),
            "estEstimated": bool(met.get("est_estimated")),
        }
        grp_rows = item.get("rows") or []
        if len(grp_rows) == 1:
            r0 = grp_rows[0][1]
            by_m = agy_usage.split_turn_steps_by_model(r0)
            if by_m and len(by_m) >= 2:
                r_ts = agy_usage._turn_epoch(r0) if rate_schedules else None
                est_g = 0.0
                est_c = 0.0
                has_g = False
                has_c = False
                models_full = []
                for mk, tok_m in sorted(by_m.items()):
                    models_full.append(f"{mk} ({int(tok_m.get('count') or 0)})")
                    is_3p = agy_usage.is_third_party_model(mk)
                    if is_3p:
                        has_c = True
                    else:
                        has_g = True
                    wr, _, _ = agy_usage.resolve_model_rate(
                        mk, weekly_rates, rate_preset=rate_preset, at_ts=r_ts, rate_schedules=rate_schedules
                    )
                    if wr is not None:
                        val = agy_usage.eq_input_1m(tok_m) * float(wr)
                        if is_3p:
                            est_c += val
                        else:
                            est_g += val
                rec_obj["modelsFull"] = models_full
                rec_obj["isMixedPool"] = bool(has_g and has_c)
                if has_g and has_c:
                    rec_obj["poolSplit"] = {
                        "gemini": round(est_g, 4),
                        "claude_gpt": round(est_c, 4),
                    }
        result.append(rec_obj)
    return result


def _downsample_clean_series(clean_rows, max_points=320):
    """Preserve all cleaned change points, resets, excursion boundaries, and offline gap endpoints up to max_points."""
    n = len(clean_rows)
    if n == 0:
        return []
    exc_flags = [_is_excursion_row(c) for c in clean_rows]
    exc_rec_flags = [
        _is_excursion_recovery_row(clean_rows[i], clean_rows[i - 1] if i > 0 else None)
        for i in range(n)
    ]
    rpc_flags = [_is_rpc_gap_row(c) for c in clean_rows]

    if n <= max_points:
        indices = list(range(n))
    else:
        step = max(1, int(math.ceil(n / float(max_points))))
        idx_set = set(range(0, n, step))
        idx_set.add(n - 1)
        for i, c in enumerate(clean_rows):
            has_chg = any(c[k] > 1e-5 for k in ("dg5", "dgw", "dc5", "dcw"))
            has_rst = any(c["window_resets"].values()) or any(c["reset_flags"].values())
            exc_edge = (i > 0 and exc_flags[i] != exc_flags[i - 1]) or exc_rec_flags[i]
            if has_chg or has_rst or c["offline_gap"] or exc_edge or rpc_flags[i]:
                idx_set.add(i)
                if i > 0:
                    idx_set.add(i - 1)
        indices = sorted(idx_set)
        if len(indices) > max_points * 2:
            must_keep = {0, n - 1}
            for orig_i in indices:
                c = clean_rows[orig_i]
                exc_edge = (orig_i > 0 and exc_flags[orig_i] != exc_flags[orig_i - 1]) or exc_rec_flags[orig_i]
                if c["offline_gap"] or any(c["window_resets"].values()) or exc_edge or rpc_flags[orig_i]:
                    must_keep.add(orig_i)
                    if orig_i > 0:
                        must_keep.add(orig_i - 1)
            optional = [orig_i for orig_i in indices if orig_i not in must_keep]
            kept_set = set(must_keep)
            budget = max(0, max_points * 2 - len(must_keep))
            if optional and budget > 0:
                stride = max(1, int(math.ceil(len(optional) / float(budget))))
                for pos, orig_i in enumerate(optional):
                    if pos % stride == 0:
                        kept_set.add(orig_i)
            indices = sorted(kept_set)

    pts = []
    for i in indices:
        c = clean_rows[i]
        gap_before = float(c.get("gap_sec") or 0.0)
        is_exc = exc_flags[i]
        is_exc_rec = exc_rec_flags[i]
        is_rpc = rpc_flags[i]
        is_true_offline = bool(c["offline_gap"]) and (not is_exc) and (not is_exc_rec) and (not is_rpc)
        pts.append(
            {
                "ts": round(float(c["ts"]), 3),
                "iso": (c["iso"] or "")[:19].replace("T", " "),
                "g5": round(float(c["g5"]), 4),
                "gw": round(float(c["gw"]), 4),
                "c5": round(float(c["c5"]), 4),
                "cw": round(float(c["cw"]), 4),
                "rawG5": round(float(c["raw_g5"]), 4),
                "rawGw": round(float(c["raw_gw"]), 4),
                "rawCw": round(float(c["raw_cw"]), 4),
                "dg5": round(float(c["dg5"]), 4),
                "dgw": round(float(c["dgw"]), 4),
                "dcw": round(float(c["dcw"]), 4),
                "idle": bool(c["idle"]),
                "gapBeforeSec": round(gap_before, 1),
                "offlineGap": is_true_offline,
                "excursion": is_exc,
                "excursionRecovery": is_exc_rec,
                "rpcGap": is_rpc,
                "resetG5": bool(c["window_resets"]["g5"]),
                "resetGw": bool(c["window_resets"]["gw"]),
                "resetCw": bool(c["window_resets"]["cw"]),
                "events": [str(e) for e in (c["events"] or [])],
            }
        )
    return pts


def _build_attribution_buckets(
    window, now_dt, win_start_dt, ledger_rows, clean_rows, weekly_rates, rate_preset="none", rate_schedules=None
):
    """Build hourly (`today`/`24h`) or daily (`7d`) stacked attribution buckets."""
    buckets = []
    bmap = {}
    if window == "7d":
        start_day = win_start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        cur = start_day
        end_day = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        while cur <= end_day:
            key = cur.strftime("%Y-%m-%d")
            obj = {
                "key": key,
                "label": cur.strftime("%m-%d"),
                "gwLocal": 0.0,
                "gwMonActiveIdle": 0.0,
                "gwExtOffline": 0.0,
                "cwLocal": 0.0,
                "cwMonActiveIdle": 0.0,
                "cwExtOffline": 0.0,
            }
            buckets.append(obj)
            bmap[key] = obj
            cur += timedelta(days=1)
        key_fn = lambda dt: dt.strftime("%Y-%m-%d")
    else:
        cur = win_start_dt.replace(minute=0, second=0, microsecond=0)
        end_hr = now_dt.replace(minute=0, second=0, microsecond=0)
        while cur <= end_hr:
            key = cur.strftime("%Y-%m-%d %H")
            obj = {
                "key": key,
                "label": cur.strftime("%H:00"),
                "gwLocal": 0.0,
                "gwMonActiveIdle": 0.0,
                "gwExtOffline": 0.0,
                "cwLocal": 0.0,
                "cwMonActiveIdle": 0.0,
                "cwExtOffline": 0.0,
                "lastGemEndTs": 0.0,
                "lastCgEndTs": 0.0,
            }
            buckets.append(obj)
            bmap[key] = obj
            cur += timedelta(hours=1)
        key_fn = lambda dt: dt.strftime("%Y-%m-%d %H")

    for r in ledger_rows or []:
        if r.get("status") == "long_gap" or r.get("_is_excursion"):
            continue
        end_dt = parse_local_naive(r.get("endIso") or r.get("startIso"))
        if not end_dt or end_dt < win_start_dt:
            continue
        b = bmap.get(key_fn(end_dt))
        if not b:
            continue
        est_v = agy_usage.row_theoretical_weekly(
            r, weekly_rates, rate_preset=rate_preset, rate_schedules=rate_schedules
        )
        if est_v is None:
            continue
        r_end_ts = float(r.get("ts") or parse_iso_epoch(r.get("endIso")) or end_dt.timestamp())
        if agy_usage.is_third_party_model(r.get("model")):
            b["cwLocal"] += est_v
            if "lastCgEndTs" in b and r_end_ts > b["lastCgEndTs"]:
                b["lastCgEndTs"] = r_end_ts
        else:
            b["gwLocal"] += est_v
            if "lastGemEndTs" in b and r_end_ts > b["lastGemEndTs"]:
                b["lastGemEndTs"] = r_end_ts
        by_m_hint = agy_usage.split_turn_steps_by_model(r)
        if by_m_hint and "lastCgEndTs" in b:
            if any(agy_usage.is_third_party_model(mk) for mk in by_m_hint):
                if r_end_ts > b["lastCgEndTs"]:
                    b["lastCgEndTs"] = r_end_ts
            if any(not agy_usage.is_third_party_model(mk) for mk in by_m_hint):
                if r_end_ts > b["lastGemEndTs"]:
                    b["lastGemEndTs"] = r_end_ts

    n_clean = len(clean_rows or [])
    for idx, c in enumerate(clean_rows or []):
        prev_c = clean_rows[idx - 1] if idx > 0 else None
        if _is_excursion_row(c) or _is_excursion_recovery_row(c, prev_c):
            continue
        dt = parse_local_naive(c.get("iso"))
        if not dt:
            continue
        b = bmap.get(key_fn(dt))
        if not b:
            continue
        is_rpc = _is_rpc_gap_row(c)
        c_ts = float(c.get("ts") or dt.timestamp())
        prev_hr_b = None
        if window != "7d" and (not c["idle"]) and (dt.minute == 0 or (dt.minute == 1 and dt.second <= 30)):
            prev_hr_key = (dt.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)).strftime("%Y-%m-%d %H")
            prev_hr_b = bmap.get(prev_hr_key)

        if c["dgw"] > 0:
            if "dgw_active" in c and "dgw_idle_on" in c and "dgw_offline" in c:
                off_part = 0.0 if is_rpc else float(c["dgw_offline"] or 0.0)
                active_plus_idle = (
                    float(c["dgw"] or 0.0)
                    if is_rpc
                    else float(c["dgw_active"] or 0.0) + float(c["dgw_idle_on"] or 0.0)
                )
                b["gwExtOffline"] += off_part
                if (
                    prev_hr_b is not None
                    and active_plus_idle > 0.0
                    and prev_hr_b.get("lastGemEndTs", 0.0) > 0.0
                    and 0.0 <= (c_ts - prev_hr_b["lastGemEndTs"]) <= 120.0
                ):
                    prev_ex = max(0.0, prev_hr_b["gwLocal"] - prev_hr_b["gwMonActiveIdle"])
                    if prev_ex > 1e-4:
                        carry = min(active_plus_idle, prev_ex * 1.15 + 0.05)
                        prev_hr_b["gwMonActiveIdle"] += carry
                        active_plus_idle -= carry
                b["gwMonActiveIdle"] += active_plus_idle
            elif c["pool_gaps"]["gw"] > 300.0 and c["idle"] and not is_rpc:
                b["gwExtOffline"] += c["dgw"]
            else:
                distributed = False
                if c.get("raw_gw", c["gw"]) > c["gw"] + 0.01 and (idx + 1) < n_clean:
                    plat_val = c["gw"]
                    spanned_keys = []
                    seen_keys = set()
                    cur_key = b["key"]
                    spanned_keys.append(cur_key)
                    seen_keys.add(cur_key)
                    for j in range(idx + 1, n_clean):
                        cj = clean_rows[j]
                        if cj["pool_gaps"]["gw"] > 300.0 or (cj.get("window_resets") or {}).get("gw"):
                            break
                        if abs(cj["gw"] - plat_val) > 1e-4:
                            break
                        if cj.get("raw_gw", cj["gw"]) <= plat_val + 0.01:
                            break
                        dt_j = parse_local_naive(cj.get("iso"))
                        if dt_j:
                            kj = key_fn(dt_j)
                            if kj in bmap and kj not in seen_keys:
                                spanned_keys.append(kj)
                                seen_keys.add(kj)
                    if len(spanned_keys) >= 2:
                        sum_loc = sum(bmap[k]["gwLocal"] for k in spanned_keys)
                        if sum_loc > 1e-5:
                            to_spread = min(c["dgw"], sum_loc)
                            for k in spanned_keys:
                                bmap[k]["gwMonActiveIdle"] += to_spread * (bmap[k]["gwLocal"] / sum_loc)
                            rem = c["dgw"] - to_spread
                            if rem > 1e-6:
                                b["gwMonActiveIdle"] += rem
                            distributed = True
                if not distributed:
                    add_gw = float(c["dgw"])
                    if (
                        prev_hr_b is not None
                        and prev_hr_b.get("lastGemEndTs", 0.0) > 0.0
                        and 0.0 <= (c_ts - prev_hr_b["lastGemEndTs"]) <= 120.0
                    ):
                        prev_ex = max(0.0, prev_hr_b["gwLocal"] - prev_hr_b["gwMonActiveIdle"])
                        if prev_ex > 1e-4:
                            carry = min(add_gw, prev_ex * 1.15 + 0.05)
                            prev_hr_b["gwMonActiveIdle"] += carry
                            add_gw -= carry
                    b["gwMonActiveIdle"] += add_gw
        if c["dcw"] > 0:
            if c["pool_gaps"]["cw"] > 300.0 and c["idle"] and not is_rpc:
                b["cwExtOffline"] += c["dcw"]
            else:
                add_cw = float(c["dcw"])
                if (
                    prev_hr_b is not None
                    and prev_hr_b.get("lastCgEndTs", 0.0) > 0.0
                    and 0.0 <= (c_ts - prev_hr_b["lastCgEndTs"]) <= 120.0
                ):
                    prev_ex = max(0.0, prev_hr_b["cwLocal"] - prev_hr_b["cwMonActiveIdle"])
                    if prev_ex > 1e-4:
                        carry = min(add_cw, prev_ex * 1.15 + 0.05)
                        prev_hr_b["cwMonActiveIdle"] += carry
                        add_cw -= carry
                b["cwMonActiveIdle"] += add_cw

    out = []
    for b in buckets:
        gw_loc = round(b["gwLocal"], 4)
        gw_off = round(b["gwExtOffline"], 4)
        gw_ext_on = round(max(0.0, b["gwMonActiveIdle"] - b["gwLocal"]), 4)
        gw_tot = round(gw_loc + gw_ext_on + gw_off, 4)

        cw_loc = round(b["cwLocal"], 4)
        cw_off = round(b["cwExtOffline"], 4)
        cw_ext_on = round(max(0.0, b["cwMonActiveIdle"] - b["cwLocal"]), 4)
        cw_tot = round(cw_loc + cw_ext_on + cw_off, 4)

        out.append(
            {
                "key": b["key"],
                "label": b["label"],
                "gwLocal": gw_loc,
                "gwExtOnline": gw_ext_on,
                "gwExtOffline": gw_off,
                "gwTotal": gw_tot,
                "cwLocal": cw_loc,
                "cwExtOnline": cw_ext_on,
                "cwExtOffline": cw_off,
                "cwTotal": cw_tot,
            }
        )
    return out


def _build_external_bursts(
    clean_rows,
    ledger_rows,
    weekly_rates=None,
    max_bursts=8,
    five_h_ratio=4.0,
    rate_preset="none",
    rate_schedules=None,
):
    """
    Group consecutive external consumption minutes (gap <= 20m) into readable event bursts.
    Bridges active clusters split across a constant suffix-min clamped plateau (`raw_gw > gw`).
    """
    weekly_rates = weekly_rates or {}
    five_h_to_w = 1.0 / max(0.5, float(five_h_ratio or 4.0))
    cg_intervals = []
    gem_turns = []
    for r in ledger_rows or []:
        if r.get("status") == "long_gap" or r.get("_is_excursion"):
            continue
        s_ep = float(r.get("startTs") or parse_iso_epoch(r.get("startIso")) or 0.0)
        e_ep = float(r.get("ts") or parse_iso_epoch(r.get("endIso")) or s_ep)
        if e_ep <= 0:
            continue
        if agy_usage.is_third_party_model(r.get("model")):
            cg_intervals.append((s_ep - 60.0, e_ep + 120.0))
        else:
            est = agy_usage.row_theoretical_weekly(
                r, weekly_rates, rate_preset=rate_preset, rate_schedules=rate_schedules
            )
            if est is None:
                obs_v, _ = agy_usage.turn_measured_weekly_delta(r, five_h_to_weekly=five_h_to_w)
                est = float(obs_v or 0.0)
            gem_turns.append((s_ep, e_ep, float(est)))

    def _has_local_cg(ts_val):
        return any(a <= ts_val <= b for a, b in cg_intervals)

    conc_map = {}
    active_clusters = []
    cur_cl = None
    for idx, c in enumerate(clean_rows or []):
        prev_c = clean_rows[idx - 1] if idx > 0 else None
        is_exc_or_rec = _is_excursion_row(c) or _is_excursion_recovery_row(c, prev_c)
        is_active_tick = (not is_exc_or_rec) and (not c["idle"]) and (c["pool_gaps"]["gw"] <= 300.0)
        if is_active_tick:
            if cur_cl is None or (c["ts"] - cur_cl["end"]) > 180.0:
                if cur_cl is not None:
                    active_clusters.append(cur_cl)
                cur_cl = {"start": c["ts"], "end": c["ts"], "indices": [idx]}
            else:
                cur_cl["end"] = c["ts"]
                cur_cl["indices"].append(idx)
        else:
            if cur_cl is not None:
                active_clusters.append(cur_cl)
                cur_cl = None
    if cur_cl is not None:
        active_clusters.append(cur_cl)

    def _can_bridge_clamped_plateau(prev_cl, next_cl):
        i0 = prev_cl["indices"][-1]
        i1 = next_cl["indices"][0]
        if i1 <= i0:
            return False
        plat = clean_rows[i0]["gw"]
        if clean_rows[i0].get("raw_gw", plat) <= plat + 1e-4:
            return False
        for k in range(i0 + 1, i1 + 1):
            ck = clean_rows[k]
            if ck["pool_gaps"]["gw"] > 300.0:
                return False
            if (ck.get("window_resets") or {}).get("gw"):
                return False
            if abs(ck["gw"] - plat) > 1e-4:
                return False
            if k < i1 and ck.get("raw_gw", ck["gw"]) <= plat + 1e-4:
                return False
        return True

    merged_clusters = []
    for cl in active_clusters:
        if merged_clusters and _can_bridge_clamped_plateau(merged_clusters[-1], cl):
            merged_clusters[-1]["end"] = cl["end"]
            merged_clusters[-1]["indices"].extend(cl["indices"])
        else:
            merged_clusters.append(cl)

    ratio_5h = float(five_h_ratio or 4.0)
    cluster_deficits = []
    for cl in merged_clusters:
        mon_gw = sum(clean_rows[i]["dgw"] for i in cl["indices"])
        local_gw = sum(
            est for s_ep, e_ep, est in gem_turns
            if e_ep >= (cl["start"] - 30.0) and s_ep <= (cl["end"] + 90.0)
        )
        excess = mon_gw - local_gw
        if mon_gw > 0.15 and excess > 0.15:
            for i in cl["indices"]:
                dgw_i = clean_rows[i]["dgw"]
                if dgw_i > 1e-4:
                    conc_gw = excess * (dgw_i / mon_gw)
                    conc_g5 = min(clean_rows[i]["dg5"], conc_gw * ratio_5h)
                    conc_map[i] = (conc_gw, conc_g5)
        elif (-excess) > 0.15:
            cluster_deficits.append({"start": cl["start"], "remainingDeficit": -excess})

    events = []
    for idx, c in enumerate(clean_rows or []):
        prev_c = clean_rows[idx - 1] if idx > 0 else None
        if _is_excursion_row(c) or _is_excursion_recovery_row(c, prev_c):
            continue
        is_rpc = _is_rpc_gap_row(c)
        conc_gw, conc_g5 = conc_map.get(idx, (0.0, 0.0))
        has_token_corr = "dgw_idle_on" in c
        is_off_gem = bool(c["pool_gaps"]["gw"] > 300.0 and c["idle"] and not is_rpc)
        if has_token_corr:
            idle_gem_gw = float(c["dgw_offline"] if is_off_gem else c["dgw_idle_on"])
            idle_gem_g5 = (
                float(c["dg5"]) * (idle_gem_gw / float(c["dgw"]))
                if float(c.get("dgw") or 0.0) > 1e-6
                else (float(c["dg5"]) if c["idle"] and idle_gem_gw > 1e-4 else 0.0)
            )
            is_idle_or_off_gem = (
                idle_gem_gw > 1e-4 or (idle_gem_g5 > 0.01 and not c.get("token_corrected_gw"))
            ) and (c["idle"] or is_off_gem)
        else:
            idle_gem_gw = float(c["dgw"])
            idle_gem_g5 = float(c["dg5"])
            is_idle_or_off_gem = (c["dgw"] > 1e-4 or c["dg5"] > 0.01) and (c["idle"] or is_off_gem)

        is_conc_gem = conc_gw > 1e-4
        gem_gw_add = idle_gem_gw if is_idle_or_off_gem else conc_gw
        gem_g5_add = idle_gem_g5 if is_idle_or_off_gem else conc_g5

        # Fallback for direct callers without pre-applied `apply_local_token_correction`:
        if (
            not has_token_corr
            and is_idle_or_off_gem
            and c["idle"]
            and not is_off_gem
            and 0.98 <= c["dgw"] <= 1.05
            and 0.98 <= c["dg5"] <= 1.05
            and abs(c["dg5"] - c["dgw"]) <= 0.05
        ):
            for dcl in cluster_deficits:
                if dcl["remainingDeficit"] > 0.15 and 0.0 < (dcl["start"] - c["ts"]) <= 600.0:
                    absorbed = min(gem_gw_add, dcl["remainingDeficit"])
                    dcl["remainingDeficit"] -= absorbed
                    gem_gw_add = max(0.0, gem_gw_add - absorbed)
                    gem_g5_add = 0.0 if gem_gw_add < 0.02 else max(0.0, gem_g5_add - absorbed * ratio_5h)
                    break
            if gem_gw_add < 1e-4 and gem_g5_add < 0.01:
                is_idle_or_off_gem = False

        is_gem_ext = is_idle_or_off_gem or is_conc_gem
        is_cg_ext = (c["dcw"] > 1e-4 or c["dc5"] > 0.01) and (
            c["idle"] or (c["pool_gaps"]["cw"] > 300.0 and not is_rpc) or not _has_local_cg(c["ts"])
        )
        if not (is_gem_ext or is_cg_ext):
            continue
        is_off = (is_idle_or_off_gem and is_off_gem) or (
            is_cg_ext and c["pool_gaps"]["cw"] > 300.0 and not is_rpc
        )
        events.append(
            (
                c,
                is_gem_ext,
                is_cg_ext,
                is_off,
                is_conc_gem,
                is_idle_or_off_gem and not is_off,
                gem_gw_add,
                gem_g5_add,
                conc_gw,
            )
        )

    bursts = []
    cur = None
    for c, is_gem, is_cg, is_off, is_conc, is_idle_on, gem_gw_add, gem_g5_add, conc_gw in events:
        kind = "offline" if is_off else "online"
        if (
            cur is not None
            and cur["kind"] == kind
            and not is_off
            and (c["ts"] - cur["endTs"]) <= 1200.0
        ):
            cur["endTs"] = c["ts"]
            cur["endIso"] = (c["iso"] or "")[:19].replace("T", " ")
            cur["gwDelta"] += gem_gw_add
            cur["g5Delta"] += gem_g5_add
            cur["cwDelta"] += c["dcw"] if is_cg else 0.0
            cur["concurrentGwDelta"] += conc_gw
            cur["tickCount"] += 1
            if is_gem:
                cur["hasGem"] = True
            if is_cg:
                cur["hasCg"] = True
            if is_conc:
                cur["hasConcurrent"] = True
            if is_idle_on:
                cur["hasIdleOnline"] = True
        else:
            if cur is not None:
                bursts.append(cur)
            start_ts = c["ts"] - c["gap_sec"] if is_off and c["gap_sec"] > 0 else c["ts"]
            start_iso = (
                datetime.fromtimestamp(start_ts).strftime("%Y-%m-%d %H:%M:%S")
                if is_off and c["gap_sec"] > 0
                else (c["iso"] or "")[:19].replace("T", " ")
            )
            cur = {
                "startTs": start_ts,
                "endTs": c["ts"],
                "startIso": start_iso,
                "endIso": (c["iso"] or "")[:19].replace("T", " "),
                "kind": kind,
                "hasGem": is_gem,
                "hasCg": is_cg,
                "hasConcurrent": bool(is_conc),
                "hasIdleOnline": bool(is_idle_on),
                "gwDelta": gem_gw_add,
                "g5Delta": gem_g5_add,
                "cwDelta": c["dcw"] if is_cg else 0.0,
                "concurrentGwDelta": conc_gw,
                "tickCount": 1,
            }
    if cur is not None:
        bursts.append(cur)

    out = []
    for b in reversed(bursts):
        if b["gwDelta"] < 0.005 and b["cwDelta"] < 0.005 and b["g5Delta"] < 0.05:
            continue
        if b["hasGem"] and b["hasCg"]:
            pool = "both"
        elif b["hasCg"]:
            pool = "claude_gpt"
        else:
            pool = "gemini"
        dur_min = max(1, int(round((b["endTs"] - b["startTs"]) / 60.0)))
        out.append(
            {
                "startIso": b["startIso"],
                "endIso": b["endIso"],
                "durationMin": dur_min,
                "kind": b["kind"],
                "pool": pool,
                "hasConcurrent": bool(b["hasConcurrent"]),
                "hasIdleOnline": bool(b["hasIdleOnline"]),
                "concurrentGwDelta": round(b["concurrentGwDelta"], 4),
                "gwDelta": round(b["gwDelta"], 4),
                "g5Delta": round(b["g5Delta"], 4),
                "cwDelta": round(b["cwDelta"], 4),
                "tickCount": b["tickCount"],
            }
        )
        if len(out) >= max_bursts:
            break
    return out


def _fmt_human_change_tag(r, c_item, kind):
    if kind == "excursion":
        return "服务端异常恢复"
    if kind == "rpc_gap" and c_item:
        return f"接口暂断({agy_monitor._fmt_gap_duration(c_item['gap_sec'])})"
    if kind == "offline" and c_item:
        return f"休眠期间({agy_monitor._fmt_gap_duration(c_item['gap_sec'])})"
    if kind == "reset":
        return "额度重置"
    idle_s = r.get("idleSec")
    if kind == "idle":
        if idle_s is not None:
            return f"别人用了(闲置{agy_monitor._fmt_gap_duration(float(idle_s))})"
        return "别人用了"
    act = int(r.get("localActive") or 0)
    if act > 0 or (idle_s is not None and float(idle_s) <= 65.0):
        return "你正在用"
    if idle_s is not None:
        return f"你刚用完({int(float(idle_s))}秒前)"
    return "你在使用"


def _order_pool_keys(keys):
    seen = set()
    ordered = []
    for k in CANONICAL_POOL_ORDER:
        if k in keys and k not in seen:
            ordered.append(k)
            seen.add(k)
    for k in sorted(keys):
        if k not in seen:
            ordered.append(k)
            seen.add(k)
    return ordered


def _sanitize_live_snap_against_clean(live_snap, clean_rows):
    """Replace stale pre-reset replica readings in live_snap with monotonic cleaned values."""
    if not isinstance(live_snap, dict) or not live_snap.get("pools") or not clean_rows:
        return live_snap
    core_map = (
        ("gemini_5h", "g5"),
        ("gemini_weekly", "gw"),
        ("claude_gpt_5h", "c5"),
        ("claude_gpt_weekly", "cw"),
    )
    latest_c = clean_rows[-1]
    clean_resets = latest_c.get("resets") or {}
    raw_pools = live_snap.get("pools") or {}
    new_pools = dict(raw_pools)
    changed = False

    for live_k, pk in core_map:
        lp = raw_pools.get(live_k)
        if not isinstance(lp, dict):
            continue
        win_conf = latest_c.get("window_confirmed")
        if isinstance(win_conf, dict) and win_conf.get(pk) is False:
            continue
        clean_res_s = str(clean_resets.get(pk) or "")
        clean_ep = parse_iso_epoch(clean_res_s) if clean_res_s else None
        live_res_s = str(lp.get("resetsAt") or "")
        live_ep = parse_iso_epoch(live_res_s) if live_res_s else None
        clean_v = float(latest_c.get(pk) or 0.0)
        live_v = float(lp.get("usedPercent") or 0.0) if lp.get("usedPercent") is not None else None

        is_stale = False
        if live_ep is not None and clean_ep is not None and live_ep < clean_ep - 120.0:
            is_stale = True
        elif (not clean_res_s) and clean_v < 1.0 and live_ep is not None and live_v is not None and live_v > 3.0:
            is_stale = True

        if is_stale:
            upd = dict(lp)
            upd["usedPercent"] = round(clean_v, 6)
            upd["resetsAt"] = clean_res_s
            upd["staleReplicaFiltered"] = True
            new_pools[live_k] = upd
            changed = True

    if not changed:
        return live_snap
    out = dict(live_snap)
    out["pools"] = new_pools
    return out


def build_dashboard_payload(window="24h", recent_n=25, live=True):
    """Build complete JSON payload for the Extensions sidebar dashboard."""
    now = datetime.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if window == "today":
        win_start_dt = today_start
    elif window == "7d":
        win_start_dt = now - timedelta(days=7)
    else:
        window = "24h"
        win_start_dt = now - timedelta(hours=24)

    rate_preset = agy_usage.get_rate_preset()
    app_ver_info = detect_antigravity_app_version()

    live_snap = None
    live_ms = 0
    if live:
        live_snap, live_ms = fetch_quota_best(timeout_sec=5.0)

    cal_snap = agy_usage.get_calibration_snapshot_cached(MONITOR_LOG, LEDGER_PATH)
    mon_stat_key = cal_snap["monStatKey"]
    ledger_stat_key = cal_snap["ledgerStatKey"]
    mon_all = cal_snap["monAll"]
    base_clean = cal_snap["baseClean"]
    ledger_rows = cal_snap["ledgerRows"]
    overlapping = cal_snap["overlapping"]
    gem_ratio = cal_snap["gemRatio"]
    gem_n = cal_snap["gemN"]
    gem_cal = cal_snap["gemCal"]
    cg_ratio = cal_snap["cgRatio"]
    cg_n = cal_snap["cgN"]
    cg_cal = cal_snap["cgCal"]
    weekly_rates = cal_snap["weeklyRates"]
    model_samples = cal_snap["modelSamples"]
    rate_schedules = cal_snap["rateSchedules"]
    five_h_to_w = 1.0 / gem_ratio

    days7_start = now - timedelta(days=7)
    quota_wk_start = agy_usage.detect_quota_week_start(
        ledger_rows, days7_start, monitor_rows=mon_all, pool_key="gemini_weekly", clean_rows=base_clean
    )
    cg_wk_start = agy_usage.detect_quota_week_start(
        ledger_rows, days7_start, monitor_rows=mon_all, pool_key="claude_gpt_weekly", clean_rows=base_clean
    )

    if ledger_rows:
        today_sum = agy_usage.summarize_period(
            ledger_rows,
            today_start,
            weekly_rates,
            five_h_to_weekly=five_h_to_w,
            rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )
        week_sum = agy_usage.summarize_period(
            ledger_rows,
            quota_wk_start,
            weekly_rates,
            five_h_to_weekly=five_h_to_w,
            rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )
        model_rows = _build_model_rows(
            ledger_rows,
            weekly_rates,
            model_samples,
            rate_preset=rate_preset,
            app_ver_info=app_ver_info,
            rate_schedules=rate_schedules,
        )
        recent_rows = _build_recent_rows(
            ledger_rows,
            overlapping,
            weekly_rates,
            recent_n=recent_n,
            five_h_to_weekly=five_h_to_w,
            rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )
        missing_tok = sum(1 for r in ledger_rows if not (r.get("tokens") or {}).get("billedSteps"))
    else:
        today_sum = {
            "turns": 0, "steps": 0, "cg_turns": 0, "cg_steps": 0,
            "in_tok": 0, "cr_tok": 0, "out_tok": 0,
            "local_est_gw": 0.0, "local_est_cw": 0.0, "has_fallback_est": False,
            "active_gw": 0.0, "span_gw": 0.0, "active_cw": 0.0, "span_cw": 0.0,
            "long_gap_count": 0, "false_reset_count": 0,
        }
        week_sum = dict(today_sum)
        model_rows = []
        recent_rows = []
        missing_tok = 0

    live_cutoff_ts = max(
        now.timestamp() - 7.0 * 86400.0,
        min(today_start, win_start_dt, quota_wk_start, cg_wk_start).timestamp(),
    )
    live_rows = agy_usage.collect_live_unrecorded_turns(ledger_rows, live_cutoff_ts)
    attr_rows = ledger_rows + live_rows
    live_steps_tot = sum(int((r.get("tokens") or {}).get("billedSteps") or 0) for r in live_rows)
    max_live_ts = max((float(r.get("ts") or 0.0) for r in live_rows), default=0.0)
    live_sig = (len(live_rows), live_steps_tot, round(max_live_ts, 1))

    raw_clean_all = (
        base_clean
        if abs(five_h_to_w - 0.25) < 1e-4
        else _clean_monitor_timeline_cached(MONITOR_LOG, mon_all, five_h_to_weekly=five_h_to_w)
    )
    clean_all, _corr_meta = _apply_token_corr_cached(
        mon_stat_key,
        ledger_stat_key,
        raw_clean_all,
        attr_rows,
        weekly_rates,
        five_h_to_w,
        rate_preset,
        rate_schedules=rate_schedules,
        live_sig=live_sig,
    )
    live_snap = _sanitize_live_snap_against_clean(live_snap, clean_all)

    # Dynamic multi-subscription pool rendering
    pools_out = {}
    live_pools = (live_snap or {}).get("pools") or {}
    raw_order = (live_snap or {}).get("poolOrder") or list(live_pools.keys())
    pool_order = _order_pool_keys(raw_order)
    for key in pool_order:
        p = live_pools.get(key)
        if not isinstance(p, dict) or p.get("usedPercent") is None:
            continue
        used = round(float(p["usedPercent"]), 4)
        rem = round(max(0.0, 100.0 - used), 4)
        label = DEFAULT_POOL_LABELS.get(key) or p.get("groupLabel") or p.get("bucketId") or key
        pools_out[key] = {
            "key": key,
            "label": label,
            "bucketId": p.get("bucketId") or key,
            "family": p.get("family") or "other",
            "cadence": p.get("cadence") or "other",
            "used": used,
            "remaining": rem,
            "resetsAt": p.get("resetsAt") or "",
            "resetShort": _fmt_reset_short(p.get("resetsAt")),
            "description": p.get("description") or "",
            "disabled": bool(p.get("disabled")),
        }
    pool_order = [k for k in pool_order if k in pools_out]
    billing_mode = (live_snap or {}).get("billingMode") or ("subscription" if pools_out else "offline")

    cutoff_ts = win_start_dt.timestamp()
    mon_win = [r for r in mon_all if agy_monitor._row_ts(r) >= cutoff_ts]
    win_summary = agy_monitor.summarize_clean_rows(mon_win, clean_all, since_ts=cutoff_ts)
    all_summary = agy_monitor.summarize_clean_rows(mon_all, clean_all)
    today_mon_summary = agy_monitor.summarize_clean_rows(
        mon_all, clean_all, since_ts=today_start.timestamp()
    )
    wk_gem_summary = agy_monitor.summarize_clean_rows(
        mon_all, clean_all, since_ts=quota_wk_start.timestamp()
    )
    wk_cg_summary = (
        wk_gem_summary
        if cg_wk_start == quota_wk_start
        else agy_monitor.summarize_clean_rows(
            mon_all, clean_all, since_ts=cg_wk_start.timestamp()
        )
    )
    ts_24h = (now - timedelta(hours=24)).timestamp()
    ts_7d = (now - timedelta(days=7)).timestamp()
    clean_24h = [c for c in clean_all if c["ts"] >= ts_24h]
    clean_7d = [c for c in clean_all if c["ts"] >= ts_7d]

    rec_today = agy_usage.reconcile_shared_pools(
        attr_rows, mon_all, weekly_rates, today_start,
        live_snap=live_snap, mon_summary=today_mon_summary,
        five_h_to_weekly=five_h_to_w, rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )
    rec_wk_gem = agy_usage.reconcile_shared_pools(
        attr_rows, mon_all, weekly_rates, quota_wk_start,
        live_snap=live_snap, mon_summary=wk_gem_summary,
        five_h_to_weekly=five_h_to_w, rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )
    rec_wk_cg = (
        rec_wk_gem
        if cg_wk_start == quota_wk_start
        else agy_usage.reconcile_shared_pools(
            attr_rows, mon_all, weekly_rates, cg_wk_start,
            live_snap=live_snap, mon_summary=wk_cg_summary,
            five_h_to_weekly=five_h_to_w, rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )
    )
    rec_win = agy_usage.reconcile_shared_pools(
        attr_rows, mon_all, weekly_rates, win_start_dt,
        live_snap=live_snap, mon_summary=win_summary,
        five_h_to_weekly=five_h_to_w, rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )

    # Compute live overlay & uncalibrated-token metrics for anti-misattribution hints
    active_hooks_cnt = 0
    if ACTIVE_DIR and os.path.isdir(ACTIVE_DIR):
        try:
            active_hooks_cnt = sum(1 for fn in os.listdir(ACTIVE_DIR) if fn.endswith(".json"))
        except OSError:
            active_hooks_cnt = 0

    eff_wk_cut = parse_local_naive(rec_wk_gem.get("coverageSinceIso") or "")
    eff_wk_ts = eff_wk_cut.timestamp() if eff_wk_cut else quota_wk_start.timestamp()
    live_convs_wk = set()
    live_steps_wk = 0
    live_est_gw = 0.0
    live_est_cw = 0.0
    for lr in live_rows:
        if float(lr.get("ts") or 0.0) < eff_wk_ts:
            continue
        live_convs_wk.add(lr.get("conversationUuid") or lr.get("conversationId") or "")
        live_steps_wk += int((lr.get("tokens") or {}).get("billedSteps") or 0)
        est_v = agy_usage.row_theoretical_weekly(
            lr, weekly_rates, rate_preset=rate_preset, rate_schedules=rate_schedules
        )
        if est_v is not None:
            if agy_usage.is_third_party_model(lr.get("model")):
                live_est_cw += float(est_v)
            else:
                live_est_gw += float(est_v)

    uncal_tok_win = 0
    for ar in attr_rows:
        if ar.get("status") == "long_gap" or float(ar.get("ts") or 0.0) < cutoff_ts:
            continue
        est_v, _, _ = agy_usage.row_theoretical_weekly_info(
            ar, weekly_rates, rate_preset=rate_preset, rate_schedules=rate_schedules
        )
        if est_v is None:
            uncal_tok_win += int((ar.get("tokens") or {}).get("total") or 0)

    live_overlay = {
        "turns": len(live_convs_wk),
        "steps": live_steps_wk,
        "estGw": round(live_est_gw, 4),
        "estCw": round(live_est_cw, 4),
        "uncalibratedTok": uncal_tok_win,
        "activeHooks": active_hooks_cnt,
    }

    clean_win = win_summary.get("clean_rows") or []
    exc_count_win, exc_ticks_win = _count_excursion_segments(clean_win)
    chg_candidates = []
    for ci, c in enumerate(clean_win):
        prev_c = clean_win[ci - 1] if ci > 0 else None
        is_exc = _is_excursion_row(c)
        is_exc_rec = _is_excursion_recovery_row(c, prev_c)
        is_rpc = _is_rpc_gap_row(c)
        is_win_rst = any((c.get("window_resets") or {}).values())
        has_visible_delta = (
            c["dgw"] >= 0.0005
            or c["dcw"] >= 0.0005
            or c["dg5"] >= 0.005
        )
        if is_win_rst or has_visible_delta or is_exc_rec:
            if is_exc or is_exc_rec:
                kind = "excursion"
            elif is_rpc:
                kind = "rpc_gap"
            elif bool(c["offline_gap"]):
                kind = "offline"
            elif is_win_rst:
                kind = "reset"
            elif bool(c["idle"]):
                kind = "idle"
            else:
                kind = "active"
            chg_candidates.append((c["orig_row"], c, kind))

    # Preserve last 50 overall PLUS guaranteed up to 30 ext (idle/offline) and 20 reset entries across window
    n_chg = len(chg_candidates)
    selected_idx = set(range(max(0, n_chg - 50), n_chg))
    ext_idxs = [i for i, (_, _, k) in enumerate(chg_candidates) if k in ("idle", "offline")]
    rst_idxs = [i for i, (_, _, k) in enumerate(chg_candidates) if k == "reset"]
    selected_idx.update(ext_idxs[-30:])
    selected_idx.update(rst_idxs[-20:])

    recent_changes = []
    for idx_c in sorted(selected_idx, reverse=True):
        r, c_item, kind = chg_candidates[idx_c]
        recent_changes.append(
            {
                "iso": (r.get("iso") or "")[:19].replace("T", " "),
                "g5": round(c_item["g5"], 4),
                "dg5": round(c_item["dg5"], 4),
                "gw": round(c_item["gw"], 4),
                "dgw": round(c_item["dgw"], 4),
                "cw": round(c_item["cw"], 4),
                "dcw": round(c_item["dcw"], 4),
                "rawDg5": round(float(r.get("dg5") or 0.0), 4),
                "rawDgw": round(float(r.get("dgw") or 0.0), 4),
                "idleSec": r.get("idleSec"),
                "gapSec": c_item.get("gap_sec"),
                "localActive": int(r.get("localActive") or 0),
                "tag": agy_monitor.fmt_idle_tag(r),
                "tagHuman": _fmt_human_change_tag(r, c_item, kind),
                "kind": kind,
            }
        )

    bursts_24h = _build_external_bursts(
        clean_24h,
        attr_rows,
        weekly_rates,
        max_bursts=24,
        five_h_ratio=gem_ratio,
        rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )
    bursts_7d = _build_external_bursts(
        clean_7d,
        attr_rows,
        weekly_rates,
        max_bursts=60,
        five_h_ratio=gem_ratio,
        rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )
    if window == "24h":
        bursts_win = bursts_24h
    elif window == "7d":
        bursts_win = bursts_7d
    else:
        bursts_win = _build_external_bursts(
            clean_win,
            attr_rows,
            weekly_rates,
            max_bursts=24,
            five_h_ratio=gem_ratio,
            rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )

    ui_version = ""
    try:
        ui_version = str(int(os.stat(os.path.join(SRC_DIR, "dashboard_ui.py")).st_mtime))
    except OSError:
        pass

    recent_fail_streak = 0
    for r in reversed(mon_all):
        if r.get("ok"):
            break
        recent_fail_streak += 1
    transcript_sync_turns = sum(1 for r in ledger_rows if r.get("status") == "transcript_only")

    return {
        "ok": True,
        "uiVersion": ui_version,
        "generatedAt": now.strftime("%Y-%m-%d %H:%M:%S"),
        "hookEnabled": agy_usage.get_hook_enabled(HOOKS_JSON_PATH),
        "ratePreset": rate_preset,
        "live": {
            "source": (live_snap or {}).get("source") or "offline",
            "billingMode": billing_mode,
            "plan": (live_snap or {}).get("plan") or "",
            "ms": live_ms,
            "poolOrder": pool_order,
            "pools": pools_out,
        },
        "periods": {
            "today": {
                "turns": today_sum["turns"],
                "steps": today_sum["steps"],
                "inTok": today_sum["in_tok"],
                "crTok": today_sum["cr_tok"],
                "outTok": today_sum["out_tok"],
                "localEst": round(today_sum["local_est_gw"], 4),
                "localEstCg": round(today_sum["local_est_cw"], 4),
                "hasFallbackEst": bool(today_sum.get("has_fallback_est")),
                "active": round(today_sum["active_gw"], 4),
                "span": round(today_sum["span_gw"], 4),
            },
            "week": {
                "turns": week_sum["turns"],
                "steps": week_sum["steps"],
                "inTok": week_sum["in_tok"],
                "crTok": week_sum["cr_tok"],
                "outTok": week_sum["out_tok"],
                "localEst": round(week_sum["local_est_gw"], 4),
                "localEstCg": round(week_sum["local_est_cw"], 4),
                "hasFallbackEst": bool(week_sum.get("has_fallback_est")),
                "active": round(week_sum["active_gw"], 4),
                "span": round(week_sum["span_gw"], 4),
            },
        },
        "reconciliation": {
            "today": {
                "hasFallbackEst": rec_today["hasFallbackEst"],
                "coveragePartial": bool(rec_today.get("coveragePartial")),
                "coverageSinceIso": rec_today.get("coverageSinceIso") or rec_today.get("sinceIso") or "",
                "gemini": rec_today["gemini"],
                "claude_gpt": rec_today["claude_gpt"],
            },
            "week": {
                "geminiSince": rec_wk_gem["sinceIso"],
                "coveragePartial": bool(rec_wk_gem.get("coveragePartial")),
                "coverageSinceIso": rec_wk_gem.get("coverageSinceIso") or rec_wk_gem["sinceIso"],
                "claudeGptSince": rec_wk_cg["sinceIso"],
                "claudeGptCoveragePartial": bool(rec_wk_cg.get("coveragePartial")),
                "claudeGptCoverageSinceIso": rec_wk_cg.get("coverageSinceIso") or rec_wk_cg["sinceIso"],
                "hasFallbackEst": rec_wk_gem["hasFallbackEst"],
                "gemini": rec_wk_gem["gemini"],
                "claude_gpt": rec_wk_cg["claude_gpt"],
            },
            "window": {
                "hasFallbackEst": rec_win["hasFallbackEst"],
                "coveragePartial": bool(rec_win.get("coveragePartial")),
                "coverageSinceIso": rec_win.get("coverageSinceIso") or rec_win.get("sinceIso") or "",
                "gemini": rec_win["gemini"],
                "claude_gpt": rec_win["claude_gpt"],
            },
        },
        "liveOverlay": live_overlay,
        "monitor": {
            "window": window,
            "totalTicksAll": all_summary["total_rows"],
            "okTicksAll": len(all_summary["ok_rows"]),
            "totalTicksWin": win_summary["total_rows"],
            "okTicksWin": len(win_summary["ok_rows"]),
            "changeCountWin": len(win_summary["chg_rows"]),
            "rollbackCountWin": len(win_summary["rollbacks"]),
            "excursionCountWin": exc_count_win,
            "excursionTicksWin": exc_ticks_win,
            "attributionWin": {
                "activeGw": round(win_summary["active_gw_up"], 4),
                "idleGw": round(win_summary["idle_gw_up"], 4),
                "onlineIdleGw": round(win_summary["online_idle_gw_up"], 4),
                "offlineGw": round(win_summary["offline_gw_up"], 4),
                "activeCw": round(win_summary["active_cw_up"], 4),
                "idleCw": round(win_summary["idle_cw_up"], 4),
                "onlineIdleCw": round(win_summary["online_idle_cw_up"], 4),
                "offlineCw": round(win_summary["offline_cw_up"], 4),
            },
            "attributionAll": {
                "activeGw": round(all_summary["active_gw_up"], 4),
                "idleGw": round(all_summary["idle_gw_up"], 4),
                "onlineIdleGw": round(all_summary["online_idle_gw_up"], 4),
                "offlineGw": round(all_summary["offline_gw_up"], 4),
                "activeCw": round(all_summary["active_cw_up"], 4),
                "idleCw": round(all_summary["idle_cw_up"], 4),
                "onlineIdleCw": round(all_summary["online_idle_cw_up"], 4),
                "offlineCw": round(all_summary["offline_cw_up"], 4),
            },
            "series": _downsample_clean_series(clean_win),
            "buckets": _build_attribution_buckets(
                window,
                now,
                win_start_dt,
                attr_rows,
                clean_win,
                weekly_rates,
                rate_preset=rate_preset,
                rate_schedules=rate_schedules,
            ),
            "externalBursts": bursts_win,
            "externalBursts24h": bursts_24h,
            "externalBursts7d": bursts_7d,
            "recentChanges": recent_changes,
        },
        "models": model_rows,
        "cacheFilterVersion": app_ver_info.get("version") or "",
        "cacheFilterSince": app_ver_info.get("sinceIso") or "",
        "recentTurns": recent_rows,
        "missingTokens": missing_tok,
        "diagnostics": {
            "version": __version__,
            "appVersion": app_ver_info.get("version") or "",
            "appVersionSince": app_ver_info.get("sinceIso") or "",
            "dataDir": DATA_DIR,
            "platform": sys.platform,
            "pythonVersion": sys.version.split()[0],
            "billingMode": billing_mode,
            "plan": (live_snap or {}).get("plan") or "",
            "ratePreset": rate_preset,
            "poolKeys": pool_order,
            "geminiRatio": {"ratio": round(gem_ratio, 4), "samples": gem_n, "calibrated": gem_cal},
            "cgRatio": {"ratio": round(cg_ratio, 4), "samples": cg_n, "calibrated": cg_cal},
            "ledgerCount": len(ledger_rows),
            "transcriptSyncTurns": transcript_sync_turns,
            "monitorCount": len(mon_all),
            "consecutiveMonFailures": recent_fail_streak,
        },
    }


def _render_in_memory_summary(lang="zh-CN"):
    """Build a crisp plain-text summary strictly in memory (zero disk writes)."""
    payload = build_dashboard_payload(window="24h", recent_n=10, live=False)
    is_en = str(lang or "").lower().startswith("en")
    diag = payload["diagnostics"]
    rec_wk = payload["reconciliation"]["week"]
    gem = rec_wk["gemini"]
    cg = rec_wk["claude_gpt"]
    today_p = payload["periods"]["today"]
    week_p = payload["periods"]["week"]

    lines = []
    if is_en:
        lines.append(f"Antigravity Usage Monitor Summary ({payload['generatedAt']})")
        lines.append(
            f"Version: v{diag['version']} | Billing: {diag['billingMode']} | Preset: {diag.get('ratePreset', 'none')} | Gemini 5h:Weekly = {diag['geminiRatio']['ratio']:.2f}:1"
        )
        lines.append("")
        cg_today_en = f" | C/G Est: -{today_p['localEstCg']:.4f}%" if float(today_p.get("localEstCg") or 0.0) > 1e-4 else ""
        lines.append(f"[Today] Turns/Steps: {today_p['turns']}/{today_p['steps']} | Tokens: {today_p['inTok']:,}/{today_p['crTok']:,}/{today_p['outTok']:,} | Local Est: -{today_p['localEst']:.4f}%{cg_today_en}")
        lines.append(f"[This Week] Turns/Steps: {week_p['turns']}/{week_p['steps']} | Gemini Total: -{gem['poolTotal']:.3f}% (Local: -{gem['localEst']:.4f}%, External: -{gem['externalTotal']:.4f}%, Sleep: -{gem['monOffline']:.4f}%)")
        if float(gem.get("tokenCorrectedGw") or 0.0) > 0.01:
            lines.append(f"  * Adjusted {gem['tokenCorrectedGw']:.2f}% pre-reservation shift via local tokens")
        if float(gem.get("pendingPreReservation") or 0.0) > 0.05:
            lines.append(f"  * Tail includes ~{gem['pendingPreReservation']:.2f}% pending pre-reservation (stripped via local tokens)")
        lines.append(f"[Claude/GPT Week] Total: -{cg['poolTotal']:.3f}% (Local: -{cg['localEst']:.4f}%, External: -{cg['externalTotal']:.4f}%)")
        lines.append("")
        lines.append("[Calibrated Models]")
        for m in payload["models"][:15]:
            suffix = " (preset)" if m.get("rateKind") == "preset" else (" (est)" if m.get("estimated") else "")
            if m["rateWeekly"] is not None:
                shift_note = f" (prev {m['prevRateWeekly']:.2f})" if m.get("rateShifted") and m.get("prevRateWeekly") is not None else ""
                r_str = f"{m['rateWeekly']:.4f}%/1M EqIn{shift_note}{suffix}"
            else:
                r_str = "pending"
            hit_str = f"{m['hitPct']:.1f}%" if m.get("hitPct") is not None else "-"
            lines.append(f"  - {m['model']}: {m['turns']}t/{m['steps']}s, hit={hit_str}, rate={r_str}")
    else:
        lines.append(f"Antigravity Usage Monitor 用量摘要 ({payload['generatedAt']})")
        lines.append(
            f"版本: v{diag['version']} | 计费模式: {diag['billingMode']} | 单价预设: {diag.get('ratePreset', 'none')} | Gemini 5h:周 比例 = {diag['geminiRatio']['ratio']:.2f}:1"
        )
        lines.append("")
        cg_today_zh = f" | C/G理论: -{today_p['localEstCg']:.4f}%" if float(today_p.get("localEstCg") or 0.0) > 1e-4 else ""
        lines.append(f"[今日] 对话/步数: {today_p['turns']}/{today_p['steps']} | Token(In/Cache/Out): {today_p['inTok']:,}/{today_p['crTok']:,}/{today_p['outTok']:,} | 本机理论: -{today_p['localEst']:.4f}%{cg_today_zh}")
        lines.append(f"[本周] 对话/步数: {week_p['turns']}/{week_p['steps']} | Gemini 全池: -{gem['poolTotal']:.3f}% (本机: -{gem['localEst']:.4f}%, 他人: -{gem['externalTotal']:.4f}%, 休眠: -{gem['monOffline']:.4f}%)")
        if float(gem.get("tokenCorrectedGw") or 0.0) > 0.01:
            lines.append(f"  * 已按本机 Token 修正预扣错位 {gem['tokenCorrectedGw']:.2f}%")
        if float(gem.get("pendingPreReservation") or 0.0) > 0.05:
            lines.append(f"  * 当前尾部含未结算预扣约 {gem['pendingPreReservation']:.2f}%（已按 Token 暂扣除）")
        lines.append(f"[Claude/GPT 本周] 全池: -{cg['poolTotal']:.3f}% (本机: -{cg['localEst']:.4f}%, 他人: -{cg['externalTotal']:.4f}%)")
        lines.append("")
        lines.append("[已校准模型]")
        for m in payload["models"][:15]:
            suffix = " (预设)" if m.get("rateKind") == "preset" else (" (估)" if m.get("estimated") else "")
            if m["rateWeekly"] is not None:
                shift_note = f" (原{m['prevRateWeekly']:.2f})" if m.get("rateShifted") and m.get("prevRateWeekly") is not None else ""
                r_str = f"{m['rateWeekly']:.4f}%/1M等效{shift_note}{suffix}"
            else:
                r_str = "待采集"
            hit_str = f"{m['hitPct']:.1f}%" if m.get("hitPct") is not None else "-"
            lines.append(f"  - {m['model']}: {m['turns']}轮/{m['steps']}步, 命中={hit_str}, 单价={r_str}")

    return "\n".join(lines) + "\n"


_SESS_MOD_MTIME = None


def _get_session_telemetry_module():
    global _SESS_MOD_MTIME
    import session_telemetry

    fpath = getattr(session_telemetry, "__file__", None)
    if fpath:
        try:
            mt = os.stat(fpath).st_mtime
            if _SESS_MOD_MTIME is not None and mt > _SESS_MOD_MTIME:
                session_telemetry = importlib.reload(session_telemetry)
            _SESS_MOD_MTIME = mt
        except Exception:
            pass
    return session_telemetry


def _parse_optional_int(val):
    if val is None or val == "":
        return None
    return int(val)


def perform_action(action, params=None):
    """Execute safe maintenance and read-only session telemetry actions triggered from the sidebar UI."""
    params = params or {}
    if action == "sessions_overview":
        st_mod = _get_session_telemetry_module()
        return st_mod.build_sessions_overview(
            window=str(params.get("window") or "week"),
            project=str(params.get("project") or ""),
            query=str(params.get("query") or ""),
            sort_by=str(params.get("sortBy") or "tree_quota"),
            limit=int(params.get("limit") or 50),
            group_orphans=bool(params.get("groupOrphans", True)),
            days=_parse_optional_int(params.get("days")),
        )
    if action == "session_detail":
        st_mod = _get_session_telemetry_module()
        return st_mod.build_session_detail(
            conv_id=str(params.get("id") or params.get("convId") or ""),
            window=str(params.get("window") or "all"),
            top_steps=int(params.get("topSteps") or 8),
            top_tools=int(params.get("topTools") or 12),
            days=_parse_optional_int(params.get("days")),
            group_orphans=bool(params.get("groupOrphans", True)),
        )
    if action == "export_summary":
        lang = str(params.get("lang") or "zh-CN")
        today_str = datetime.now().strftime("%Y-%m-%d")
        return {
            "ok": True,
            "action": action,
            "filename": f"agy-usage-summary-{today_str}.txt",
            "content": _render_in_memory_summary(lang=lang),
        }
    if action == "backfill":
        is_en = str(params.get("lang") or "").lower().startswith("en")
        buf = io.StringIO()
        with redirect_stdout(buf):
            agy_usage.run_backfill()
        raw_msg = buf.getvalue().strip()
        msg = ("Token backfill check finished" if is_en else (raw_msg or "回填检查完成"))
        return {"ok": True, "action": action, "message": msg, "detail": raw_msg}
    if action == "toggle_hook":
        is_en = str(params.get("lang") or "").lower().startswith("en")
        cur = agy_usage.get_hook_enabled(HOOKS_JSON_PATH)
        target = params.get("enabled")
        new_val = (not cur) if target is None else bool(target)
        buf = io.StringIO()
        with redirect_stdout(buf):
            agy_usage.set_hook_enabled(new_val, HOOKS_JSON_PATH)
        enabled_now = agy_usage.get_hook_enabled(HOOKS_JSON_PATH)
        if is_en:
            msg = "Hook tracking enabled (ON)" if enabled_now else "Hook tracking paused (OFF)"
        else:
            msg = buf.getvalue().strip() or ("自动记账已启用 (ON)" if enabled_now else "自动记账已暂停 (OFF)")
        return {
            "ok": True,
            "action": action,
            "hookEnabled": enabled_now,
            "message": msg,
        }
    if action == "set_preset":
        is_en = str(params.get("lang") or "").lower().startswith("en")
        preset = str(params.get("preset") or "none").strip()
        if preset not in agy_usage.VALID_RATE_PRESETS:
            return {"ok": False, "error": f"invalid_preset:{preset}"}
        chosen = agy_usage.set_rate_preset(preset)
        return {
            "ok": True,
            "action": action,
            "ratePreset": chosen,
            "message": (f"Rate preset updated: {chosen}" if is_en else f"已切换单价预设: {chosen}"),
        }
    return {"ok": False, "error": f"unknown_action:{action}"}

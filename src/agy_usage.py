#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CLI Viewer, Backfiller & Model Calibrator for Antigravity Local Quota + Token Tracker.
- Default mode (`agy-usage`) is 100% offline (reads local ledger.jsonl & monitor.jsonl only).
- Dynamically estimates the account's 5h:Weekly pool ratio (e.g. 4:1 on Ultra) instead of
  hardcoding a single tier, and supports weekly-only buckets (e.g. Argon).
- Compatible with Python 3.9+ across macOS, Linux, and Windows (stdlib only).
"""

import argparse
import bisect
import heapq
import json
import os
import shutil
import statistics
import sys
import threading
import time
from datetime import datetime, timedelta

SRC_DIR = os.path.dirname(os.path.realpath(__file__))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from common import (
    atomic_write_text,
    detect_antigravity_app_version,
    disp_width,
    ensure_utf8_stdio,
    fetch_quota_best,
    file_lock,
    is_current_app_version_row,
    pad_l,
    pad_r,
    parse_iso_epoch,
    parse_local_naive,
    repair_mojibake_text,
    safe_print,
)
from paths import (
    ACTIVE_DIR,
    BRAIN_DIR,
    CONFIG_PATH,
    HOOKS_JSON_PATH,
    HOOK_KEY,
    LEDGER_PATH,
    MONITOR_LOG,
)

POOL_KEYS = ("gemini_5h", "gemini_weekly", "claude_gpt_5h", "claude_gpt_weekly")

# Empirical Gemini relative token weights:
# uncached input = 1.0, cache_read = 0.05 (95% discount), output (incl. thinking) = 5.0
W_INPUT = 1.0
W_CACHE = 0.05
W_OUTPUT = 5.0
# Empirical 3P (Claude/GPT) relative token weights (normalized to uncached/cache-write input = 1.0):
# uncached input = 1.0, cache_read = 0.04, output (incl. thinking) = 4.0
W_3P_INPUT = 1.0
W_3P_CACHE = 0.04
W_3P_OUTPUT = 4.0
CEILING_CLAMP_PCT = 99.999
DEFAULT_FIVE_H_RATIO = 4.0
FIVE_H_TO_WEEKLY = 1.0 / DEFAULT_FIVE_H_RATIO

VALID_RATE_PRESETS = ("none", "ultra_5x", "ultra_20x")
# Empirical cold-start Weekly % per 1M Equivalent Input rates for Google AI Ultra 5x.
# NOTE: Ultra presets do NOT apply to Google AI Pro or Free tiers (different pool capacities
# and separate Argon buckets). `gemini-4-argon-*` is intentionally omitted here because no
# verified Ultra empirical samples exist yet; it auto-calibrates on the first clean turn.
ULTRA_5X_FAMILY_PRIORS = (
    (("gemini-4-carbon",), 2.0),
    (("gemini-pro-orchestrator",), 1.0),
    (("gemini-4-neon",), 0.5),
    (("gemini-4-hydrogen", "gemini-flash-worker-agy"), 0.25),
)
# Ultra 20x pool capacity is 4x Ultra 5x -> Weekly % per 1M Equivalent Input is divided by 4.
PRESET_SCALE = {"ultra_5x": 1.0, "ultra_20x": 0.25}


def fmt_tok(n):
    n = int(n or 0)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def short_model(model_name):
    m = str(model_name or "-").strip()
    for prefix in ("gemini-4-", "gemini-"):
        if m.startswith(prefix):
            m = m[len(prefix) :]
            break
    m = (
        m.replace("pro-orchestrator", "pro-orchestr")
        .replace("flash-worker-agy", "flash-worker")
        .replace("-medium", "-med")
        .replace("-high", "-hi")
        .replace("-low", "-lo")
        .replace("-tiered", "-tier")
    )
    return m[:16]


def is_third_party_model(model_name):
    ml = str(model_name or "").lower()
    return any(tok in ml for tok in ("claude", "gpt", "o1", "o3", "o4"))


def split_orchestrator_hybrid_steps(r):
    """
    Detect legacy Orchestrator handoffs (`gemini-pro-orchestrator` -> `gemini-flash-worker-agy`)
    via the >15k non-compaction prompt drop when per-step `model` metadata is absent.
    """
    if str(r.get("model") or "") != "gemini-flash-worker-agy":
        return None, None
    tsteps = r.get("tokenSteps") or []
    if len(tsteps) < 2:
        return None, None
    for k in range(1, len(tsteps)):
        prev_s = tsteps[k - 1]
        cur_s = tsteps[k]
        if prev_s.get("type") == "CHECKPOINT" or cur_s.get("type") == "CHECKPOINT":
            continue
        prev_prompt = int(prev_s.get("in") or 0) + int(prev_s.get("cache") or 0)
        cur_prompt = int(cur_s.get("in") or 0) + int(cur_s.get("cache") or 0)
        if (prev_prompt - cur_prompt) > 15000:
            return tsteps[:k], tsteps[k:]
    return None, None


def sum_step_list_tokens(step_list):
    in_t = sum(int(s.get("in") or 0) for s in step_list)
    cr_t = sum(int(s.get("cache") or 0) for s in step_list)
    out_t = sum(int(s.get("out") or 0) for s in step_list)
    comp = sum(1 for s in step_list if s.get("type") == "CHECKPOINT")
    return {"input": in_t, "cacheRead": cr_t, "output": out_t, "compactions": comp, "count": len(step_list)}


def _resolve_checkpoint_model_in_sequence(explicit_models, idx, fallback_model=""):
    """
    Resolve an unlabeled CHECKPOINT step's billing model.
    Compaction checkpoints run on Gemini rather than 3P (Claude/GPT) models:
    prefer nearest following non-3P model, then nearest preceding non-3P model,
    then non-3P fallback; never attribute an unlabeled CHECKPOINT to Claude/GPT.
    """
    n = len(explicit_models)
    for j in range(idx + 1, n):
        m_j = explicit_models[j]
        if m_j and not is_third_party_model(m_j):
            return m_j
    for j in range(idx - 1, -1, -1):
        m_j = explicit_models[j]
        if m_j and not is_third_party_model(m_j):
            return m_j
    fb = str(fallback_model or "").strip()
    if fb and not is_third_party_model(fb):
        return fb
    return "auto"


def split_turn_steps_by_model(r):
    """
    Split a ledger turn's `tokenSteps` by per-step model when a turn spans multiple models
    (or when step models differ from the Stop hook's `r["model"]`).
    Unlabeled CHECKPOINT steps never inherit a 3P (Claude/GPT) model.
    """
    tsteps = r.get("tokenSteps") or []
    hook_m = str(r.get("model") or "auto").strip()
    dict_steps = [s for s in tsteps if isinstance(s, dict)]
    explicit_models = [str(s.get("model") or "").strip() for s in dict_steps]
    has_any_step_model = any(explicit_models)
    has_unmodeled_ckpt_in_3p = (
        is_third_party_model(hook_m)
        and any(s.get("type") == "CHECKPOINT" and not explicit_models[i] for i, s in enumerate(dict_steps))
    )
    if has_any_step_model or has_unmodeled_ckpt_in_3p:
        groups = {}
        first_m = next((m for m in explicit_models if m), "")
        last_m = ""
        for idx, s in enumerate(dict_steps):
            sm = explicit_models[idx]
            if sm:
                last_m = sm
            elif s.get("type") == "CHECKPOINT":
                sm = _resolve_checkpoint_model_in_sequence(explicit_models, idx, fallback_model=hook_m)
            else:
                sm = last_m or first_m or hook_m or "auto"
            groups.setdefault(sm, []).append(s)
        if len(groups) >= 2 or (len(groups) == 1 and next(iter(groups.keys())) != hook_m):
            return {m_k: sum_step_list_tokens(s_list) for m_k, s_list in groups.items()}
        return None

    p_steps, w_steps = split_orchestrator_hybrid_steps(r)
    if p_steps is not None and w_steps is not None:
        return {
            "gemini-pro-orchestrator": sum_step_list_tokens(p_steps),
            "gemini-flash-worker-agy": sum_step_list_tokens(w_steps),
        }
    return None


def model_token_weights(model_name=None):
    """Return `(w_input, w_cache, w_output)` relative weights for `model_name`."""
    if model_name and is_third_party_model(model_name):
        return W_3P_INPUT, W_3P_CACHE, W_3P_OUTPUT
    return W_INPUT, W_CACHE, W_OUTPUT


def eq_input_1m(tokens_dict, model_name=None):
    if not tokens_dict:
        return 0.0
    w_in, w_cr, w_out = model_token_weights(model_name)
    in_t = float(tokens_dict.get("input") or 0)
    cr_t = float(tokens_dict.get("cacheRead") or 0)
    out_t = float(tokens_dict.get("output") or 0)
    return (w_in * in_t + w_cr * cr_t + w_out * out_t) / 1_000_000.0


def load_user_config(config_path=None):
    """Read-only JSON loader for user preferences (`config.json`); fail-open with defaults."""
    path = config_path or CONFIG_PATH
    cfg = {"ratePreset": "none"}
    if not path or not os.path.isfile(path):
        return cfg
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            cfg.update(raw)
    except Exception:
        return {"ratePreset": "none"}
    if cfg.get("ratePreset") not in VALID_RATE_PRESETS:
        cfg["ratePreset"] = "none"
    return cfg


def get_rate_preset(config_path=None):
    """Return active cold-start rate preset (`none`, `ultra_5x`, or `ultra_20x`)."""
    return load_user_config(config_path=config_path).get("ratePreset", "none")


def set_rate_preset(preset, config_path=None):
    """Persist validated cold-start rate preset atomically to `config.json`."""
    p = str(preset or "none").strip()
    if p not in VALID_RATE_PRESETS:
        raise ValueError(f"Invalid rate preset: {preset!r} (expected one of {VALID_RATE_PRESETS})")
    path = config_path or CONFIG_PATH
    cfg = load_user_config(config_path=path)
    cfg["ratePreset"] = p
    atomic_write_text(path, json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    return p


def lookup_preset_model_rate(model_name, rate_preset="none"):
    """Return cold-start Weekly % per 1M Equivalent Input for `model_name` under `rate_preset`, or None."""
    scale = PRESET_SCALE.get(str(rate_preset or "none"))
    if scale is None:
        return None
    ml = str(model_name or "").strip().lower()
    if not ml:
        return None
    for prefixes, base_rate in ULTRA_5X_FAMILY_PRIORS:
        for pref in prefixes:
            if ml == pref or ml.startswith(pref + "-"):
                return round(base_rate * scale, 6)
    return None


def _turn_epoch(r):
    ep = r.get("startTs") or parse_iso_epoch(r.get("startIso"))
    if ep is None:
        ep = r.get("ts") or parse_iso_epoch(r.get("endIso"))
    return float(ep) if ep is not None else None


def resolve_model_rate(model_name, weekly_rates, rate_preset="none", at_ts=None, rate_schedules=None):
    """
    Resolve Weekly % per 1M Equivalent Input rate for `model_name`:
      1. Exact locally calibrated model rate
      2. Same-family locally calibrated sibling fallback
      3. Optional cold-start preset (Ultra 5x / Ultra 20x only)
    When `at_ts` and `rate_schedules` are supplied and `src_m` has a detected
    regime shift, returns the rate active at `at_ts` instead of only the latest rate.
    """
    m = str(model_name or "auto").strip()
    rate_val = None
    is_est = False
    src_m = ""
    if m in weekly_rates:
        rate_val, is_est, src_m = weekly_rates[m], False, m
    else:
        parts = m.split("-")
        if len(parts) >= 3:
            fam_prefix = "-".join(parts[:3]) + "-"
            for tier in ("high", "medium", "xhigh", "low", "lite"):
                cand = fam_prefix + tier
                if cand in weekly_rates:
                    rate_val, is_est, src_m = weekly_rates[cand], True, cand
                    break
            if rate_val is None:
                for k in sorted(weekly_rates.keys()):
                    if k.startswith(fam_prefix):
                        rate_val, is_est, src_m = weekly_rates[k], True, k
                        break

    if rate_val is None:
        prior = lookup_preset_model_rate(m, rate_preset=rate_preset)
        if prior is not None:
            return prior, True, f"preset:{rate_preset}"
        return None, False, ""

    if at_ts is not None and rate_schedules and src_m in rate_schedules:
        segs = (rate_schedules[src_m] or {}).get("segments") or ()
        if segs:
            t_val = float(at_ts)
            chosen = segs[0][1]
            for seg_ts, seg_rate in segs:
                if t_val >= float(seg_ts) - 1e-6:
                    chosen = seg_rate
                else:
                    break
            return chosen, is_est, src_m

    return rate_val, is_est, src_m


def _effective_step_models(by_m):
    """Strip placeholder `auto` entries (e.g. unlabeled CHECKPOINT) when real models coexist."""
    if not by_m:
        return by_m
    real = {k: v for k, v in by_m.items() if k and k != "auto"}
    return real if real else by_m


def row_theoretical_weekly_info(r, weekly_rates, rate_preset="none", rate_schedules=None):
    """Return `(theoretical_weekly_pct, is_estimated, source_model)` for a ledger turn."""
    at_ts = _turn_epoch(r) if rate_schedules else None
    by_m = split_turn_steps_by_model(r)
    if by_m:
        eff_by_m = _effective_step_models(by_m)
        total_val = 0.0
        any_est = False
        for m_i, tok_m in eff_by_m.items():
            w_rate, is_est, _ = resolve_model_rate(
                m_i, weekly_rates, rate_preset=rate_preset, at_ts=at_ts, rate_schedules=rate_schedules
            )
            if w_rate is None:
                return None, False, ""
            total_val += eq_input_1m(tok_m, m_i) * w_rate
            any_est = any_est or is_est
        keys_set = set(eff_by_m.keys())
        src = (
            "pro+flash"
            if keys_set == {"gemini-pro-orchestrator", "gemini-flash-worker-agy"}
            else "+".join(short_model(k) for k in sorted(keys_set))
        )
        return total_val, any_est, src

    m = str(r.get("model") or "auto")
    w_rate, is_est, src_m = resolve_model_rate(
        m, weekly_rates, rate_preset=rate_preset, at_ts=at_ts, rate_schedules=rate_schedules
    )
    if w_rate is None:
        return None, False, ""
    return eq_input_1m(r.get("tokens") or {}, m) * w_rate, is_est, src_m


def row_theoretical_weekly(r, weekly_rates, rate_preset="none", rate_schedules=None):
    val, _, _ = row_theoretical_weekly_info(
        r, weekly_rates, rate_preset=rate_preset, rate_schedules=rate_schedules
    )
    return val


def _row_pool_model_tokens(r):
    """Return `{model: tokens_dict}` for a ledger row, split per step when step models are known."""
    by_m = split_turn_steps_by_model(r)
    if by_m:
        return by_m
    return {str(r.get("model") or "auto"): (r.get("tokens") or {})}


def row_touches_pool(r, pool):
    """True if any (per-step) model in row `r` bills the given pool (`gemini` or `claude_gpt`)."""
    want_3p = pool == "claude_gpt"
    parts = _effective_step_models(_row_pool_model_tokens(r))
    return any(is_third_party_model(m) == want_3p for m in parts)


def row_pool_theoretical_weekly_info(r, weekly_rates, pool, rate_preset="none", rate_schedules=None):
    """Return `(theoretical_weekly_pct_or_None, is_estimated)` of row `r` billed strictly to `pool`."""
    want_3p = pool == "claude_gpt"
    parts = _effective_step_models(_row_pool_model_tokens(r))
    at_ts = _turn_epoch(r) if rate_schedules else None
    total = 0.0
    matched = 0
    known = 0
    any_est = False
    for m_i, tok_m in parts.items():
        if is_third_party_model(m_i) != want_3p:
            continue
        matched += 1
        w_rate, is_est, _ = resolve_model_rate(
            m_i, weekly_rates, rate_preset=rate_preset, at_ts=at_ts, rate_schedules=rate_schedules
        )
        if w_rate is None:
            continue
        known += 1
        any_est = any_est or is_est
        total += eq_input_1m(tok_m, m_i) * w_rate
    if matched > 0 and known == 0:
        return None, False
    return total, any_est


def row_pool_theoretical_weekly(r, weekly_rates, pool, rate_preset="none", rate_schedules=None):
    """Theoretical weekly % of row `r` billed to `pool`, splitting plan/execute mixed turns by step model.

    Returns 0.0 if the row has no steps in this pool, None if no same-pool model has a rate.
    When a mixed turn has both calibrated and uncalibrated models in the same pool, returns the
    calibrated portion instead of discarding the whole turn.
    """
    val, _ = row_pool_theoretical_weekly_info(
        r, weekly_rates, pool, rate_preset=rate_preset, rate_schedules=rate_schedules
    )
    return val


def is_missing_tokens_row(r):
    """Return True when a ledger row genuinely lacks bound token details and is eligible for backfill."""
    if not isinstance(r, dict):
        return False
    tok = r.get("tokens")
    if isinstance(tok, dict) and int(tok.get("billedSteps") or 0) > 0:
        return False
    if isinstance(tok, dict) and str(r.get("terminationReason") or "").upper() == "ERROR":
        return False
    return True


def get_hook_enabled(hooks_json_path=HOOKS_JSON_PATH):
    if not os.path.exists(hooks_json_path):
        return False
    try:
        with open(hooks_json_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        hk = cfg.get(HOOK_KEY)
        if not isinstance(hk, dict):
            return False
        return hk.get("enabled", True) is not False
    except Exception:
        return False


def set_hook_enabled(enable, hooks_json_path=HOOKS_JSON_PATH):
    if not os.path.exists(hooks_json_path):
        safe_print(f"配置文件不存在: {hooks_json_path}")
        return
    with open(hooks_json_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    if HOOK_KEY not in cfg:
        safe_print(f"未在 {hooks_json_path} 中找到 {HOOK_KEY}")
        return
    cfg[HOOK_KEY]["enabled"] = bool(enable)
    atomic_write_text(hooks_json_path, json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    state_str = "已启用 (ON)" if enable else "已暂停 (OFF)"
    safe_print(f"全局额度追踪 Hook 状态: {state_str}")


def print_live_quota():
    try:
        snap, ms = fetch_quota_best(timeout_sec=5.0)
        if not snap:
            print("未能读取到 Antigravity 实时状态（请确认桌面端与 usage-monitor Sidecar 已打开）。\n")
            return
        print(f"=== 当前共享池实时水位 (--live, {ms}ms) ===")
        plan = snap.get("plan") or "-"
        mode = snap.get("billingMode") or "-"
        print(f"来源: {snap.get('source', '-')} | 模式: {mode} | 档位: {plan}")
        if mode == "paygo":
            print("  - 按量付费账号 (Pay-As-You-Go)：无周期性共享额度池，仅记录本地 Token。\n")
            return
        pools = snap.get("pools") or {}
        if not pools:
            print("  - 暂无额度池数据。\n")
            return
        order = snap.get("poolOrder") or list(pools.keys())
        for key in order:
            win = pools.get(key)
            if not isinstance(win, dict):
                continue
            used = float(win.get("usedPercent", 0.0))
            rem = max(0.0, 100.0 - used)
            desc = win.get("description") or f"Resets at {win.get('resetsAt', '-')}"
            print(f"  - {key:<20}: 剩余 {rem:7.3f}% | 已用 {used:7.3f}%  ({desc})")
        print()
    except Exception as e:
        print(f"实时读取失败: {e}\n")


def print_last_snapshot_banner(rows):
    if not rows:
        return
    last = None
    for r in reversed(rows):
        pools = r.get("pools") or {}
        if any(isinstance(pools.get(k), dict) and pools[k].get("end") is not None for k in POOL_KEYS):
            last = r
            break
    if last is None:
        return
    end_str = (last.get("endIso") or "")[:19].replace("T", " ")
    pools = last.get("pools") or {}
    g5 = pools.get("gemini_5h") or {}
    gw = pools.get("gemini_weekly") or {}
    c5 = pools.get("claude_gpt_5h") or {}
    cw = pools.get("claude_gpt_weekly") or {}

    def fmt_reset(p_obj):
        dt = parse_local_naive(p_obj.get("resetsAt"))
        return dt.strftime("%m-%d %H:%M") if dt else "-"

    g5_end = float(g5.get("end") or 0.0)
    gw_end = float(gw.get("end") or 0.0)
    c5_end = float(c5.get("end") or 0.0)
    cw_end = float(cw.get("end") or 0.0)
    print(
        f"最新账本共享池水位 (截至 {end_str}):\n"
        f"  • Gemini 池    : 周已用 {gw_end:7.4f}% (重置 {fmt_reset(gw)}) | "
        f"5h 已用 {g5_end:7.4f}% (重置 {fmt_reset(g5)})\n"
        f"  • Claude/GPT 池: 周已用 {cw_end:7.4f}% (重置 {fmt_reset(cw)}) | "
        f"5h 已用 {c5_end:7.4f}% (重置 {fmt_reset(c5)})"
    )


def load_entries(ledger_path=LEDGER_PATH):
    if not os.path.exists(ledger_path):
        return []
    rows = []
    with open(ledger_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    rows.append(obj)
            except Exception:
                continue
    return rows


def _step_identity_key(step_idx, at_str=""):
    s_num = int(step_idx)
    at_s = str(at_str or "").strip()
    return (s_num, at_s) if at_s else s_num


def _is_step_excluded(step_idx, at_str, exclude_steps):
    if not exclude_steps:
        return False
    s_num = int(step_idx)
    if s_num in exclude_steps:
        return True
    at_s = str(at_str or "").strip()
    return bool(at_s and (s_num, at_s) in exclude_steps)


def extract_tokens_by_window(transcript_path, start_epoch, end_epoch, exclude_steps=None):
    if not transcript_path or not os.path.isfile(transcript_path):
        return None, []
    min_ep = float(start_epoch) - 2.5
    max_ep = float(end_epoch) + 1.5
    token_steps = []
    seen = set()
    search_web_calls = 0
    error_steps = 0
    subagent_calls = 0
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                step_idx = obj.get("step_index")
                if step_idx is None:
                    continue
                step_idx = int(step_idx)
                at_str = str(obj.get("created_at") or "").strip()
                s_key = _step_identity_key(step_idx, at_str)
                if s_key in seen or _is_step_excluded(step_idx, at_str, exclude_steps):
                    continue
                c_ep = parse_iso_epoch(at_str)
                if c_ep is None or c_ep < min_ep or c_ep > max_ep:
                    continue

                if str(obj.get("status") or "").upper() == "ERROR" or bool(obj.get("error")):
                    error_steps += 1
                for tc in obj.get("tool_calls") or []:
                    if not isinstance(tc, dict):
                        continue
                    tname = str(tc.get("name") or tc.get("tool") or "").strip().lower()
                    if tname == "search_web":
                        search_web_calls += 1
                    elif tname == "invoke_subagent":
                        subagent_calls += 1

                in_t = int(obj.get("input_tokens") or 0)
                cr_t = int(obj.get("cache_read_tokens") or 0)
                out_t = int(obj.get("output_tokens") or 0)
                if in_t <= 0 and cr_t <= 0 and out_t <= 0:
                    continue
                seen.add(s_key)
                step_rec = {
                    "step": step_idx,
                    "at": at_str,
                    "type": str(obj.get("type") or ""),
                    "in": in_t,
                    "cache": cr_t,
                    "out": out_t,
                }
                step_model = str(obj.get("model") or "").strip()
                if step_model:
                    step_rec["model"] = step_model
                token_steps.append(step_rec)
    except Exception:
        return None, []

    if not token_steps:
        return None, []

    total_in = sum(s["in"] for s in token_steps)
    total_cr = sum(s["cache"] for s in token_steps)
    total_out = sum(s["out"] for s in token_steps)
    summary = {
        "input": total_in,
        "cacheRead": total_cr,
        "output": total_out,
        "total": total_in + total_cr + total_out,
        "billedSteps": len(token_steps),
        "compactions": sum(1 for s in token_steps if s["type"] == "CHECKPOINT"),
        "stepStart": token_steps[0]["step"],
        "stepEnd": token_steps[-1]["step"],
        "models": sorted({s["model"] for s in token_steps if s.get("model")}),
        "searchWebCalls": search_web_calls,
        "errorSteps": error_steps,
        "subagentCalls": subagent_calls,
    }
    return summary, token_steps


def enrich_turn_steps_from_transcript(transcript_path, existing_steps, step_start, step_end):
    """Backfill per-step `model` onto `tokenSteps` and collect tool/error markers losslessly."""
    if not transcript_path or not os.path.isfile(transcript_path):
        models_list = sorted({s["model"] for s in (existing_steps or []) if isinstance(s, dict) and s.get("model")})
        return False, models_list, 0, 0, 0

    s_min = int(step_start) if step_start is not None else None
    s_max = int(step_end) if step_end is not None else None
    if (s_min is None or s_max is None) and existing_steps:
        step_nums = [int(s["step"]) for s in existing_steps if isinstance(s, dict) and s.get("step") is not None]
        if step_nums:
            if s_min is None:
                s_min = min(step_nums)
            if s_max is None:
                s_max = max(step_nums)
    if s_min is None or s_max is None:
        models_list = sorted({s["model"] for s in (existing_steps or []) if isinstance(s, dict) and s.get("model")})
        return False, models_list, 0, 0, 0

    model_by_step = {}
    seen = set()
    search_web_calls = 0
    error_steps = 0
    subagent_calls = 0
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                step_idx = obj.get("step_index")
                if step_idx is None:
                    continue
                step_idx = int(step_idx)
                if step_idx < s_min or step_idx > s_max or step_idx in seen:
                    continue
                seen.add(step_idx)

                if str(obj.get("status") or "").upper() == "ERROR" or bool(obj.get("error")):
                    error_steps += 1
                for tc in obj.get("tool_calls") or []:
                    if not isinstance(tc, dict):
                        continue
                    tname = str(tc.get("name") or tc.get("tool") or "").strip().lower()
                    if tname == "search_web":
                        search_web_calls += 1
                    elif tname == "invoke_subagent":
                        subagent_calls += 1

                sm = str(obj.get("model") or "").strip()
                if sm:
                    model_by_step[step_idx] = sm
    except Exception:
        models_list = sorted({s["model"] for s in (existing_steps or []) if isinstance(s, dict) and s.get("model")})
        return False, models_list, 0, 0, 0

    changed = False
    for s in existing_steps or []:
        if not isinstance(s, dict):
            continue
        si = s.get("step")
        if si is not None and int(si) in model_by_step and not s.get("model"):
            s["model"] = model_by_step[int(si)]
            changed = True

    models_list = sorted({s["model"] for s in (existing_steps or []) if isinstance(s, dict) and s.get("model")})
    return changed, models_list, search_web_calls, error_steps, subagent_calls


def _collect_recorded_index(rows):
    recorded_steps = {}
    recorded_windows = {}
    conv_workspaces = {}
    for r in rows or []:
        cid = str(r.get("conversationId") or "").strip()
        cuuid = str(r.get("conversationUuid") or "").strip()
        keys = [k for k in (cuuid, cid, cid[:8] if cid else "", cuuid[:8] if cuuid else "") if k]
        ws = str(r.get("workspace") or "").strip()
        if ws and ws != "-":
            for k in keys:
                conv_workspaces.setdefault(k, ws)

        tsteps = r.get("tokenSteps") or []
        if tsteps:
            for k in keys:
                s_set = recorded_steps.setdefault(k, set())
                for s in tsteps:
                    if isinstance(s, dict) and s.get("step") is not None:
                        try:
                            s_set.add(_step_identity_key(s["step"], s.get("at") or ""))
                        except (TypeError, ValueError):
                            pass
        else:
            s_ep = r.get("startTs") or parse_iso_epoch(r.get("startIso"))
            e_ep = r.get("ts") or parse_iso_epoch(r.get("endIso"))
            if s_ep is not None and e_ep is not None:
                win = (float(s_ep) - 3.0, float(e_ep) + 3.0)
                for k in keys:
                    recorded_windows.setdefault(k, []).append(win)
    return recorded_steps, recorded_windows, conv_workspaces


_LIVE_TR_CACHE_LOCK = threading.Lock()
_LIVE_TR_CACHE = {}


def clear_live_transcript_cache():
    """Clear cached per-transcript parsed step list."""
    with _LIVE_TR_CACHE_LOCK:
        _LIVE_TR_CACHE.clear()


_RUNTIME_CACHE_LOCK = threading.Lock()
_MON_ROWS_CACHE = {"key": None, "rows": None}
_CLEAN_TL_CACHE = {"key": None, "rows": None}
_LEDGER_ANN_CACHE = {"key": None, "rows": None}
_CAL_SNAP_CACHE = {"key": None, "snap": None}


def _file_stat_key(path):
    """Return `(realpath, mtime_ns, size, ino)` for cache invalidation, or `None`."""
    if not path:
        return None
    try:
        real = os.path.realpath(path)
        st = os.stat(real)
        return (real, st.st_mtime_ns, st.st_size, getattr(st, "st_ino", 0))
    except OSError:
        return None


def clear_shared_runtime_caches():
    """Clear shared L1 monitor, ledger, calibration, and live-transcript caches."""
    clear_live_transcript_cache()
    with _RUNTIME_CACHE_LOCK:
        _MON_ROWS_CACHE["key"] = None
        _MON_ROWS_CACHE["rows"] = None
        _CLEAN_TL_CACHE["key"] = None
        _CLEAN_TL_CACHE["rows"] = None
        _LEDGER_ANN_CACHE["key"] = None
        _LEDGER_ANN_CACHE["rows"] = None
        _CAL_SNAP_CACHE["key"] = None
        _CAL_SNAP_CACHE["snap"] = None


def load_monitor_rows_cached(monitor_log=None):
    """Load `monitor.jsonl` using the shared L1 stat-keyed cache."""
    import agy_monitor

    target = monitor_log or MONITOR_LOG
    key = _file_stat_key(target)
    if key is not None:
        with _RUNTIME_CACHE_LOCK:
            if _MON_ROWS_CACHE["key"] == key and _MON_ROWS_CACHE["rows"] is not None:
                return _MON_ROWS_CACHE["rows"]
    rows = agy_monitor.load_monitor_rows(target)
    if key is not None:
        with _RUNTIME_CACHE_LOCK:
            _MON_ROWS_CACHE["key"] = key
            _MON_ROWS_CACHE["rows"] = rows
    return rows


def clean_monitor_timeline_cached(monitor_log=None, mon_all=None, five_h_to_weekly=0.25):
    """Denoise `monitor.jsonl` using the shared L1 stat-keyed cache."""
    import agy_monitor

    target = monitor_log or MONITOR_LOG
    if mon_all is None:
        mon_all = load_monitor_rows_cached(target)
    if not mon_all:
        return []
    stat_key = _file_stat_key(target)
    cache_key = (stat_key, round(float(five_h_to_weekly), 6)) if stat_key is not None else None
    if cache_key is not None:
        with _RUNTIME_CACHE_LOCK:
            if _CLEAN_TL_CACHE["key"] == cache_key and _CLEAN_TL_CACHE["rows"] is not None:
                return _CLEAN_TL_CACHE["rows"]
    cleaned = agy_monitor.clean_monitor_timeline(mon_all, five_h_to_weekly=five_h_to_weekly)
    if cache_key is not None:
        with _RUNTIME_CACHE_LOCK:
            _CLEAN_TL_CACHE["key"] = cache_key
            _CLEAN_TL_CACHE["rows"] = cleaned
    return cleaned


def load_annotated_ledger_cached(ledger_path=None):
    """Load `ledger.jsonl` and annotate pool anomalies once per file version."""
    target = ledger_path or LEDGER_PATH
    key = _file_stat_key(target)
    if key is not None:
        with _RUNTIME_CACHE_LOCK:
            if _LEDGER_ANN_CACHE["key"] == key and _LEDGER_ANN_CACHE["rows"] is not None:
                return _LEDGER_ANN_CACHE["rows"]
    rows = load_entries(target)
    if rows:
        annotate_pool_anomalies(rows)
    if key is not None:
        with _RUNTIME_CACHE_LOCK:
            _LEDGER_ANN_CACHE["key"] = key
            _LEDGER_ANN_CACHE["rows"] = rows
    return rows


def get_calibration_snapshot_cached(monitor_log=None, ledger_path=None):
    """
    Return read-only shared L1 snapshot of monitor rows, cleaned timeline,
    annotated ledger rows, 5h:weekly ratios, and calibrated model rates/schedules
    keyed by `(mon_stat_key, ledger_stat_key)`.
    """
    mon_path = monitor_log or MONITOR_LOG
    led_path = ledger_path or LEDGER_PATH
    mon_key = _file_stat_key(mon_path)
    led_key = _file_stat_key(led_path)
    snap_key = (mon_key, led_key) if (mon_key is not None or led_key is not None) else None
    if snap_key is not None:
        with _RUNTIME_CACHE_LOCK:
            if _CAL_SNAP_CACHE["key"] == snap_key and _CAL_SNAP_CACHE["snap"] is not None:
                return _CAL_SNAP_CACHE["snap"]

    mon_all = load_monitor_rows_cached(mon_path)
    base_clean = clean_monitor_timeline_cached(mon_path, mon_all=mon_all, five_h_to_weekly=0.25)
    ledger_rows = load_annotated_ledger_cached(led_path)

    if ledger_rows:
        overlapping, all_clusters = build_overlap_clusters(ledger_rows)
        live_rows = collect_live_unrecorded_turns(ledger_rows, time.time() - 8.0 * 86400.0)
        gem_ratio, gem_n, gem_cal = estimate_five_h_ratio(
            ledger_rows, monitor_rows=mon_all, pool="gemini", clean_rows=base_clean
        )
        cg_ratio, cg_n, cg_cal = estimate_five_h_ratio(
            ledger_rows, monitor_rows=mon_all, pool="claude_gpt", clean_rows=base_clean
        )
        weekly_rates, model_samples, rate_schedules = calibrate_weekly_model_rates(
            ledger_rows,
            overlapping,
            all_clusters,
            monitor_rows=mon_all,
            clean_rows=base_clean,
            gem_ratio=gem_ratio,
            return_schedules=True,
            extra_overlap_rows=live_rows,
        )
    else:
        overlapping, all_clusters = set(), []
        gem_ratio, gem_n, gem_cal = estimate_five_h_ratio(
            [], monitor_rows=mon_all, pool="gemini", clean_rows=base_clean
        )
        cg_ratio, cg_n, cg_cal = estimate_five_h_ratio(
            [], monitor_rows=mon_all, pool="claude_gpt", clean_rows=base_clean
        )
        weekly_rates, model_samples, rate_schedules = {}, {}, {}

    snap = {
        "monStatKey": mon_key,
        "ledgerStatKey": led_key,
        "monAll": mon_all,
        "baseClean": base_clean,
        "ledgerRows": ledger_rows,
        "overlapping": overlapping,
        "allClusters": all_clusters,
        "gemRatio": float(gem_ratio or DEFAULT_FIVE_H_RATIO),
        "gemN": int(gem_n or 0),
        "gemCal": bool(gem_cal),
        "cgRatio": float(cg_ratio or DEFAULT_FIVE_H_RATIO),
        "cgN": int(cg_n or 0),
        "cgCal": bool(cg_cal),
        "weeklyRates": weekly_rates,
        "modelSamples": model_samples,
        "rateSchedules": rate_schedules,
    }
    if snap_key is not None:
        with _RUNTIME_CACHE_LOCK:
            _CAL_SNAP_CACHE["key"] = snap_key
            _CAL_SNAP_CACHE["snap"] = snap
    return snap


def _read_transcript_billed_steps_cached(tp, mtime_ns, size):
    """Parse and cache billed steps from a compact transcript.jsonl keyed by `(mtime_ns, size)`."""
    cache_tp = os.path.normcase(os.path.abspath(tp))
    with _LIVE_TR_CACHE_LOCK:
        cached = _LIVE_TR_CACHE.get(cache_tp)
        if cached is not None and cached[0] == mtime_ns and cached[1] == size:
            return cached[2]

    parsed = []
    seen_keys = set()
    try:
        with open(tp, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if (
                    '"input_tokens"' not in line
                    and '"cache_read_tokens"' not in line
                    and '"output_tokens"' not in line
                    and '"CHECKPOINT"' not in line
                ):
                    continue
                s_ln = line.strip()
                if not s_ln:
                    continue
                try:
                    obj = json.loads(s_ln)
                except Exception:
                    continue
                if not isinstance(obj, dict) or obj.get("step_index") is None:
                    continue
                try:
                    step_idx = int(obj["step_index"])
                except (TypeError, ValueError):
                    continue
                in_t = int(obj.get("input_tokens") or 0)
                cr_t = int(obj.get("cache_read_tokens") or 0)
                out_t = int(obj.get("output_tokens") or 0)
                if in_t <= 0 and cr_t <= 0 and out_t <= 0:
                    continue
                at_str = str(obj.get("created_at") or "").strip()
                s_key = _step_identity_key(step_idx, at_str)
                if s_key in seen_keys:
                    continue
                seen_keys.add(s_key)
                ep = parse_iso_epoch(at_str)
                sm = str(obj.get("model") or "").strip()
                is_ckpt = str(obj.get("type") or "") == "CHECKPOINT"
                parsed.append([step_idx, ep, at_str, sm, in_t, cr_t, out_t, is_ckpt])
    except Exception:
        return []

    explicit_models = [st[3] for st in parsed]
    first_m = next((m for m in explicit_models if m), "")
    last_m = first_m
    final_steps = []
    for idx, st in enumerate(parsed):
        m_val = st[3]
        if m_val:
            last_m = m_val
        elif st[7]:
            m_val = _resolve_checkpoint_model_in_sequence(explicit_models, idx)
        else:
            m_val = last_m
        final_steps.append((st[0], st[1], st[2], m_val or "auto", st[4], st[5], st[6]))

    with _LIVE_TR_CACHE_LOCK:
        _LIVE_TR_CACHE[cache_tp] = (mtime_ns, size, final_steps)
    return final_steps


def collect_live_unrecorded_turns(ledger_rows, cutoff_ts, brain_dir=None):
    """
    Pure read-only overlay of in-flight / not-yet-synced transcript steps since `cutoff_ts`.
    Returns virtual turn dicts (`status='in_flight'`) deduplicated against `ledger_rows`
    for attribution reconciliation and hourly buckets only (never persisted or used for calibration).
    """
    bdir = brain_dir or BRAIN_DIR
    if not bdir or not os.path.isdir(bdir):
        return []

    rec_steps_map, rec_wins_map, ws_map = _collect_recorded_index(ledger_rows or [])
    rec_ranges_map = {}
    for r in ledger_rows or []:
        if r.get("tokenSteps"):
            continue
        tok = r.get("tokens") or {}
        st_s = tok.get("stepStart")
        st_e = tok.get("stepEnd")
        if st_s is None or st_e is None:
            continue
        try:
            rng = (int(st_s), int(st_e))
        except (TypeError, ValueError):
            continue
        cuuid = str(r.get("conversationUuid") or "").strip()
        cid = str(r.get("conversationId") or "").strip()
        for k in (cuuid, cid, cid[:8] if cid else "", cuuid[:8] if cuuid else ""):
            if k:
                rec_ranges_map.setdefault(k, []).append(rng)

    cut = float(cutoff_ts or 0.0)
    virtual_rows = []
    try:
        entries = list(os.scandir(bdir))
    except OSError:
        return []

    for ent in entries:
        if not ent.is_dir():
            continue
        conv_uuid = ent.name
        tp = os.path.join(ent.path, ".system_generated", "logs", "transcript.jsonl")
        try:
            st = os.stat(tp)
        except OSError:
            continue
        if cut > 0.0 and st.st_mtime < (cut - 60.0):
            continue

        steps = _read_transcript_billed_steps_cached(tp, st.st_mtime_ns, st.st_size)
        if not steps:
            continue

        rec_steps = set()
        rec_steps.update(rec_steps_map.get(conv_uuid, ()))
        rec_steps.update(rec_steps_map.get(conv_uuid[:8], ()))
        rec_wins = list(rec_wins_map.get(conv_uuid, ())) + list(rec_wins_map.get(conv_uuid[:8], ()))
        rec_rngs = list(rec_ranges_map.get(conv_uuid, ())) + list(rec_ranges_map.get(conv_uuid[:8], ()))

        by_hr_model = {}
        for si, ep, at_str, m_name, in_t, cr_t, out_t in steps:
            eff_ep = float(ep) if ep is not None else float(st.st_mtime)
            if cut > 0.0 and eff_ep < cut:
                continue
            if _is_step_excluded(si, at_str, rec_steps):
                continue
            if rec_rngs and any(ra <= si <= rb for ra, rb in rec_rngs):
                continue
            if ep is not None and rec_wins and any(ws <= ep <= we for ws, we in rec_wins):
                continue
            hr_key = datetime.fromtimestamp(eff_ep).strftime("%Y-%m-%d %H")
            by_hr_model.setdefault((hr_key, m_name), []).append(
                (si, eff_ep, at_str, m_name, in_t, cr_t, out_t)
            )

        ws = ws_map.get(conv_uuid) or ws_map.get(conv_uuid[:8]) or "-"
        for (_hr_key, m_name), grp in by_hr_model.items():
            s_ep = min(x[1] for x in grp)
            e_ep = max(x[1] for x in grp)
            tin = sum(x[4] for x in grp)
            tcr = sum(x[5] for x in grp)
            tout = sum(x[6] for x in grp)
            virtual_rows.append(
                {
                    "ts": round(float(e_ep), 3),
                    "startTs": round(float(s_ep), 3),
                    "startIso": datetime.fromtimestamp(s_ep).astimezone().isoformat(timespec="seconds"),
                    "endIso": datetime.fromtimestamp(e_ep).astimezone().isoformat(timespec="seconds"),
                    "durationSec": round(max(0.0, e_ep - s_ep), 2),
                    "conversationId": conv_uuid[:8],
                    "conversationUuid": conv_uuid,
                    "workspace": ws,
                    "workspacePath": "",
                    "model": m_name,
                    "invocations": len(grp),
                    "terminationReason": "IN_FLIGHT_OVERLAY",
                    "status": "in_flight",
                    "source": "live_transcript",
                    "tokens": {
                        "input": tin,
                        "cacheRead": tcr,
                        "output": tout,
                        "total": tin + tcr + tout,
                        "billedSteps": len(grp),
                        "stepStart": grp[0][0],
                        "stepEnd": grp[-1][0],
                        "models": [m_name],
                    },
                    "tokenSteps": [
                        {"step": x[0], "at": x[2], "model": x[3], "in": x[4], "cache": x[5], "out": x[6]}
                        for x in grp
                    ],
                    "pools": {},
                }
            )
    return virtual_rows


def _build_synced_turn_entry(conv_uuid, group_items, workspace):
    token_steps = []
    step_epochs = []
    search_web_calls = 0
    error_steps = 0
    subagent_calls = 0
    last_model = ""
    for item in group_items:
        obj = item["obj"]
        if str(obj.get("status") or "").upper() == "ERROR" or bool(obj.get("error")):
            error_steps += 1
        for tc in obj.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            tname = str(tc.get("name") or tc.get("tool") or "").strip().lower()
            if tname == "search_web":
                search_web_calls += 1
            elif tname == "invoke_subagent":
                subagent_calls += 1
        if item["billed"]:
            in_t = item["in"]
            cr_t = item["cache"]
            out_t = item["out"]
            step_rec = {
                "step": item["step"],
                "at": str(obj.get("created_at") or ""),
                "type": str(obj.get("type") or ""),
                "in": in_t,
                "cache": cr_t,
                "out": out_t,
            }
            sm = str(obj.get("model") or "").strip()
            if sm:
                step_rec["model"] = sm
                last_model = sm
            token_steps.append(step_rec)
            if item["ep"] is not None:
                step_epochs.append(item["ep"])

    if not token_steps or not step_epochs:
        return None

    s_ep = min(step_epochs)
    e_ep = max(step_epochs)
    total_in = sum(s["in"] for s in token_steps)
    total_cr = sum(s["cache"] for s in token_steps)
    total_out = sum(s["out"] for s in token_steps)

    return {
        "ts": round(float(e_ep), 3),
        "startTs": round(float(s_ep), 3),
        "startIso": datetime.fromtimestamp(s_ep).astimezone().isoformat(timespec="seconds"),
        "endIso": datetime.fromtimestamp(e_ep).astimezone().isoformat(timespec="seconds"),
        "durationSec": round(max(0.0, e_ep - s_ep), 2),
        "conversationId": conv_uuid[:8],
        "conversationUuid": conv_uuid,
        "workspace": workspace or "-",
        "workspacePath": "",
        "model": last_model or "auto",
        "plan": "",
        "invocations": len(token_steps),
        "terminationReason": "TRANSCRIPT_SYNC",
        "status": "transcript_only",
        "source": "transcript_sync",
        "tokens": {
            "input": total_in,
            "cacheRead": total_cr,
            "output": total_out,
            "total": total_in + total_cr + total_out,
            "billedSteps": len(token_steps),
            "compactions": sum(1 for s in token_steps if s["type"] == "CHECKPOINT"),
            "stepStart": token_steps[0]["step"],
            "stepEnd": token_steps[-1]["step"],
            "models": sorted({s["model"] for s in token_steps if s.get("model")}),
            "searchWebCalls": search_web_calls,
            "errorSteps": error_steps,
            "subagentCalls": subagent_calls,
        },
        "tokenSteps": token_steps,
        "pools": {},
    }


def _collect_untracked_from_transcript(conv_uuid, tp, rec_steps, rec_wins, workspace):
    parsed = []
    last_by_step = {}
    try:
        with open(tp, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict) or obj.get("step_index") is None:
                    continue
                try:
                    step_idx = int(obj["step_index"])
                except (TypeError, ValueError):
                    continue
                at_str = str(obj.get("created_at") or "").strip()
                in_t = int(obj.get("input_tokens") or 0)
                cr_t = int(obj.get("cache_read_tokens") or 0)
                out_t = int(obj.get("output_tokens") or 0)
                billed = (in_t > 0 or cr_t > 0 or out_t > 0)
                ep = parse_iso_epoch(at_str)
                item = {
                    "step": step_idx,
                    "at": at_str,
                    "ep": ep,
                    "type": str(obj.get("type") or ""),
                    "billed": billed,
                    "in": in_t,
                    "cache": cr_t,
                    "out": out_t,
                    "obj": obj,
                }
                prev_pos = last_by_step.get(step_idx)
                if prev_pos is not None:
                    prev_it = parsed[prev_pos]
                    same_instance = (
                        (at_str and at_str == prev_it["at"])
                        or (
                            not prev_it["billed"]
                            and billed
                            and (
                                ep is None
                                or prev_it["ep"] is None
                                or abs(ep - prev_it["ep"]) <= 60.0
                            )
                        )
                        or (not at_str and not prev_it["at"])
                    )
                    if same_instance:
                        if prev_it["billed"] or not billed:
                            continue
                        parsed[prev_pos] = item
                        continue
                last_by_step[step_idx] = len(parsed)
                parsed.append(item)
    except Exception:
        return []

    if not parsed:
        return []

    user_epoch = 0
    for it in parsed:
        if it["type"] == "USER_INPUT":
            user_epoch += 1
        it["user_epoch"] = user_epoch

    raw_groups = []
    cur_group = []
    prev_billed_epoch = None
    prev_billed_ep = None
    for it in parsed:
        st_idx = it["step"]
        ep = it["ep"]
        if it["billed"]:
            already_recorded = _is_step_excluded(st_idx, it["at"], rec_steps) or (
                ep is not None and any(ws <= ep <= we for ws, we in rec_wins)
            )
            if already_recorded:
                if cur_group:
                    raw_groups.append(cur_group)
                    cur_group = []
                prev_billed_epoch = None
                prev_billed_ep = None
                continue
            gap_split = (
                prev_billed_ep is not None
                and ep is not None
                and (ep - prev_billed_ep) > 120.0
            )
            user_split = (
                prev_billed_epoch is not None and it["user_epoch"] != prev_billed_epoch
            )
            if cur_group and (gap_split or user_split):
                raw_groups.append(cur_group)
                cur_group = []
            cur_group.append(it)
            prev_billed_epoch = it["user_epoch"]
            prev_billed_ep = ep
        else:
            if cur_group and it["user_epoch"] == prev_billed_epoch and (
                ep is None or prev_billed_ep is None or (ep - prev_billed_ep) <= 120.0
            ):
                cur_group.append(it)
    if cur_group:
        raw_groups.append(cur_group)

    entries = []
    for grp in raw_groups:
        ent = _build_synced_turn_entry(conv_uuid, grp, workspace)
        if ent is not None:
            entries.append(ent)
    return entries


def sync_untracked_transcripts(
    ledger_path=LEDGER_PATH,
    brain_dir=BRAIN_DIR,
    active_dir=ACTIVE_DIR,
    min_age_sec=90.0,
    now_ts=None,
    stale_active_sec=3600.0,
):
    """
    Discover settled untracked turns (e.g., subagents, swarms, interrupted turns, Hook-OFF)
    from `brain/<uuid>/.system_generated/logs/transcript.jsonl` and append deduplicated
    `status="transcript_only"` rows to `ledger.jsonl`.
    """
    if not os.path.isdir(brain_dir):
        return {"addedTurns": 0, "addedSteps": 0, "scannedFiles": 0}

    cur_ts = float(now_ts) if now_ts is not None else time.time()
    active_ids = set()
    stale_ws_map = {}
    if active_dir and os.path.isdir(active_dir):
        try:
            for fname in os.listdir(active_dir):
                if not fname.endswith(".json"):
                    continue
                stem = fname[:-5]
                af_path = os.path.join(active_dir, fname)
                af_mtime = 0.0
                try:
                    af_mtime = os.path.getmtime(af_path)
                except OSError:
                    af_mtime = cur_ts
                rec = {}
                cid = ""
                rec_ws = ""
                start_ts = 0.0
                try:
                    with open(af_path, "r", encoding="utf-8") as af:
                        rec = json.load(af) or {}
                    cid = str(rec.get("conversationId") or "").strip()
                    rec_ws = str(rec.get("workspace") or "").strip()
                    start_ts = float(rec.get("startTs") or 0.0)
                except Exception:
                    pass

                last_act_ts = max(af_mtime, start_ts)
                is_stale_file = (
                    stale_active_sec is not None
                    and (cur_ts - last_act_ts) >= float(stale_active_sec)
                )
                if is_stale_file:
                    tp_cand = str(rec.get("transcriptPath") or "").strip()
                    if tp_cand.endswith("transcript_full.jsonl"):
                        compact_cand = tp_cand[: -len("transcript_full.jsonl")] + "transcript.jsonl"
                        if os.path.isfile(compact_cand):
                            tp_cand = compact_cand
                    if (not tp_cand or not os.path.isfile(tp_cand)) and (cid or stem):
                        tp_cand = os.path.join(
                            brain_dir, cid or stem, ".system_generated", "logs", "transcript.jsonl"
                        )
                    tr_is_stale = True
                    if tp_cand and os.path.isfile(tp_cand):
                        try:
                            tr_is_stale = (cur_ts - os.path.getmtime(tp_cand)) >= float(stale_active_sec)
                        except OSError:
                            tr_is_stale = False
                    if tr_is_stale:
                        if rec_ws and rec_ws != "-":
                            for k_id in (stem, stem[:8], cid, cid[:8]):
                                if k_id:
                                    stale_ws_map[k_id] = rec_ws
                        try:
                            os.unlink(af_path)
                        except OSError:
                            pass
                        continue

                for k_id in (stem, stem[:8], cid, cid[:8]):
                    if k_id:
                        active_ids.add(k_id)
        except OSError:
            pass

    existing_rows = load_entries(ledger_path)
    rec_steps_map, rec_wins_map, ws_map = _collect_recorded_index(existing_rows)

    candidate_entries = []
    scanned_files = 0
    try:
        names = sorted(os.listdir(brain_dir))
    except OSError:
        return {"addedTurns": 0, "addedSteps": 0, "scannedFiles": 0}

    for conv_uuid in names:
        if conv_uuid in active_ids or conv_uuid[:8] in active_ids:
            continue
        tp = os.path.join(brain_dir, conv_uuid, ".system_generated", "logs", "transcript.jsonl")
        if not os.path.isfile(tp):
            continue
        try:
            if (cur_ts - os.path.getmtime(tp)) < float(min_age_sec):
                continue
        except OSError:
            continue
        scanned_files += 1
        rec_steps = set()
        rec_steps.update(rec_steps_map.get(conv_uuid, ()))
        rec_steps.update(rec_steps_map.get(conv_uuid[:8], ()))
        rec_wins = list(rec_wins_map.get(conv_uuid, ())) + list(rec_wins_map.get(conv_uuid[:8], ()))
        ws = (
            ws_map.get(conv_uuid)
            or ws_map.get(conv_uuid[:8])
            or stale_ws_map.get(conv_uuid)
            or stale_ws_map.get(conv_uuid[:8])
            or "-"
        )
        candidate_entries.extend(
            _collect_untracked_from_transcript(conv_uuid, tp, rec_steps, rec_wins, ws)
        )

    if not candidate_entries:
        return {"addedTurns": 0, "addedSteps": 0, "scannedFiles": scanned_files}

    lock_path = ledger_path + ".lock"
    os.makedirs(os.path.dirname(os.path.abspath(ledger_path)), exist_ok=True)
    with file_lock(lock_path, timeout_sec=10.0):
        latest_rows = load_entries(ledger_path)
        latest_steps_map, latest_wins_map, _ = _collect_recorded_index(latest_rows)
        final_new = []
        for ent in candidate_entries:
            cuuid = ent["conversationUuid"]
            cid = ent["conversationId"]
            seen_s = set()
            seen_s.update(latest_steps_map.get(cuuid, ()))
            seen_s.update(latest_steps_map.get(cid, ()))
            wins = list(latest_wins_map.get(cuuid, ())) + list(latest_wins_map.get(cid, ()))
            ent_tsteps = ent.get("tokenSteps") or []
            if any(_is_step_excluded(s["step"], s.get("at") or "", seen_s) for s in ent_tsteps):
                continue
            mid_ep = ent["ts"]
            if any(ws_a <= mid_ep <= ws_b for ws_a, ws_b in wins):
                continue
            final_new.append(ent)
            for s in ent_tsteps:
                latest_steps_map.setdefault(cuuid, set()).add(_step_identity_key(s["step"], s.get("at") or ""))

        if not final_new:
            return {"addedTurns": 0, "addedSteps": 0, "scannedFiles": scanned_files}

        if os.path.exists(ledger_path):
            shutil.copy2(ledger_path, ledger_path + ".bak")

        merged = latest_rows + final_new
        merged.sort(
            key=lambda r: (
                float(r.get("ts") or parse_iso_epoch(r.get("endIso")) or 0.0),
                float(r.get("startTs") or parse_iso_epoch(r.get("startIso")) or 0.0),
            )
        )
        content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in merged)
        atomic_write_text(ledger_path, content)
        added_steps = sum(int((r.get("tokens") or {}).get("billedSteps") or 0) for r in final_new)
        return {
            "addedTurns": len(final_new),
            "addedSteps": added_steps,
            "scannedFiles": scanned_files,
        }


def run_backfill():
    brain_map = {}
    uuid_path_map = {}
    if os.path.isdir(BRAIN_DIR):
        for name in os.listdir(BRAIN_DIR):
            tp = os.path.join(BRAIN_DIR, name, ".system_generated", "logs", "transcript.jsonl")
            if os.path.isfile(tp):
                uuid_path_map[name] = tp
                brain_map.setdefault(name[:8], []).append((name, tp))

    rows = load_entries()
    rec_steps_map, _, _ = _collect_recorded_index(rows)
    updated = 0
    enriched = 0
    already = 0
    unmatched = 0
    patches = {}

    def _row_key(row_obj):
        return (
            row_obj.get("ts"),
            row_obj.get("startTs"),
            row_obj.get("endIso"),
            row_obj.get("conversationId"),
            row_obj.get("model"),
        )

    for r in rows:
        tok = r.get("tokens")
        if isinstance(tok, dict) and int(tok.get("billedSteps") or 0) > 0:
            already += 1
            tsteps = r.get("tokenSteps") or []
            needs_enrich = ("searchWebCalls" not in tok) or (
                any(isinstance(s, dict) and not s.get("model") for s in tsteps) and tok.get("models") is None
            )
            if needs_enrich:
                short_id = str(r.get("conversationId") or "")[:8]
                full_uuid = str(r.get("conversationUuid") or "")
                tp_cand = uuid_path_map.get(full_uuid)
                if not tp_cand:
                    cands = brain_map.get(short_id, [])
                    for cand_uuid, cand_tp in cands:
                        tp_cand = cand_tp
                        if not full_uuid:
                            full_uuid = cand_uuid
                        break
                if tp_cand:
                    _ch, models_list, sw_calls, err_steps, sub_calls = enrich_turn_steps_from_transcript(
                        tp_cand, tsteps, tok.get("stepStart"), tok.get("stepEnd")
                    )
                    tok["models"] = models_list
                    tok["searchWebCalls"] = sw_calls
                    tok["errorSteps"] = err_steps
                    tok["subagentCalls"] = sub_calls
                    if full_uuid and not r.get("conversationUuid"):
                        r["conversationUuid"] = full_uuid
                    step_models = {
                        int(s["step"]): s["model"]
                        for s in tsteps
                        if isinstance(s, dict) and s.get("step") is not None and s.get("model")
                    }
                    patches.setdefault(_row_key(r), []).append(
                        {
                            "kind": "enrich",
                            "models": models_list,
                            "searchWebCalls": sw_calls,
                            "errorSteps": err_steps,
                            "subagentCalls": sub_calls,
                            "step_models": step_models,
                            "conversationUuid": full_uuid,
                        }
                    )
                    enriched += 1
            continue

        if not is_missing_tokens_row(r):
            continue

        short_id = str(r.get("conversationId") or "")[:8]
        start_ep = r.get("startTs") or parse_iso_epoch(r.get("startIso"))
        end_ep = r.get("ts") or parse_iso_epoch(r.get("endIso"))
        if not short_id or start_ep is None or end_ep is None:
            unmatched += 1
            continue

        candidates = brain_map.get(short_id, [])
        matched_summary = None
        matched_steps = []
        matched_uuid = ""
        for full_uuid, tp in candidates:
            excl = set(rec_steps_map.get(full_uuid, ())) | set(rec_steps_map.get(short_id, ()))
            s_obj, st_list = extract_tokens_by_window(tp, start_ep, end_ep, exclude_steps=excl)
            if s_obj and s_obj["billedSteps"] > 0:
                matched_summary = s_obj
                matched_steps = st_list
                matched_uuid = full_uuid
                break

        if matched_summary:
            r_key = _row_key(r)
            new_start_ts = round(float(start_ep), 3)
            r["startTs"] = new_start_ts
            r["conversationUuid"] = matched_uuid
            r["tokens"] = matched_summary
            r["tokenSteps"] = matched_steps
            patches.setdefault(r_key, []).append(
                {
                    "kind": "backfill",
                    "startTs": new_start_ts,
                    "conversationUuid": matched_uuid,
                    "tokens": matched_summary,
                    "tokenSteps": matched_steps,
                }
            )
            for st_item in matched_steps:
                if isinstance(st_item, dict) and st_item.get("step") is not None:
                    s_key = _step_identity_key(st_item["step"], st_item.get("at") or "")
                    rec_steps_map.setdefault(matched_uuid, set()).add(s_key)
                    rec_steps_map.setdefault(short_id, set()).add(s_key)
            updated += 1
        else:
            unmatched += 1

    if updated > 0 or enriched > 0:
        with file_lock(LEDGER_PATH + ".lock", timeout_sec=10.0):
            latest_rows = load_entries(LEDGER_PATH)
            for lr in latest_rows:
                q = patches.get(_row_key(lr))
                if not q:
                    continue
                p = q.pop(0)
                if p["kind"] == "enrich":
                    ltok = lr.get("tokens")
                    if isinstance(ltok, dict):
                        ltok["models"] = p["models"]
                        ltok["searchWebCalls"] = p["searchWebCalls"]
                        ltok["errorSteps"] = p["errorSteps"]
                        ltok["subagentCalls"] = p["subagentCalls"]
                    step_models = p["step_models"]
                    for ls in lr.get("tokenSteps") or []:
                        if isinstance(ls, dict) and ls.get("step") is not None and not ls.get("model"):
                            sm = step_models.get(int(ls["step"]))
                            if sm:
                                ls["model"] = sm
                    if p["conversationUuid"] and not lr.get("conversationUuid"):
                        lr["conversationUuid"] = p["conversationUuid"]
                elif p["kind"] == "backfill":
                    ltok = lr.get("tokens")
                    if not (isinstance(ltok, dict) and int(ltok.get("billedSteps") or 0) > 0):
                        lr["startTs"] = p["startTs"]
                        lr["conversationUuid"] = p["conversationUuid"]
                        lr["tokens"] = p["tokens"]
                        lr["tokenSteps"] = p["tokenSteps"]
            if os.path.exists(LEDGER_PATH):
                shutil.copy2(LEDGER_PATH, LEDGER_PATH + ".bak")
            content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in latest_rows)
            atomic_write_text(LEDGER_PATH, content)

    sync_res = sync_untracked_transcripts(
        ledger_path=LEDGER_PATH,
        brain_dir=BRAIN_DIR,
        active_dir=ACTIVE_DIR,
    )
    added_turns = sync_res["addedTurns"]
    added_steps = sync_res["addedSteps"]

    if updated == 0 and enriched == 0 and added_turns == 0:
        safe_print(
            f"回填检查完成：已有 Token 明细 {already} 条，新增回填 0 条，补充标记 0 条，"
            f"未入账补录 0 条（未匹配 {unmatched} 条）。"
        )
        return

    safe_print(
        f"历史回填成功：补齐旧记录 {updated} 条，补充逐 step 模型与工具标记 {enriched} 条，"
        f"补录遗漏对话 {added_turns} 轮（{added_steps} 步），原有 {already} 条，未匹配 {unmatched} 条。\n"
        f"（原账本已自动备份至 {LEDGER_PATH}.bak）"
    )


def annotate_pool_anomalies(rows):
    """Classify turn-level resets vs rollbacks across chronological turns."""
    ordered = []
    for idx, r in enumerate(rows):
        s_ep = r.get("startTs") or parse_iso_epoch(r.get("startIso")) or 0.0
        e_ep = r.get("ts") or parse_iso_epoch(r.get("endIso")) or s_ep
        ordered.append((float(e_ep), float(s_ep), idx, r))
    ordered.sort(key=lambda x: (x[0], x[1], x[2]))

    cur_resets_at = {}
    high_water = {}
    win_epoch = {pk: 0 for pk in POOL_KEYS}
    prev_end_ep = {}

    for e_ep, s_ep, _idx, r in ordered:
        pools = r.get("pools") or {}
        any_mid_reset = False
        any_false_reset = False

        for pk in POOL_KEYS:
            p = pools.get(pk)
            if not isinstance(p, dict) or p.get("start") is None or p.get("end") is None:
                continue
            s_val = float(p["start"])
            e_val = float(p["end"])
            r_at = str(p.get("resetsAt") or "")
            raw_reset = bool(p.get("reset"))

            prev_r_at = cur_resets_at.get(pk)
            prev_hw = high_water.get(pk)
            last_ep = prev_end_ep.get(pk)
            r_changed = bool(
                prev_r_at
                and r_at
                and (r_at != prev_r_at)
                and not ((prev_hw or 0.0) <= 1e-6 and s_val <= 1e-6 and e_val <= 1e-6)
            )

            between_reset = False
            mid_reset = False
            false_reset = False

            if raw_reset:
                if r_changed or ((not prev_r_at or not r_at) and e_val < 3.0 and (s_val - e_val) > 3.0):
                    mid_reset = True
                else:
                    false_reset = True
            else:
                if r_changed:
                    between_reset = True
                elif (not prev_r_at or not r_at) and (prev_hw is not None) and s_val < 1.0 and prev_hw > 3.0:
                    between_reset = True

            idle_reconciled = (
                (not between_reset)
                and (not mid_reset)
                and (not false_reset)
                and (not r_at)
                and (prev_hw is not None)
                and (last_ep is not None)
                and ((s_ep - last_ep) > 1800.0)
                and ((prev_hw - s_val) > 0.35)
            )

            if between_reset or mid_reset:
                win_epoch[pk] += 1
                cur_resets_at[pk] = r_at or prev_r_at
                prev_hw = None
            elif idle_reconciled:
                prev_hw = s_val
            elif r_at and not prev_r_at:
                cur_resets_at[pk] = r_at

            stale_start = (
                (not between_reset)
                and (not mid_reset)
                and (not false_reset)
                and (prev_hw is not None)
                and (s_val < prev_hw - 1e-5)
            )

            p["_between_reset"] = between_reset
            p["_mid_reset"] = mid_reset
            p["_false_reset"] = false_reset
            p["_stale_start"] = stale_start
            p["_win_epoch"] = win_epoch[pk]

            if mid_reset:
                high_water[pk] = e_val
                any_mid_reset = True
            elif false_reset:
                if prev_hw is not None:
                    high_water[pk] = max(prev_hw, e_val)
                else:
                    high_water[pk] = e_val
                any_false_reset = True
            else:
                base_hw = prev_hw if prev_hw is not None else s_val
                high_water[pk] = e_val if r.get("status") == "long_gap" else max(base_hw, e_val)

            prev_end_ep[pk] = e_ep

        r["_any_mid_reset"] = any_mid_reset
        r["_any_false_reset"] = any_false_reset


def build_overlap_clusters(rows):
    """Group rows whose [start, end] intervals overlap by >2.0s into connected clusters."""
    intervals = []
    for idx, r in enumerate(rows):
        s_ep = r.get("startTs") or parse_iso_epoch(r.get("startIso"))
        e_ep = r.get("ts") or parse_iso_epoch(r.get("endIso"))
        if s_ep is not None and e_ep is not None:
            intervals.append((float(s_ep), float(e_ep), idx, r))

    intervals.sort(key=lambda x: (x[0], x[1], x[2]))

    # O(N log N) sweep-line equivalent to pairwise min(e1, e2) - max(s1, s2) > 2.0
    overlapping = set()
    max_e = None
    unmarked_heap = []
    for s_ep, e_ep, idx, _r in intervals:
        while unmarked_heap and unmarked_heap[0][0] <= s_ep + 2.0:
            heapq.heappop(unmarked_heap)
        if e_ep - s_ep <= 2.0:
            continue
        if max_e is not None and max_e - s_ep > 2.0:
            overlapping.add(idx)
            while unmarked_heap:
                overlapping.add(heapq.heappop(unmarked_heap)[1])
        else:
            heapq.heappush(unmarked_heap, (e_ep, idx))
        if max_e is None or e_ep > max_e:
            max_e = e_ep

    clusters = []
    for s_ep, e_ep, idx, r in intervals:
        if not clusters:
            clusters.append([s_ep, e_ep, [(idx, r)]])
        else:
            prev_s, prev_e, prev_items = clusters[-1]
            if prev_e - s_ep > 2.0:
                if e_ep > prev_e:
                    clusters[-1][1] = e_ep
                prev_items.append((idx, r))
            else:
                clusters.append([s_ep, e_ep, [(idx, r)]])
    return overlapping, clusters


def _robust_median(vals):
    if not vals:
        return None
    med = statistics.median(vals)
    if len(vals) < 4:
        return med
    mad = statistics.median(abs(v - med) for v in vals)
    if mad <= 1e-9:
        return med
    tol = max(3.5 * mad, 0.02 * abs(med))
    inliers = [v for v in vals if abs(v - med) <= tol]
    return statistics.median(inliers) if inliers else med


def _is_pool_ceiling_clamped(pool_obj):
    """True when a pool's start or end is clamped at the 100% exhaustion ceiling."""
    if not isinstance(pool_obj, dict):
        return False
    s_val = pool_obj.get("start")
    e_val = pool_obj.get("end")
    return (s_val is not None and float(s_val) >= CEILING_CLAMP_PCT) or (
        e_val is not None and float(e_val) >= CEILING_CLAMP_PCT
    )


def estimate_five_h_ratio(rows, monitor_rows=None, pool="gemini", default_ratio=DEFAULT_FIVE_H_RATIO, clean_rows=None):
    """
    Dynamically estimate `Δ5h / ΔWeekly` (e.g. 4.0 on Google AI Ultra) from clean
    non-reset ledger turns and denoised monitor ticks.
    Returns `(ratio, sample_count, calibrated_bool)`.
    """
    samples = []
    is_3p = pool in ("claude_gpt", "3p", "cg")
    target_pool = "claude_gpt" if is_3p else "gemini"
    other_pool = "gemini" if is_3p else "claude_gpt"
    pk5 = "claude_gpt_5h" if is_3p else "gemini_5h"
    pkw = "claude_gpt_weekly" if is_3p else "gemini_weekly"

    for r in rows or []:
        if r.get("status") != "ok" or r.get("_any_mid_reset") or r.get("_any_false_reset"):
            continue
        if not row_touches_pool(r, target_pool) or row_touches_pool(r, other_pool):
            continue
        pools = r.get("pools") or {}
        p5 = pools.get(pk5) or {}
        pw = pools.get(pkw) or {}
        if (
            p5.get("_mid_reset")
            or p5.get("_false_reset")
            or p5.get("_between_reset")
            or pw.get("_mid_reset")
            or pw.get("_false_reset")
            or pw.get("_between_reset")
            or _is_pool_ceiling_clamped(p5)
            or _is_pool_ceiling_clamped(pw)
        ):
            continue
        if p5.get("start") is None or pw.get("start") is None:
            continue
        d5 = float(p5.get("delta") or 0.0)
        dw = float(pw.get("delta") or 0.0)
        if dw >= 0.01 and d5 >= 0.02:
            ratio = d5 / dw
            if 0.5 <= ratio <= 20.0:
                samples.append(ratio)

    if clean_rows is None and monitor_rows:
        import agy_monitor

        clean_rows = agy_monitor.clean_monitor_timeline(monitor_rows)

    if clean_rows:
        dk5, dkw = ("dc5", "dcw") if is_3p else ("dg5", "dgw")
        rk5, rkw = ("c5", "cw") if is_3p else ("g5", "gw")
        for c in clean_rows:
            if c["window_resets"][rk5] or c["window_resets"][rkw]:
                continue
            if c["reset_flags"][rk5] or c["reset_flags"][rkw]:
                continue
            if (c.get(rk5) is not None and float(c[rk5]) >= CEILING_CLAMP_PCT) or (
                c.get(rkw) is not None and float(c[rkw]) >= CEILING_CLAMP_PCT
            ):
                continue
            d5 = float(c.get(dk5) or 0.0)
            dw = float(c.get(dkw) or 0.0)
            if dw >= 0.01 and d5 >= 0.02:
                ratio = d5 / dw
                if 0.5 <= ratio <= 20.0:
                    samples.append(ratio)

    if len(samples) >= 3:
        med = _robust_median(samples)
        if med is not None and 0.5 <= med <= 20.0:
            return round(float(med), 6), len(samples), True
    return float(default_ratio), len(samples), False


def _is_quiet_golden_interval(
    s_ts, e_ts, s_gw, e_gw, s_g5, e_g5, mon_ts, mon_ok, is_3p=False, window_sec=150.0, weekly_only=False
):
    if not mon_ts or s_ts is None or e_ts is None:
        return False
    if s_gw is None or e_gw is None:
        return False
    if (not weekly_only) and (s_g5 is None or e_g5 is None):
        return False
    k5, kw = ("c5", "cw") if is_3p else ("g5", "gw")
    i0 = bisect.bisect_left(mon_ts, float(s_ts) - window_sec)
    i1 = bisect.bisect_right(mon_ts, float(s_ts) - 1.0)
    pre = mon_ok[i0:i1]
    j0 = bisect.bisect_left(mon_ts, float(e_ts) + 1.0)
    j1 = bisect.bisect_right(mon_ts, float(e_ts) + window_sec)
    post = mon_ok[j0:j1]
    if len(pre) < 2 or len(post) < 2:
        return False
    if any(m.get(kw) is None for m in pre) or any(m.get(kw) is None for m in post):
        return False
    pre_w = [float(m[kw]) for m in pre]
    post_w = [float(m[kw]) for m in post]
    if (max(pre_w) - min(pre_w)) >= 1e-4 or (max(post_w) - min(post_w)) >= 1e-4:
        return False
    if abs(pre_w[-1] - float(s_gw)) >= 1e-4 or abs(post_w[0] - float(e_gw)) >= 1e-4:
        return False

    if not weekly_only:
        if any(m.get(k5) is None for m in pre) or any(m.get(k5) is None for m in post):
            return False
        pre_5 = [float(m[k5]) for m in pre]
        post_5 = [float(m[k5]) for m in post]
        if (max(pre_5) - min(pre_5)) >= 1e-4 or (max(post_5) - min(post_5)) >= 1e-4:
            return False
        if abs(pre_5[-1] - float(s_g5)) >= 1e-4 or abs(post_5[0] - float(e_g5)) >= 1e-4:
            return False
    return True


def _collect_isolated_transcript_golden_samples(
    rows, mon_ts, mon_ok, gem_ratio, gem_5h_to_w, extra_overlap_rows=None
):
    """
    Collect high-confidence golden samples from isolated `transcript_only` turns using
    1-minute monitor plateaus (requires >=2 flat pre-ticks and >=3 flat post-ticks).
    """
    if not mon_ts or not mon_ok or not rows:
        return {}

    intervals_by_pool = {False: [], True: []}

    def _add_pool_intervals(seq, prefix):
        for i, r in enumerate(seq or []):
            st = r.get("startTs") or parse_iso_epoch(r.get("startIso"))
            et = r.get("ts") or parse_iso_epoch(r.get("endIso")) or st
            if st is None or et is None:
                continue
            models_in_row = list(_effective_step_models(_row_pool_model_tokens(r)).keys())
            for is_3p in {is_third_party_model(mk) for mk in models_in_row}:
                intervals_by_pool[is_3p].append((float(st), float(et), (prefix, i)))

    _add_pool_intervals(rows, "row")
    _add_pool_intervals(extra_overlap_rows, "extra")

    collected = {}
    for idx, r in enumerate(rows):
        if r.get("status") != "transcript_only":
            continue
        tok = r.get("tokens") or {}
        if int(tok.get("searchWebCalls") or 0) > 0 or int(tok.get("errorSteps") or 0) > 0:
            continue
        by_m = split_turn_steps_by_model(r)
        if by_m is not None and len(by_m) >= 2:
            continue
        m = next(iter(by_m.keys())) if (by_m and len(by_m) == 1) else str(r.get("model") or "auto")
        if not m or m == "auto":
            continue
        eq1m = eq_input_1m(tok, m)
        if eq1m < 0.005:
            continue
        is_3p = is_third_party_model(m)
        s_ep = r.get("startTs") or parse_iso_epoch(r.get("startIso"))
        e_ep = r.get("ts") or parse_iso_epoch(r.get("endIso"))
        if s_ep is None or e_ep is None:
            continue
        s_ep = float(s_ep)
        e_ep = float(e_ep)
        my_tag = ("row", idx)
        if any(
            tag != my_tag and ts_e >= s_ep - 90.0 and ts_s <= e_ep + 180.0
            for ts_s, ts_e, tag in intervals_by_pool[is_3p]
        ):
            continue

        bi = bisect.bisect_right(mon_ts, s_ep - 1.0) - 1
        ai = bisect.bisect_left(mon_ts, e_ep + 1.0)
        if bi < 1 or ai + 2 >= len(mon_ok):
            continue
        mb0, mb1 = mon_ok[bi - 1], mon_ok[bi]
        ma0, ma1, ma2 = mon_ok[ai], mon_ok[ai + 1], mon_ok[ai + 2]
        if (s_ep - float(mb1["ts"])) > 180.0 or (float(ma0["ts"]) - e_ep) > 180.0:
            continue
        if (float(mb1["ts"]) - float(mb0["ts"])) > 180.0 or (float(ma2["ts"]) - float(ma0["ts"])) > 300.0:
            continue

        k5, kw = ("c5", "cw") if is_3p else ("g5", "gw")
        if any(x.get(kw) is None for x in (mb0, mb1, ma0, ma1, ma2)):
            continue
        r_pre = ((mb1.get("resets") or {}).get(kw)) or ""
        r_post = ((ma0.get("resets") or {}).get(kw)) or ""
        if r_pre != r_post:
            continue
        if any(
            any("reset" in str(ev) or "stale" in str(ev) for ev in (x.get("events") or []))
            for x in (mb0, mb1, ma0, ma1, ma2)
        ):
            continue
        pre_w0, pre_w1 = float(mb0[kw]), float(mb1[kw])
        post_ws = (float(ma0[kw]), float(ma1[kw]), float(ma2[kw]))
        if pre_w1 >= CEILING_CLAMP_PCT or float(ma0[kw]) >= CEILING_CLAMP_PCT:
            continue
        if abs(pre_w0 - pre_w1) >= 1e-4 or (max(post_ws) - min(post_ws)) >= 1e-4:
            continue
        dw = float(ma0[kw]) - pre_w1
        if dw <= 0.0:
            continue

        if is_3p:
            val = dw / eq1m
        else:
            if any(x.get(k5) is None for x in (mb0, mb1, ma0, ma1, ma2)):
                continue
            pre_50, pre_51 = float(mb0[k5]), float(mb1[k5])
            post_5s = (float(ma0[k5]), float(ma1[k5]), float(ma2[k5]))
            if pre_51 >= CEILING_CLAMP_PCT or float(ma0[k5]) >= CEILING_CLAMP_PCT:
                continue
            if abs(pre_50 - pre_51) >= 1e-4 or (max(post_5s) - min(post_5s)) >= 1e-4:
                continue
            d5 = float(ma0[k5]) - pre_51
            if d5 <= 0.0 or abs((d5 / dw) - gem_ratio) / gem_ratio > 0.015:
                continue
            val = (d5 * gem_5h_to_w) / eq1m

        collected.setdefault(m, []).append((s_ep, val))
    return collected


def _detect_rate_regime_shift(samples):
    """
    Detect an unannounced regime step change in timestamped calibration samples
    `[(ts, val, is_golden), ...]`. Returns schedule metadata dict or None.
    """
    pts = sorted(samples, key=lambda x: x[0])
    n = len(pts)
    if n < 4:
        return None

    best = None
    for k in range(2, n - 1):
        head = pts[:k]
        tail = pts[k:]
        h_vals = [x[1] for x in head]
        t_vals = [x[1] for x in tail]
        h_g = [x[1] for x in head if x[2]]
        t_g = [x[1] for x in tail if x[2]]
        h_med = _robust_median(h_g if len(h_g) >= 2 else h_vals)
        t_med = _robust_median(t_g if len(t_g) >= 2 else t_vals)
        if not h_med or not t_med or h_med <= 1e-6 or t_med <= 1e-6:
            continue
        ratio = t_med / h_med
        if not (ratio >= 1.35 or ratio <= 1.0 / 1.35):
            continue

        tol_t = max(0.10 * t_med, 0.005)
        tol_h = max(0.15 * h_med, 0.005)
        tol_h_tight = max(0.12 * h_med, 0.005)
        t_inliers = [v for v in t_vals if abs(v - t_med) <= tol_t]
        h_inliers = [v for v in h_vals if abs(v - h_med) <= tol_h_tight]
        if len(t_inliers) < 2 or (len(t_inliers) / len(t_vals)) < 0.75:
            continue
        if len(h_inliers) < 2 or (len(h_inliers) / len(h_vals)) < 0.60:
            continue
        if abs(t_vals[0] - t_med) > tol_t or abs(t_vals[-1] - t_med) > tol_t:
            continue
        if any(abs(v - h_med) <= tol_h for v in t_vals):
            continue
        if not t_g and len(t_inliers) < 3:
            continue

        err = sum(min(abs(v - h_med) / h_med, 1.0) for v in h_vals) + sum(
            min(abs(v - t_med) / t_med, 1.0) for v in t_vals
        )
        if best is None or err < best[0]:
            best = (err, k, head, tail, h_med, t_med, t_g, t_vals)

    if best is None:
        return None
    _, _k, _head, tail, h_med, t_med, t_g, t_vals = best
    shift_ts = float(tail[0][0])
    return {
        "prevRate": h_med,
        "newRate": t_med,
        "shiftTs": shift_ts,
        "shiftIso": datetime.fromtimestamp(shift_ts).strftime("%Y-%m-%d %H:%M"),
        "segments": ((0.0, h_med), (shift_ts, t_med)),
        "activeSamples": list(t_g if len(t_g) >= 2 else t_vals),
    }


def calibrate_weekly_model_rates(
    rows,
    overlapping_indices,
    all_clusters,
    monitor_rows=None,
    clean_rows=None,
    gem_ratio=None,
    return_schedules=False,
    extra_overlap_rows=None,
):
    """
    Calibrate Weekly % per 1M Equivalent Input per model:
      - Uses dynamically inferred 5h:Weekly ratio (`estimate_five_h_ratio`) when 5h pool exists,
        preserving 4x precision while generalizing beyond AI Ultra (4:1).
      - Falls back cleanly to weekly-only delta when 5h pool is absent.
      - Uses per-pool interval overlap isolation (including in-flight `extra_overlap_rows`)
        so cross-pool concurrency never blocks calibration and concurrent same-pool swarm
        activity cannot poison a single-turn sample.
      - Prefers quiet-window golden samples (`monitor_rows`), supplements with isolated
        `transcript_only` monitor-verified samples, detects mid-history regime shifts
        (returning piecewise rate schedules when `return_schedules=True`), and runs Pass-2
        residual solver per pool for clean mixed-model turns.
    """
    if gem_ratio is None:
        gem_ratio, _, _ = estimate_five_h_ratio(
            rows, monitor_rows=monitor_rows, pool="gemini", clean_rows=clean_rows
        )
    gem_5h_to_w = 1.0 / float(gem_ratio)

    mon_ok = []
    mon_ts = []
    if monitor_rows:
        mon_ok = sorted(
            (
                m
                for m in monitor_rows
                if m.get("ok")
                and m.get("billingMode") != "paygo"
                and m.get("gw") is not None
                and m.get("ts") is not None
            ),
            key=lambda x: float(x["ts"]),
        )
        mon_ts = [float(m["ts"]) for m in mon_ok]

    # Build per-pool sorted intervals + prefix-max end times for O(log N) same-pool overlap queries
    pool_intervals = {False: [], True: []}

    def _index_pool_intervals(seq, prefix):
        for i, r in enumerate(seq or []):
            st = r.get("startTs") or parse_iso_epoch(r.get("startIso"))
            et = r.get("ts") or parse_iso_epoch(r.get("endIso")) or st
            if st is None or et is None:
                continue
            st_f, et_f = float(st), float(et)
            models_in_row = list(_effective_step_models(_row_pool_model_tokens(r)).keys())
            for p_is_3p in {is_third_party_model(mk) for mk in models_in_row}:
                pool_intervals[p_is_3p].append((st_f, et_f, (prefix, i)))

    _index_pool_intervals(rows, "row")
    _index_pool_intervals(extra_overlap_rows, "extra")

    pool_starts = {}
    pool_prefix_max_e = {}
    for p_key in (False, True):
        ivs = pool_intervals[p_key]
        ivs.sort(key=lambda x: (x[0], x[1]))
        pool_starts[p_key] = [x[0] for x in ivs]
        pmax = []
        cur_m = float("-inf")
        for _, et_f, _ in ivs:
            if et_f > cur_m:
                cur_m = et_f
            pmax.append(cur_m)
        pool_prefix_max_e[p_key] = pmax

    def _has_same_pool_overlap(s_ep, e_ep, is_3p_pool, exclude_tags):
        if s_ep is None or e_ep is None:
            return False
        s_val = float(s_ep)
        e_val = float(e_ep)
        if e_val - s_val <= 2.0:
            return False
        p_key = bool(is_3p_pool)
        ivs = pool_intervals[p_key]
        if not ivs:
            return False
        hi = bisect.bisect_left(pool_starts[p_key], e_val - 2.0)
        pmax = pool_prefix_max_e[p_key]
        for k in range(hi - 1, -1, -1):
            if pmax[k] <= s_val + 2.0:
                break
            ts_s, ts_e, tag = ivs[k]
            if tag in exclude_tags:
                continue
            if min(e_val, ts_e) - max(s_val, ts_s) > 2.0:
                return True
        return False

    regular_samples = {}
    golden_samples = {}
    pass2_candidates = []

    for idx, r in enumerate(rows):
        if r.get("status") != "ok":
            continue
        if r.get("_any_mid_reset"):
            continue
        tok = r.get("tokens") or {}
        if int(tok.get("searchWebCalls") or 0) > 0 or int(tok.get("errorSteps") or 0) > 0:
            continue
        by_m = split_turn_steps_by_model(r)
        if by_m is not None and len(by_m) >= 2:
            pass2_candidates.append((idx, r, by_m))
            continue

        m = next(iter(by_m.keys())) if (by_m and len(by_m) == 1) else str(r.get("model") or "auto")
        if not m or m == "auto":
            continue
        eq1m = eq_input_1m(tok, m)
        if eq1m < 0.003:
            continue
        pools = r.get("pools") or {}
        s_ep = r.get("startTs") or parse_iso_epoch(r.get("startIso"))
        e_ep = r.get("ts") or parse_iso_epoch(r.get("endIso"))
        is_3p = is_third_party_model(m)
        if _has_same_pool_overlap(s_ep, e_ep, is_3p, {("row", idx)}):
            continue
        sample_ts = float(s_ep if s_ep is not None else (e_ep if e_ep is not None else 0.0))

        if is_3p:
            p5 = pools.get("claude_gpt_5h") or {}
            pw = pools.get("claude_gpt_weekly") or {}
            if (
                pw.get("_mid_reset")
                or pw.get("_false_reset")
                or pw.get("start") is None
                or _is_pool_ceiling_clamped(pw)
            ):
                continue
            dw = float(pw.get("delta") or 0.0)
            if dw < 0.0:
                continue
            val = dw / eq1m
            regular_samples.setdefault(m, []).append((sample_ts, val))
            weekly_only = p5.get("start") is None
            if _is_quiet_golden_interval(
                s_ep, e_ep, pw.get("start"), pw.get("end"), p5.get("start"), p5.get("end"),
                mon_ts, mon_ok, is_3p=True, weekly_only=weekly_only
            ):
                golden_samples.setdefault(m, []).append((sample_ts, val))
        else:
            p5 = pools.get("gemini_5h") or {}
            pw = pools.get("gemini_weekly") or {}
            if (
                p5.get("_mid_reset")
                or p5.get("_false_reset")
                or pw.get("_mid_reset")
                or pw.get("_false_reset")
                or _is_pool_ceiling_clamped(pw)
                or _is_pool_ceiling_clamped(p5)
            ):
                continue
            if pw.get("start") is None:
                continue
            dw = float(pw.get("delta") or 0.0)
            has_5h = p5.get("start") is not None and p5.get("end") is not None
            if has_5h:
                d5 = float(p5.get("delta") or 0.0)
                if d5 < 0.0 or dw < 0.0:
                    continue
                if d5 == 0.0 and dw != 0.0:
                    continue
                if dw > 0.0 and abs((d5 / dw) - gem_ratio) / gem_ratio > 0.05:
                    continue
                val = (d5 * gem_5h_to_w) / eq1m
                regular_samples.setdefault(m, []).append((sample_ts, val))
                if (dw <= 0.0 or abs((d5 / dw) - gem_ratio) / gem_ratio <= 0.015) and _is_quiet_golden_interval(
                    s_ep, e_ep, pw.get("start"), pw.get("end"), p5.get("start"), p5.get("end"),
                    mon_ts, mon_ok, is_3p=False, weekly_only=False
                ):
                    golden_samples.setdefault(m, []).append((sample_ts, val))
            else:
                if dw < 0.0:
                    continue
                val = dw / eq1m
                regular_samples.setdefault(m, []).append((sample_ts, val))
                if _is_quiet_golden_interval(
                    s_ep, e_ep, pw.get("start"), pw.get("end"), None, None,
                    mon_ts, mon_ok, is_3p=False, weekly_only=True
                ):
                    golden_samples.setdefault(m, []).append((sample_ts, val))

    for s_ep, e_ep, items in all_clusters:
        if len(items) < 2:
            continue
        cluster_rows = [r for _, r in items]
        cluster_tags = {("row", r_idx) for r_idx, _ in items}
        if any(
            r.get("status") != "ok"
            or r.get("_any_false_reset")
            or r.get("_any_mid_reset")
            or int((r.get("tokens") or {}).get("billedSteps") or 0) <= 0
            or int((r.get("tokens") or {}).get("searchWebCalls") or 0) > 0
            or int((r.get("tokens") or {}).get("errorSteps") or 0) > 0
            for r in cluster_rows
        ):
            continue

        row_models = set()
        has_mixed = False
        for r in cluster_rows:
            bm = split_turn_steps_by_model(r)
            if bm is not None and len(bm) >= 2:
                has_mixed = True
                break
            eff_m = next(iter(bm.keys())) if (bm and len(bm) == 1) else str(r.get("model") or "auto")
            row_models.add(eff_m)
        if has_mixed or len(row_models) != 1:
            continue
        m = next(iter(row_models))
        if not m or m == "auto":
            continue

        cluster_eq1m = sum(eq_input_1m(r.get("tokens") or {}, m) for r in cluster_rows)
        if cluster_eq1m < 0.005:
            continue

        is_3p_m = is_third_party_model(m)
        if _has_same_pool_overlap(s_ep, e_ep, is_3p_m, cluster_tags):
            continue
        pk5 = "claude_gpt_5h" if is_3p_m else "gemini_5h"
        pkw = "claude_gpt_weekly" if is_3p_m else "gemini_weekly"

        s5_list, e5_list, sw_list, ew_list = [], [], [], []
        epochs_5h = set()
        epochs_wk = set()
        wk_bad = False
        p5_bad = False
        any_has_5h = False
        for r in cluster_rows:
            p5 = (r.get("pools") or {}).get(pk5) or {}
            pw = (r.get("pools") or {}).get(pkw) or {}
            if (
                pw.get("_mid_reset")
                or pw.get("_false_reset")
                or pw.get("_between_reset")
                or _is_pool_ceiling_clamped(pw)
                or pw.get("start") is None
                or pw.get("end") is None
            ):
                wk_bad = True
                break
            epochs_wk.add(pw.get("_win_epoch", 0))
            sw_list.append(float(pw["start"]))
            ew_list.append(float(pw["end"]))
            if p5.get("start") is not None or p5.get("end") is not None:
                any_has_5h = True
            if (
                p5.get("start") is not None
                and p5.get("end") is not None
                and not p5.get("_mid_reset")
                and not p5.get("_false_reset")
                and not p5.get("_between_reset")
                and not _is_pool_ceiling_clamped(p5)
            ):
                epochs_5h.add(p5.get("_win_epoch", 0))
                s5_list.append(float(p5["start"]))
                e5_list.append(float(p5["end"]))
            else:
                p5_bad = True

        if wk_bad or len(sw_list) != len(cluster_rows) or len(epochs_wk) != 1:
            continue

        s_wk, e_wk = min(sw_list), max(ew_list)
        if e_wk >= CEILING_CLAMP_PCT:
            continue
        c_dw = e_wk - s_wk
        if c_dw < -1e-6:
            continue
        c_dw = max(0.0, c_dw)

        has_5h = (not p5_bad) and len(epochs_5h) == 1 and len(s5_list) == len(cluster_rows)
        if (not is_3p_m) and any_has_5h and not has_5h:
            continue
        if has_5h:
            s_5h, e_5h = min(s5_list), max(e5_list)
            if e_5h >= CEILING_CLAMP_PCT:
                continue
            c_d5 = e_5h - s_5h
            if c_d5 < -1e-6:
                continue
            c_d5 = max(0.0, c_d5)
        else:
            s_5h = e_5h = None
            c_d5 = None

        c_ts = float(s_ep if s_ep is not None else (e_ep if e_ep is not None else 0.0))
        if is_3p_m:
            val = c_dw / cluster_eq1m
            regular_samples.setdefault(m, []).append((c_ts, val))
            if _is_quiet_golden_interval(
                s_ep, e_ep, s_wk, e_wk, s_5h, e_5h, mon_ts, mon_ok, is_3p=True, weekly_only=(not has_5h)
            ):
                golden_samples.setdefault(m, []).append((c_ts, val))
        elif has_5h:
            if c_d5 == 0.0 and c_dw != 0.0:
                continue
            if c_d5 > 0.0 and (c_dw <= 0.0 or abs((c_d5 / c_dw) - gem_ratio) / gem_ratio > 0.05):
                continue
            val = (c_d5 * gem_5h_to_w) / cluster_eq1m
            regular_samples.setdefault(m, []).append((c_ts, val))
            if (c_dw <= 0.0 or abs((c_d5 / c_dw) - gem_ratio) / gem_ratio <= 0.015) and _is_quiet_golden_interval(
                s_ep, e_ep, s_wk, e_wk, s_5h, e_5h, mon_ts, mon_ok, is_3p=False, weekly_only=False
            ):
                golden_samples.setdefault(m, []).append((c_ts, val))
        else:
            val = c_dw / cluster_eq1m
            regular_samples.setdefault(m, []).append((c_ts, val))
            if _is_quiet_golden_interval(
                s_ep, e_ep, s_wk, e_wk, None, None, mon_ts, mon_ok, is_3p=False, weekly_only=True
            ):
                golden_samples.setdefault(m, []).append((c_ts, val))

    # Merge isolated monitor-verified transcript_only golden samples when hook data is missing
    if mon_ok:
        ts_golden = _collect_isolated_transcript_golden_samples(
            rows, mon_ts, mon_ok, gem_ratio, gem_5h_to_w, extra_overlap_rows=extra_overlap_rows
        )
        for m, pts in ts_golden.items():
            regular_samples.setdefault(m, []).extend(pts)
            golden_samples.setdefault(m, []).extend(pts)

    rates_weekly = {}
    selected_samples = {}
    rate_schedules = {}
    for m in sorted(set(regular_samples.keys()) | set(golden_samples.keys())):
        g_pairs = golden_samples.get(m, [])
        r_pairs = regular_samples.get(m, [])
        g_set = set(g_pairs)
        combined = []
        seen_pairs = set()
        for pt in r_pairs:
            if pt not in seen_pairs:
                seen_pairs.add(pt)
                combined.append((pt[0], pt[1], pt in g_set))
        for pt in g_pairs:
            if pt not in seen_pairs:
                seen_pairs.add(pt)
                combined.append((pt[0], pt[1], True))

        shift = _detect_rate_regime_shift(combined)
        if shift is not None:
            rates_weekly[m] = shift["newRate"]
            selected_samples[m] = shift["activeSamples"]
            rate_schedules[m] = shift
            continue

        g_vals = [pt[1] for pt in g_pairs]
        r_vals = [pt[1] for pt in r_pairs]
        chosen = g_vals if (len(g_vals) >= 2 or (len(g_vals) == 1 and len(r_vals) <= 2)) else r_vals
        if chosen:
            selected_samples[m] = chosen
            rates_weekly[m] = _robust_median(chosen)

    # Pass 2: per-pool residual solver for clean mixed turns
    pass2_regular = {}
    pass2_golden = {}
    for idx, r, by_m_full in pass2_candidates:
        pools = r.get("pools") or {}
        s_ep = r.get("startTs") or parse_iso_epoch(r.get("startIso"))
        e_ep = r.get("ts") or parse_iso_epoch(r.get("endIso"))
        mix_ts = float(s_ep if s_ep is not None else (e_ep if e_ep is not None else 0.0))

        by_m_real = {mk: tm for mk, tm in by_m_full.items() if mk and mk != "auto"}
        if not by_m_real:
            continue

        for pool_3p in sorted({is_third_party_model(mk) for mk in by_m_real}):
            if _has_same_pool_overlap(s_ep, e_ep, pool_3p, {("row", idx)}):
                continue
            by_m = {mk: tm for mk, tm in by_m_real.items() if is_third_party_model(mk) == pool_3p}
            unknown = [mk for mk in by_m if mk not in rates_weekly]
            if len(unknown) != 1:
                continue
            mu = unknown[0]
            if not mu or mu == "auto":
                continue
            eq_u = eq_input_1m(by_m[mu], mu)
            if eq_u < 0.02:
                continue

            known_est = 0.0
            for mk in by_m:
                if mk == mu:
                    continue
                r_mk, _, _ = resolve_model_rate(
                    mk, rates_weekly, at_ts=mix_ts, rate_schedules=rate_schedules
                )
                known_est += eq_input_1m(by_m[mk], mk) * float(r_mk or 0.0)

            if pool_3p:
                p5 = pools.get("claude_gpt_5h") or {}
                pw = pools.get("claude_gpt_weekly") or {}
                if (
                    pw.get("_mid_reset")
                    or pw.get("_false_reset")
                    or pw.get("start") is None
                    or _is_pool_ceiling_clamped(pw)
                ):
                    continue
                obs_w = float(pw.get("delta") or 0.0)
                if obs_w <= 0.0:
                    continue
                resid = obs_w - known_est
                if resid >= 0.0:
                    val = resid / eq_u
                    pass2_regular.setdefault(mu, []).append(val)
                    if _is_quiet_golden_interval(
                        s_ep, e_ep, pw.get("start"), pw.get("end"), p5.get("start"), p5.get("end"),
                        mon_ts, mon_ok, is_3p=True, weekly_only=(p5.get("start") is None)
                    ):
                        pass2_golden.setdefault(mu, []).append(val)
            else:
                p5 = pools.get("gemini_5h") or {}
                pw = pools.get("gemini_weekly") or {}
                if (
                    p5.get("_mid_reset")
                    or p5.get("_false_reset")
                    or pw.get("_mid_reset")
                    or pw.get("_false_reset")
                    or _is_pool_ceiling_clamped(pw)
                    or _is_pool_ceiling_clamped(p5)
                ):
                    continue
                if pw.get("start") is None:
                    continue
                dw = float(pw.get("delta") or 0.0)
                has_5h = p5.get("start") is not None and p5.get("end") is not None
                if has_5h:
                    d5 = float(p5.get("delta") or 0.0)
                    if d5 < 0.0 or dw <= 0.0 or abs((d5 / dw) - gem_ratio) / gem_ratio > 0.05:
                        continue
                    resid = (d5 * gem_5h_to_w) - known_est
                    if resid >= 0.0:
                        val = resid / eq_u
                        pass2_regular.setdefault(mu, []).append(val)
                        if abs((d5 / dw) - gem_ratio) / gem_ratio <= 0.015 and _is_quiet_golden_interval(
                            s_ep, e_ep, pw.get("start"), pw.get("end"), p5.get("start"), p5.get("end"),
                            mon_ts, mon_ok, is_3p=False, weekly_only=False
                        ):
                            pass2_golden.setdefault(mu, []).append(val)
                else:
                    if dw <= 0.0:
                        continue
                    resid = dw - known_est
                    if resid >= 0.0:
                        val = resid / eq_u
                        pass2_regular.setdefault(mu, []).append(val)
                        if _is_quiet_golden_interval(
                            s_ep, e_ep, pw.get("start"), pw.get("end"), None, None,
                            mon_ts, mon_ok, is_3p=False, weekly_only=True
                        ):
                            pass2_golden.setdefault(mu, []).append(val)

    for mu in sorted(set(pass2_regular.keys()) | set(pass2_golden.keys())):
        if mu in rates_weekly:
            continue
        g_vals = pass2_golden.get(mu, [])
        r_vals = pass2_regular.get(mu, [])
        chosen = g_vals if (len(g_vals) >= 2 or (len(g_vals) == 1 and len(r_vals) <= 2)) else r_vals
        if chosen:
            selected_samples[mu] = chosen
            rates_weekly[mu] = _robust_median(chosen)

    if return_schedules:
        return rates_weekly, selected_samples, rate_schedules
    return rates_weekly, selected_samples


def _measured_cw_delta(r):
    """Compute single-turn measured Claude/GPT Weekly % delta."""
    pools = r.get("pools") or {}
    pw = pools.get("claude_gpt_weekly") or {}
    if pw.get("_false_reset"):
        return None, "false_reset"
    if pw.get("_mid_reset"):
        return max(0.0, float(pw.get("end") or 0.0)), "mid_reset"
    return max(0.0, float(pw.get("delta") or 0.0)), "ok"


def _measured_gw_delta(r, five_h_to_weekly=FIVE_H_TO_WEEKLY):
    """Compute single-turn measured Gemini Weekly % delta using `five_h_to_weekly`."""
    pools = r.get("pools") or {}
    p5 = pools.get("gemini_5h") or {}
    pw = pools.get("gemini_weekly") or {}
    if pw.get("_false_reset"):
        if not p5.get("_mid_reset") and not p5.get("_false_reset") and p5.get("start") is not None:
            return max(0.0, float(p5.get("delta") or 0.0)) * five_h_to_weekly, "ok_from_5h"
        return None, "false_reset"
    if p5.get("_false_reset") and float(pw.get("delta") or 0.0) <= 0.0:
        return None, "false_reset"
    if pw.get("_mid_reset"):
        return max(0.0, float(pw.get("end") or 0.0)), "mid_reset"

    dw = max(0.0, float(pw.get("delta") or 0.0))
    if not p5.get("_mid_reset") and not p5.get("_false_reset") and p5.get("start") is not None:
        d5_w = max(0.0, float(p5.get("delta") or 0.0)) * five_h_to_weekly
        if abs(d5_w - dw) <= 0.002:
            return d5_w, "ok"
    return dw, ("5h_reset_ok" if p5.get("_mid_reset") else "ok")


def turn_measured_weekly_delta(r, five_h_to_weekly=FIVE_H_TO_WEEKLY):
    """Compute single-turn measured Weekly % delta using `five_h_to_weekly`."""
    touches_gem = row_touches_pool(r, "gemini")
    touches_cg = row_touches_pool(r, "claude_gpt")
    if touches_cg and not touches_gem:
        return _measured_cw_delta(r)
    if touches_gem and not touches_cg:
        return _measured_gw_delta(r, five_h_to_weekly=five_h_to_weekly)
    gw_val, gw_kind = _measured_gw_delta(r, five_h_to_weekly=five_h_to_weekly)
    cw_val, cw_kind = _measured_cw_delta(r)
    if gw_val is None and cw_val is None:
        return None, "false_reset"
    tot = float(gw_val or 0.0) + float(cw_val or 0.0)
    if gw_kind == "mid_reset" or cw_kind == "mid_reset":
        return tot, "mid_reset"
    return tot, "ok"


def _compute_pool_active_and_span(
    valid_items,
    pool_key,
    weekly_rates,
    model_filter=None,
    five_h_to_weekly=FIVE_H_TO_WEEKLY,
    rate_preset="none",
    rate_schedules=None,
):
    """Compute `(active_delta, span_delta)` for a weekly pool (`gemini_weekly` or `claude_gpt_weekly`)."""
    win_bounds = {}
    win_order = []
    for _s_dt, _e_dt, r in valid_items:
        pw = (r.get("pools") or {}).get(pool_key) or {}
        if pw.get("start") is None or pw.get("end") is None:
            continue
        s_val = float(pw["start"])
        e_val = float(pw["end"])
        ep_key = pw.get("_win_epoch", 0)
        if ep_key not in win_bounds:
            win_order.append(ep_key)
            if pw.get("_mid_reset") or (pw.get("_between_reset") and len(win_order) > 1):
                base = 0.0
            elif pw.get("_false_reset"):
                base = e_val
            else:
                base = s_val
            win_bounds[ep_key] = [base, max(base, e_val)]
        else:
            win_bounds[ep_key][1] = max(win_bounds[ep_key][1], e_val)
    span_val = sum(max(0.0, win_bounds[k][1] - win_bounds[k][0]) for k in win_order)

    clusters = []
    for s_dt, e_dt, r in valid_items:
        if model_filter is not None and not model_filter(r):
            continue
        if not clusters:
            clusters.append([s_dt, e_dt, [r]])
        else:
            prev_s, prev_e, prev_list = clusters[-1]
            if (prev_e - s_dt).total_seconds() > 2.0:
                if e_dt > prev_e:
                    clusters[-1][1] = e_dt
                prev_list.append(r)
            else:
                clusters.append([s_dt, e_dt, [r]])

    active_val = 0.0
    cur_ep = None
    hw_val = None
    is_gemini = pool_key == "gemini_weekly"
    pool_name = "gemini" if is_gemini else "claude_gpt"
    pk_5h = "gemini_5h" if is_gemini else "claude_gpt_5h"

    for _c_s, _c_e, c_rows in clusters:
        clean_starts = []
        ends = []
        mid_reset = False
        false_reset = False
        c_est = 0.0
        latest_ep = cur_ep
        s5_clean, e5_clean, ep5_set = [], [], set()

        for r in c_rows:
            r_est = row_pool_theoretical_weekly(
                r, weekly_rates, pool_name, rate_preset=rate_preset, rate_schedules=rate_schedules
            )
            if r_est is not None:
                c_est += r_est

            pw = (r.get("pools") or {}).get(pool_key) or {}
            p5 = (r.get("pools") or {}).get(pk_5h) or {}
            if pw.get("start") is not None and pw.get("end") is not None:
                s_val = float(pw["start"])
                e_val = float(pw["end"])
                row_ep = pw.get("_win_epoch", 0)
                if cur_ep is not None and row_ep != cur_ep and not pw.get("_mid_reset"):
                    hw_val = None
                latest_ep = row_ep
                if pw.get("_mid_reset"):
                    mid_reset = True
                elif pw.get("_false_reset"):
                    false_reset = True
                else:
                    clean_starts.append(s_val)
                ends.append(e_val)

            if (
                is_gemini
                and p5.get("start") is not None
                and p5.get("end") is not None
                and not p5.get("_mid_reset")
                and not p5.get("_false_reset")
                and not p5.get("_stale_start")
            ):
                ep5_set.add(p5.get("_win_epoch", 0))
                s5_clean.append(float(p5["start"]))
                e5_clean.append(float(p5["end"]))

        if not ends:
            continue

        max_end = max(ends)
        if mid_reset:
            active_val += max(0.0, max_end)
            hw_val = max_end
            cur_ep = latest_ep
            continue

        cur_ep = latest_ep
        raw_clean = 0.0
        used_stale_clamp = False
        if clean_starts:
            eff_s = min(clean_starts)
            if hw_val is not None and eff_s < hw_val:
                eff_s = hw_val
                used_stale_clamp = True
            raw_clean = max(0.0, max_end - eff_s)

        if false_reset:
            if is_gemini and len(ep5_set) == 1 and len(s5_clean) == len(c_rows):
                active_val += max(0.0, max(e5_clean) - min(s5_clean)) * five_h_to_weekly
            else:
                cap_from_prev = max(0.0, max_end - hw_val) if hw_val is not None else c_est
                active_val += max(raw_clean, min(cap_from_prev, c_est))
        else:
            if is_gemini and not used_stale_clamp and len(ep5_set) == 1 and len(s5_clean) == len(c_rows):
                d5_gw = max(0.0, max(e5_clean) - min(s5_clean)) * five_h_to_weekly
                if abs(d5_gw - raw_clean) <= 0.002:
                    raw_clean = d5_gw
            active_val += raw_clean

        hw_val = max(hw_val, max_end) if hw_val is not None else max_end

    return active_val, span_val


def summarize_period(
    rows,
    since_dt,
    weekly_rates,
    until_dt=None,
    five_h_to_weekly=FIVE_H_TO_WEEKLY,
    rate_preset="none",
    rate_schedules=None,
):
    turns = 0
    steps = 0
    gem_turns = 0
    gem_steps = 0
    cg_turns = 0
    cg_steps = 0
    long_gap_count = 0
    false_reset_count = 0
    in_tok = 0
    cr_tok = 0
    out_tok = 0
    gem_in_tok = 0
    gem_cr_tok = 0
    gem_out_tok = 0
    cg_in_tok = 0
    cg_cr_tok = 0
    cg_out_tok = 0
    local_est_gw = 0.0
    local_est_cw = 0.0
    has_fallback_est_gw = False
    has_fallback_est_cw = False
    valid_items = []

    for r in rows:
        end_dt = parse_local_naive(r.get("endIso"))
        start_dt = parse_local_naive(r.get("startIso") or r.get("endIso"))
        if not end_dt or not start_dt or end_dt < since_dt:
            continue
        if until_dt is not None and end_dt >= until_dt:
            continue

        if r.get("status") == "long_gap":
            long_gap_count += 1
            continue

        if r.get("_any_false_reset"):
            false_reset_count += 1

        parts = _effective_step_models(_row_pool_model_tokens(r))
        touches_gem = any(not is_third_party_model(m_i) for m_i in parts)
        touches_cg = any(is_third_party_model(m_i) for m_i in parts)

        turns += 1
        step_cnt = int(r.get("invocations", 1))
        steps += step_cnt
        if touches_gem:
            gem_turns += 1
        if touches_cg:
            cg_turns += 1

        by_m = _effective_step_models(split_turn_steps_by_model(r))
        if by_m:
            for m_i, tok_m in by_m.items():
                if is_third_party_model(m_i):
                    cg_steps += int(tok_m.get("count") or 0)
                    cg_in_tok += int(tok_m.get("input") or 0)
                    cg_cr_tok += int(tok_m.get("cacheRead") or 0)
                    cg_out_tok += int(tok_m.get("output") or 0)
                else:
                    gem_steps += int(tok_m.get("count") or 0)
                    gem_in_tok += int(tok_m.get("input") or 0)
                    gem_cr_tok += int(tok_m.get("cacheRead") or 0)
                    gem_out_tok += int(tok_m.get("output") or 0)
        else:
            tok_fb = r.get("tokens") or {}
            if touches_cg:
                cg_steps += step_cnt
                cg_in_tok += int(tok_fb.get("input") or 0)
                cg_cr_tok += int(tok_fb.get("cacheRead") or 0)
                cg_out_tok += int(tok_fb.get("output") or 0)
            else:
                gem_steps += step_cnt
                gem_in_tok += int(tok_fb.get("input") or 0)
                gem_cr_tok += int(tok_fb.get("cacheRead") or 0)
                gem_out_tok += int(tok_fb.get("output") or 0)

        tok = r.get("tokens") or {}
        in_tok += int(tok.get("input") or 0)
        cr_tok += int(tok.get("cacheRead") or 0)
        out_tok += int(tok.get("output") or 0)

        if touches_gem:
            g_est, g_fb = row_pool_theoretical_weekly_info(
                r, weekly_rates, "gemini", rate_preset=rate_preset, rate_schedules=rate_schedules
            )
            if g_est is not None:
                local_est_gw += g_est
                if g_fb:
                    has_fallback_est_gw = True
        if touches_cg:
            c_est, c_fb = row_pool_theoretical_weekly_info(
                r, weekly_rates, "claude_gpt", rate_preset=rate_preset, rate_schedules=rate_schedules
            )
            if c_est is not None:
                local_est_cw += c_est
                if c_fb:
                    has_fallback_est_cw = True

        valid_items.append((start_dt, end_dt, r))

    valid_items.sort(key=lambda x: (x[0], x[1]))

    active_gw, span_gw = _compute_pool_active_and_span(
        valid_items,
        "gemini_weekly",
        weekly_rates,
        model_filter=lambda r: row_touches_pool(r, "gemini"),
        five_h_to_weekly=five_h_to_weekly,
        rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )
    active_cw, span_cw = _compute_pool_active_and_span(
        valid_items,
        "claude_gpt_weekly",
        weekly_rates,
        model_filter=lambda r: row_touches_pool(r, "claude_gpt"),
        five_h_to_weekly=five_h_to_weekly,
        rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )

    return {
        "turns": turns,
        "steps": steps,
        "gem_turns": gem_turns,
        "gem_steps": gem_steps,
        "cg_turns": cg_turns,
        "cg_steps": cg_steps,
        "in_tok": in_tok,
        "cr_tok": cr_tok,
        "out_tok": out_tok,
        "gem_in_tok": gem_in_tok,
        "gem_cr_tok": gem_cr_tok,
        "gem_out_tok": gem_out_tok,
        "cg_in_tok": cg_in_tok,
        "cg_cr_tok": cg_cr_tok,
        "cg_out_tok": cg_out_tok,
        "local_est_gw": local_est_gw,
        "local_est_cw": local_est_cw,
        "has_fallback_est": has_fallback_est_gw,
        "has_fallback_est_gw": has_fallback_est_gw,
        "has_fallback_est_cw": has_fallback_est_cw,
        "active_gw": active_gw,
        "span_gw": span_gw,
        "active_cw": active_cw,
        "span_cw": span_cw,
        "long_gap_count": long_gap_count,
        "false_reset_count": false_reset_count,
    }


def print_model_table(rows, weekly_rates, model_samples, rate_preset="none", rate_schedules=None):
    app_ver_info = detect_antigravity_app_version()
    cur_ver = app_ver_info.get("version") or ""
    by_model = {}
    for r in rows:
        if r.get("status") == "long_gap":
            continue
        is_cur_ver = is_current_app_version_row(r, app_ver_info)
        r_ts = _turn_epoch(r) if rate_schedules else None
        hook_m = str(r.get("model") or "auto")
        by_m = split_turn_steps_by_model(r)
        if by_m:
            turn_target = hook_m if hook_m in by_m else sorted(by_m.keys())[0]
            for m_k, tok_m in by_m.items():
                gm = by_model.setdefault(
                    m_k,
                    {
                        "turns": 0, "steps": 0, "in": 0, "cr": 0, "out": 0,
                        "cur_in": 0, "cur_cr": 0, "compactions": 0, "est_gw": 0.0,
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
                gm["compactions"] += tok_m["compactions"]
                step_rate, _, _ = resolve_model_rate(
                    m_k, weekly_rates, rate_preset=rate_preset, at_ts=r_ts, rate_schedules=rate_schedules
                )
                if step_rate is not None:
                    gm["est_gw"] += eq_input_1m(tok_m, m_k) * step_rate
            continue

        g = by_model.setdefault(
            hook_m,
            {
                "turns": 0, "steps": 0, "in": 0, "cr": 0, "out": 0,
                "cur_in": 0, "cur_cr": 0, "compactions": 0, "est_gw": 0.0,
            },
        )
        g["turns"] += 1
        g["steps"] += int(r.get("invocations", 1))
        tok = r.get("tokens") or {}
        in_t = int(tok.get("input") or 0)
        cr_t = int(tok.get("cacheRead") or 0)
        g["in"] += in_t
        g["cr"] += cr_t
        g["out"] += int(tok.get("output") or 0)
        if is_cur_ver:
            g["cur_in"] += in_t
            g["cur_cr"] += cr_t
        g["compactions"] += int(tok.get("compactions") or 0)
        turn_rate, _, _ = resolve_model_rate(
            hook_m, weekly_rates, rate_preset=rate_preset, at_ts=r_ts, rate_schedules=rate_schedules
        )
        if turn_rate is not None:
            g["est_gw"] += eq_input_1m(tok, hook_m) * turn_rate

    if not by_model:
        return

    model_col_w = min(36, max(24, max(disp_width(m) for m in by_model.keys())))
    ver_note = f" | 缓存命中仅统计 v{cur_ver}" if cur_ver else ""
    print(f"\n=== 模型单价校准与累计消耗 (权重 In:Cache:Out = Gem 1:0.05:5 / 3P 1:0.04:4{ver_note}) ===")
    hdr = (
        f"{pad_r('模型', model_col_w)} | {pad_l('轮/步', 8)} | {pad_l('未缓存 In', 9)} | "
        f"{pad_l('缓存 Cache (命中率)', 19)} | {pad_l('输出 Out', 8)} | "
        f"{pad_l('单价 / 1M等效', 16)} | {pad_l('本机理论合计', 12)}"
    )
    print(hdr)
    print("-" * disp_width(hdr))

    tot_turns = 0
    tot_steps = 0
    tot_in = 0
    tot_cr = 0
    tot_out = 0
    tot_cur_in = 0
    tot_cur_cr = 0
    tot_gw = 0.0
    tot_cw = 0.0

    for m in sorted(by_model.keys()):
        g = by_model[m]
        tot_turns += g["turns"]
        tot_steps += g["steps"]
        tot_in += g["in"]
        tot_cr += g["cr"]
        tot_out += g["out"]
        tot_cur_in += g["cur_in"]
        tot_cur_cr += g["cur_cr"]

        tot_prompt = g["in"] + g["cr"]
        cur_prompt = g["cur_in"] + g["cur_cr"]
        if cur_prompt > 0:
            hit_pct = 100.0 * g["cur_cr"] / cur_prompt
            cache_str = f"{fmt_tok(g['cr'])} ({hit_pct:4.1f}%)"
        elif tot_prompt > 0:
            cache_str = f"{fmt_tok(g['cr'])} (  -  )"
        else:
            cache_str = "-"
        w_rate, is_est_fb, _src_m = resolve_model_rate(m, weekly_rates, rate_preset=rate_preset)
        n_clean = len(model_samples.get(m, []))
        shifted_info = (rate_schedules or {}).get(_src_m) if (not str(_src_m).startswith("preset:")) else None
        if w_rate is not None and str(_src_m).startswith("preset:"):
            rate_str = f"{w_rate:6.4f}%* (预设)"
        elif w_rate is not None and is_est_fb:
            rate_str = f"{w_rate:6.4f}%* (估)"
        elif w_rate is not None and shifted_info:
            rate_str = f"{w_rate:6.4f}%↑(原{shifted_info['prevRate']:.2f})"
        elif w_rate is not None:
            rate_str = f"{w_rate:6.4f}% (n={n_clean})"
        else:
            rate_str = "待采集"

        if w_rate is not None and (tot_prompt + g["out"]) > 0:
            m_gw = g["est_gw"]
            if is_third_party_model(m):
                tot_cw += m_gw
            else:
                tot_gw += m_gw
            est_gw = f"{m_gw:10.4f}%*" if is_est_fb else f"{m_gw:11.4f}%"
        else:
            est_gw = "-"

        ts_str = f"{g['turns']}/{g['steps']}"
        print(
            f"{pad_r(m[:model_col_w], model_col_w)} | {pad_l(ts_str, 8)} | {pad_l(fmt_tok(g['in']), 9)} | "
            f"{pad_l(cache_str, 19)} | {pad_l(fmt_tok(g['out']), 8)} | "
            f"{pad_l(rate_str, 16)} | {pad_l(est_gw, 12)}"
        )

    print("-" * disp_width(hdr))
    all_prompt = tot_in + tot_cr
    cur_all_prompt = tot_cur_in + tot_cur_cr
    if cur_all_prompt > 0:
        all_hit = 100.0 * tot_cur_cr / cur_all_prompt
        all_cache_str = f"{fmt_tok(tot_cr)} ({all_hit:4.1f}%)"
    elif all_prompt > 0:
        all_cache_str = f"{fmt_tok(tot_cr)} (  -  )"
    else:
        all_cache_str = "-"
    all_ts = f"{tot_turns}/{tot_steps}"
    if tot_cw > 1e-6:
        print(
            f"{pad_r('合计 (全部Token | Gemini池)', model_col_w)} | {pad_l(all_ts, 8)} | {pad_l(fmt_tok(tot_in), 9)} | "
            f"{pad_l(all_cache_str, 19)} | {pad_l(fmt_tok(tot_out), 8)} | "
            f"{pad_l('-', 16)} | {pad_l(f'{tot_gw:11.4f}%', 12)}"
        )
        print(
            f"{pad_r('  └─ Claude/GPT 池理论合计', model_col_w)} | {pad_l('-', 8)} | {pad_l('-', 9)} | "
            f"{pad_l('-', 19)} | {pad_l('-', 8)} | "
            f"{pad_l('-', 16)} | {pad_l(f'{tot_cw:11.4f}%', 12)}"
        )
    else:
        print(
            f"{pad_r('合计 (账本本机总计)', model_col_w)} | {pad_l(all_ts, 8)} | {pad_l(fmt_tok(tot_in), 9)} | "
            f"{pad_l(all_cache_str, 19)} | {pad_l(fmt_tok(tot_out), 8)} | "
            f"{pad_l('-', 16)} | {pad_l(f'{tot_gw:11.4f}%', 12)}"
        )


def _effective_row_model(r):
    by_m = _effective_step_models(split_turn_steps_by_model(r))
    if by_m and len(by_m) == 1:
        return next(iter(by_m.keys()))
    return str(r.get("model") or "auto")


def build_recent_display_items(rows, expand_subagents):
    """Collapse consecutive subagent waves within 60s into a single summary row."""
    items = []
    for idx, r in enumerate(rows):
        by_m = _effective_step_models(split_turn_steps_by_model(r))
        is_mixed = bool(by_m and len(by_m) >= 2)
        is_sub = (not is_mixed) and (r.get("terminationReason") == "TERMINAL_STEP_TYPE") and (r.get("status") == "ok")
        eff_model = _effective_row_model(r)
        s_ep = r.get("startTs") or parse_iso_epoch(r.get("startIso")) or 0.0
        e_ep = r.get("ts") or parse_iso_epoch(r.get("endIso")) or s_ep

        if (
            not expand_subagents
            and is_sub
            and items
            and items[-1]["is_wave_candidate"]
            and items[-1]["workspace"] == (r.get("workspace") or "-")
            and items[-1]["model"] == eff_model
            and (float(s_ep) - items[-1]["max_e_ep"]) <= 60.0
        ):
            grp = items[-1]
            grp["rows"].append((idx, r))
            grp["min_s_ep"] = min(grp["min_s_ep"], float(s_ep))
            grp["max_e_ep"] = max(grp["max_e_ep"], float(e_ep))
            grp["endIso"] = r.get("endIso") or grp["endIso"]
        else:
            items.append(
                {
                    "is_wave_candidate": is_sub,
                    "workspace": r.get("workspace") or "-",
                    "model": eff_model,
                    "min_s_ep": float(s_ep),
                    "max_e_ep": float(e_ep),
                    "endIso": r.get("endIso") or "",
                    "rows": [(idx, r)],
                }
            )
    return items


def compute_display_item_metrics(
    item, overlapping, weekly_rates, five_h_to_weekly=FIVE_H_TO_WEEKLY, rate_preset="none", rate_schedules=None
):
    """Compute display metrics (model label, tokens, theoretical %, measured %, status) for a group."""
    grp_rows = item["rows"]
    m_full = item["model"]
    m_base = short_model(m_full)
    if len(grp_rows) > 1:
        suffix = f" x{len(grp_rows)}"
        m_disp = m_base[: max(1, 18 - len(suffix))] + suffix
    else:
        m_disp = m_base[:18]

    steps = sum(int(r.get("invocations", 1)) for _, r in grp_rows)
    in_t = sum(int((r.get("tokens") or {}).get("input") or 0) for _, r in grp_rows)
    cr_t = sum(int((r.get("tokens") or {}).get("cacheRead") or 0) for _, r in grp_rows)
    out_t = sum(int((r.get("tokens") or {}).get("output") or 0) for _, r in grp_rows)
    billed = sum(int((r.get("tokens") or {}).get("billedSteps") or 0) for _, r in grp_rows)
    compactions = sum(int((r.get("tokens") or {}).get("compactions") or 0) for _, r in grp_rows)

    tok_str = f"{fmt_tok(in_t)}/{fmt_tok(cr_t)}/{fmt_tok(out_t)}" if billed > 0 else "-"
    est_val = None
    est_estimated = False
    if len(grp_rows) == 1:
        single_est, is_est_fb, _ = row_theoretical_weekly_info(
            grp_rows[0][1], weekly_rates, rate_preset=rate_preset, rate_schedules=rate_schedules
        )
        if billed > 0 and single_est is not None:
            est_val = single_est
            est_estimated = is_est_fb
            est_str = f"{single_est:8.4f}%*" if is_est_fb else f"{single_est:9.4f}%"
        else:
            est_str = "-"
    else:
        w_rate, is_est_fb, _ = resolve_model_rate(
            m_full,
            weekly_rates,
            rate_preset=rate_preset,
            at_ts=item.get("min_s_ep"),
            rate_schedules=rate_schedules,
        )
        eq_m = eq_input_1m({"input": in_t, "cacheRead": cr_t, "output": out_t}, m_full)
        if billed > 0 and w_rate is not None:
            est_val = eq_m * w_rate
            est_estimated = is_est_fb
            est_str = f"{est_val:8.4f}%*" if is_est_fb else f"{est_val:9.4f}%"
        else:
            est_str = "-"

    contaminated = False
    if len(grp_rows) == 1:
        abs_idx, r = grp_rows[0]
        by_m = _effective_step_models(split_turn_steps_by_model(r))
        st = r.get("status") or "ok"
        flags = []
        if by_m and len(by_m) == 1:
            m_disp = short_model(next(iter(by_m.keys())))[:18]
        elif by_m and len(by_m) >= 2:
            if set(by_m.keys()) == {"gemini-pro-orchestrator", "gemini-flash-worker-agy"}:
                m_disp = "pro+flash-worker"[:18]
                flags.append(f"含Pro规划({by_m['gemini-pro-orchestrator']['count']}步)")
            else:
                m_disp = "+".join(short_model(k)[:8] for k in sorted(by_m))[:18]
                flags.append(f"混合({len(by_m)}模型)")
        if st == "long_gap":
            obs_str = "  跨休眠  "
            flags.append("跨休眠剔除")
        elif st == "transcript_only":
            obs_str = " 仅Token  "
            flags.append("转录补录")
        else:
            obs_val, obs_kind = turn_measured_weekly_delta(r, five_h_to_weekly=five_h_to_weekly)
            if obs_kind == "false_reset":
                obs_str = " 水位回退 "
                flags.append("假重置已剔除")
            else:
                obs_str = f"{obs_val:9.4f}%"
                if obs_kind == "mid_reset":
                    flags.append("跨周重置")
                if abs_idx in overlapping:
                    flags.append("并发重叠")
                if (
                    obs_val is not None
                    and est_val is not None
                    and est_val > 0
                    and (obs_val - est_val) > max(0.25, est_val * 1.5)
                    and "并发重叠" not in flags
                    and "跨周重置" not in flags
                ):
                    flags.append("含并发/脉冲")
                    contaminated = True
        if compactions > 0:
            flags.append("含压缩")
        st_label = "+".join(flags) if flags else "正常"
    else:
        is_3p = is_third_party_model(m_full)
        pk5 = "claude_gpt_5h" if is_3p else "gemini_5h"
        pkw = "claude_gpt_weekly" if is_3p else "gemini_weekly"
        sw_vals, ew_vals, s5_vals, e5_vals, ep5_set = [], [], [], [], set()
        for _, r in grp_rows:
            pw = (r.get("pools") or {}).get(pkw) or {}
            p5 = (r.get("pools") or {}).get(pk5) or {}
            if pw.get("start") is not None and pw.get("end") is not None and not pw.get("_false_reset"):
                sw_vals.append(float(pw["start"]))
                ew_vals.append(float(pw["end"]))
            if (
                not is_3p
                and p5.get("start") is not None
                and p5.get("end") is not None
                and not p5.get("_false_reset")
                and not p5.get("_mid_reset")
            ):
                ep5_set.add(p5.get("_win_epoch", 0))
                s5_vals.append(float(p5["start"]))
                e5_vals.append(float(p5["end"]))

        wave_gw = max(0.0, max(ew_vals) - min(sw_vals)) if (sw_vals and ew_vals) else 0.0
        if not is_3p and len(ep5_set) == 1 and len(s5_vals) == len(grp_rows):
            wave_5h_gw = max(0.0, max(e5_vals) - min(s5_vals)) * five_h_to_weekly
            if abs(wave_5h_gw - wave_gw) <= 0.002:
                wave_gw = wave_5h_gw
        obs_str = f"{wave_gw:9.4f}%"
        flags = [f"子代理波次({len(grp_rows)})"]
        if est_val is not None and est_val > 0 and (wave_gw - est_val) > max(0.25, est_val * 1.5):
            flags.append("含并发/脉冲")
            contaminated = True
        if compactions > 0:
            flags.append("含压缩")
        st_label = "+".join(flags)

    return {
        "m_disp": m_disp,
        "steps": steps,
        "tok_str": tok_str,
        "est_str": est_str,
        "obs_str": obs_str,
        "st_label": st_label,
        "contaminated": contaminated,
        "est_estimated": est_estimated,
    }


def print_recent_table(
    rows,
    overlapping,
    weekly_rates,
    recent_n,
    expand_subagents,
    five_h_to_weekly=FIVE_H_TO_WEEKLY,
    rate_preset="none",
    rate_schedules=None,
):
    display_items = build_recent_display_items(rows, expand_subagents)
    shown = display_items[-recent_n:] if recent_n > 0 else []
    if not shown:
        return

    mode_note = "逐条展开" if expand_subagents else "子代理波次自动折叠"
    print(f"\n=== 最近 {len(shown)} 组对话明细（{mode_note}）===")
    r_hdr = (
        f"{pad_r('结束时间', 19)} | {pad_r('项目', 10)} | {pad_r('模型', 18)} | "
        f"{pad_l('步', 4)} | {pad_l('Token (In/Cache/Out)', 22)} | "
        f"{pad_l('本机理论', 10)} | {pad_l('对话实测', 10)} | 状态"
    )
    print(r_hdr)
    print("-" * disp_width(r_hdr))

    for item in shown:
        end_str = (item["endIso"] or "")[:19].replace("T", " ")
        ws = item["workspace"][:10]
        met = compute_display_item_metrics(
            item,
            overlapping,
            weekly_rates,
            five_h_to_weekly=five_h_to_weekly,
            rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )
        print(
            f"{pad_r(end_str, 19)} | {pad_r(ws, 10)} | {pad_r(met['m_disp'], 18)} | "
            f"{pad_l(met['steps'], 4)} | {pad_l(met['tok_str'], 22)} | "
            f"{pad_l(met['est_str'], 10)} | {pad_l(met['obs_str'], 10)} | {met['st_label']}"
        )


def print_step_details(rows, n_turns):
    target = rows[-n_turns:] if n_turns > 0 else []
    if not target:
        return
    print(f"\n=== 最近 {len(target)} 轮逐步骤 Token 明细 (--steps) ===")
    for r in target:
        end_str = (r.get("endIso") or "")[:19].replace("T", " ")
        ws = r.get("workspace") or "-"
        m = short_model(r.get("model"))
        tsteps = r.get("tokenSteps") or []
        print(f"[{end_str}] {ws} ({m}, conv={r.get('conversationId')}):")
        if not tsteps:
            print("  (暂无逐步骤 Token 明细，可运行 `agy-usage --backfill` 回填)")
            continue
        for s in tsteps:
            at_str = (s.get("at") or "")[11:19]
            stype = s.get("type") or "-"
            sm_str = f" [{short_model(s['model'])}]" if s.get("model") else ""
            print(
                f"  step #{s.get('step'):<4} {at_str:<8} {stype:<17} | "
                f"in={s.get('in', 0):>7,}  cache={s.get('cache', 0):>7,}  out={s.get('out', 0):>6,}{sm_str}"
            )


def detect_quota_week_start(rows, fallback_dt, monitor_rows=None, pool_key="gemini_weekly", clean_rows=None):
    mon_key = "gw" if pool_key == "gemini_weekly" else "cw"

    if clean_rows is None and monitor_rows:
        import agy_monitor

        clean_rows = agy_monitor.clean_monitor_timeline(monitor_rows)

    cand = None
    active_res_ep = None
    search_slice = []
    prev_win_last_dt = None
    if clean_rows:
        last_win_reset_idx = -1
        last_win_reset_dt = None
        for i, c in enumerate(clean_rows):
            if (c.get("window_resets") or {}).get(mon_key):
                last_win_reset_idx = i
                last_win_reset_dt = parse_local_naive(c.get("iso"))

        if last_win_reset_idx > 0:
            prev_win_last_dt = parse_local_naive(clean_rows[last_win_reset_idx - 1].get("iso"))
        search_slice = clean_rows[last_win_reset_idx:] if last_win_reset_idx >= 0 else clean_rows
        for c in reversed(search_slice):
            res_s = (c.get("resets") or {}).get(mon_key)
            reset_dt = parse_local_naive(res_s)
            if reset_dt is not None:
                cand = reset_dt - timedelta(days=7)
                active_res_ep = parse_iso_epoch(res_s)
                break

        if cand is None and last_win_reset_dt is not None:
            return last_win_reset_dt

    if cand is None:
        for r in reversed(rows or []):
            pw = (r.get("pools") or {}).get(pool_key) or {}
            res_s = pw.get("resetsAt")
            reset_dt = parse_local_naive(res_s)
            if reset_dt is not None:
                cand = reset_dt - timedelta(days=7)
                active_res_ep = parse_iso_epoch(res_s)
                break

    if cand is None:
        return fallback_dt

    # Guard against backend resetsAt clock lead/quantization (typically 5-60s):
    # if the earliest monitor tick or ledger turn carrying this weekly epoch starts
    # slightly before `resetsAt - 7d` (within 300s), pull the week start back so the
    # first spend of the new week is not clipped out.
    if active_res_ep is not None:
        anchor_cand = cand
        if search_slice:
            for i, c in enumerate(search_slice):
                r_ep = parse_iso_epoch((c.get("resets") or {}).get(mon_key))
                if r_ep is not None and abs(r_ep - active_res_ep) <= 120.0:
                    first_dt = parse_local_naive(c.get("iso"))
                    if first_dt is not None:
                        lead_sec = (anchor_cand - first_dt).total_seconds()
                        if 0.0 < lead_sec <= 300.0:
                            cand = min(cand, first_dt)
                            if i > 0 and float(search_slice[i - 1].get(mon_key) or 0.0) <= 1e-6:
                                prev_dt = parse_local_naive(search_slice[i - 1].get("iso"))
                                if prev_dt is not None:
                                    cand = min(cand, max(prev_dt, first_dt - timedelta(seconds=90)))
                    break
        for r in rows or []:
            pw = (r.get("pools") or {}).get(pool_key) or {}
            r_ep = parse_iso_epoch(pw.get("resetsAt"))
            if r_ep is not None and abs(r_ep - active_res_ep) <= 120.0:
                ref_iso = r.get("endIso") if (pw.get("reset") or pw.get("_mid_reset")) else (r.get("startIso") or r.get("endIso"))
                ref_dt = parse_local_naive(ref_iso)
                if ref_dt is not None:
                    lead_sec = (anchor_cand - ref_dt).total_seconds()
                    if 0.0 < lead_sec <= 300.0:
                        cand = min(cand, ref_dt)
        if prev_win_last_dt is not None:
            min_allowed = prev_win_last_dt + timedelta(seconds=1)
            if cand < min_allowed:
                cand = min_allowed
    return cand


def apply_local_token_correction(
    clean_rows,
    ledger_rows,
    weekly_rates,
    five_h_to_weekly=FIVE_H_TO_WEEKLY,
    rate_preset="none",
    rate_schedules=None,
):
    """
    Post-usage local-token correction over a denoised monitor timeline (`clean_rows`):
      - Rule B: Strips un-settled Gemini pre-reservations at the live tail using
        `inv = gw - ratio * g5` bounded below by `gw_before + local_tokens_since`
        (skipped automatically on weekly-only accounts without a 5h pool).
      - Rule A: When completed local turns show `localEst > monActive`, re-attributes
        preceding/interleaved `idle_on` pre-reservation spikes (`<= 600s` or inside the same
        un-settled `inv` plateau) back to `dgw_active`.
    Returns `(corrected_rows, {"tokenCorrectedGw": ..., "pendingPreReservationGw": ...})`.
    """
    if not clean_rows:
        return [], {"tokenCorrectedGw": 0.0, "pendingPreReservationGw": 0.0}

    ratio = float(five_h_to_weekly or FIVE_H_TO_WEEKLY)
    pre_unit = max(0.05, 1.0 - ratio)

    out = []
    for c in clean_rows:
        nc = dict(c)
        nc["pool_gaps"] = dict(c.get("pool_gaps") or {})
        nc["window_resets"] = dict(c.get("window_resets") or {})
        nc["reset_flags"] = dict(c.get("reset_flags") or {})
        dgw = float(nc.get("dgw") or 0.0)
        is_off = bool((nc["pool_gaps"].get("gw") or 0.0) > 300.0 and nc.get("idle"))
        nc["dgw_offline"] = dgw if (dgw > 0.0 and is_off) else 0.0
        nc["dgw_idle_on"] = dgw if (dgw > 0.0 and nc.get("idle") and not is_off) else 0.0
        nc["dgw_active"] = dgw if (dgw > 0.0 and not nc.get("idle")) else 0.0
        nc["token_corrected_gw"] = 0.0
        nc["pending_preres_gw"] = 0.0
        out.append(nc)

    def _recompute_dgw_from(start_idx):
        for k in range(start_idx, len(out)):
            ck = out[k]
            if k == 0:
                dg = 0.0
            elif ck["window_resets"].get("gw"):
                dg = round(max(0.0, float(ck.get("gw") or 0.0)), 6)
            else:
                dg = round(max(0.0, float(ck.get("gw") or 0.0) - float(out[k - 1].get("gw") or 0.0)), 6)
            ck["dgw"] = dg
            is_off_k = bool((ck["pool_gaps"].get("gw") or 0.0) > 300.0 and ck.get("idle"))
            ck["dgw_offline"] = dg if (dg > 0.0 and is_off_k) else 0.0
            ck["dgw_idle_on"] = dg if (dg > 0.0 and ck.get("idle") and not is_off_k) else 0.0
            ck["dgw_active"] = dg if (dg > 0.0 and not ck.get("idle")) else 0.0

    # --- Rule B: Live tail un-settled Gemini pre-reservation correction ---
    tail_ts = float(out[-1]["ts"])
    seg_start = len(out) - 1
    while seg_start > 0:
        wr = out[seg_start]["window_resets"]
        if wr.get("gw"):
            break
        if wr.get("g5"):
            gap = float(out[seg_start]["ts"]) - float(out[seg_start - 1]["ts"])
            if gap > 300.0 or (tail_ts - float(out[seg_start]["ts"])) > 6.0 * 3600.0:
                break
        seg_start -= 1
    seg = out[seg_start:]
    has_5h_pool = any(
        float(c.get("raw_g5") or 0.0) > 1e-6 or bool((c.get("resets") or {}).get("g5"))
        for c in seg
    )
    if len(seg) >= 2 and has_5h_pool and ratio < 0.90:
        invs = [float(seg[0]["raw_gw"]) - ratio * float(seg[0]["raw_g5"])]
        for k in range(1, len(seg)):
            dgw_k = float(seg[k]["raw_gw"]) - float(seg[k - 1]["raw_gw"])
            if seg[k]["window_resets"].get("g5"):
                dg5_post = float(seg[k]["raw_g5"])
                dinv_raw = dgw_k - ratio * dg5_post
                if dinv_raw < 0.0:
                    dinv_k = dinv_raw
                elif dg5_post >= 0.90 and dgw_k >= 0.70 and dinv_raw <= 2.5:
                    dinv_k = dinv_raw
                else:
                    dinv_k = 0.0
            else:
                dg5_k = float(seg[k]["raw_g5"]) - float(seg[k - 1]["raw_g5"])
                dinv_k = dgw_k - ratio * dg5_k
            invs.append(invs[-1] + dinv_k)
        inv_base = min(invs[:-1])
        ex_tail = invs[-1] - inv_base
        last_base = max(
            (k for k in range(len(seg) - 1) if (invs[k] - inv_base) <= 0.05),
            default=0,
        )
        if ex_tail >= 0.45:
            p_start_inv = None
            for k in range(1, len(seg)):
                if all((invs[m] - inv_base) >= 0.45 for m in range(k, len(seg))):
                    p_start_inv = k
                    break
            p_start_open = next(
                (k for k in range(last_base + 1, len(seg)) if float(seg[k].get("unmatched_preres_open_gw") or 0.0) > 0.05),
                None,
            )
            cands_p = [k for k in (p_start_inv, p_start_open) if k is not None]
            p_start = min(cands_p) if cands_p else None
            if p_start is not None:
                open_sum = sum(
                    float(c.get("unmatched_preres_open_gw") or 0.0)
                    for c in seg[p_start:]
                )
                ref_sum = sum(
                    float(c.get("unmatched_preres_refund_gw") or 0.0)
                    for c in seg[p_start:]
                )
                net_open_pre_w = max(0.0, open_sum - ref_sum)
                if abs((ex_tail / ratio) - round(ex_tail / ratio)) <= 0.14:
                    ex_max = max(invs[p_start:]) - inv_base
                    q_cap = max(1, int(round(ex_tail + 0.50)))
                    q_legacy = float(max(1, min(q_cap, int(round(ex_max / pre_unit)))))
                else:
                    q_legacy = 0.0
                pre_strip = (
                    max(q_legacy, net_open_pre_w)
                    if (q_legacy > 0.0 or net_open_pre_w > 0.45)
                    else 0.0
                )
                gw_before = float(seg[p_start - 1]["gw"])
                t_pre = float(seg[p_start - 1]["ts"])
                if (
                    q_legacy > 0.0
                    and net_open_pre_w > 0.45
                    and float(seg[-1]["gw"]) - q_legacy < gw_before - 0.05
                    and float(seg[-1]["gw"]) - net_open_pre_w >= gw_before - 0.05
                ):
                    pre_strip = net_open_pre_w
                    q_legacy = 0.0
                if (
                    pre_strip > 0.05
                    and float(seg[-1]["gw"]) > gw_before + 0.05
                    and (
                        q_legacy <= 0.0
                        or (
                            float(seg[-1]["raw_gw"]) >= q_legacy - 0.02
                            and float(seg[-1]["gw"]) - q_legacy >= gw_before - 0.05
                        )
                    )
                ):
                    local_since = sum(
                        float(
                            row_pool_theoretical_weekly(
                                r, weekly_rates, "gemini", rate_preset=rate_preset, rate_schedules=rate_schedules
                            )
                            or 0.0
                        )
                        for r in (ledger_rows or [])
                        if r.get("status") != "long_gap"
                        and row_touches_pool(r, "gemini")
                        and float(r.get("ts") or parse_iso_epoch(r.get("endIso")) or 0.0) > t_pre
                    )
                    stripped_tail = max(gw_before, float(seg[-1]["gw"]) - pre_strip)
                    tail_corrected = min(
                        float(seg[-1]["gw"]),
                        max(gw_before + local_since, stripped_tail),
                    )
                    prev_c = gw_before
                    cum_open = 0.0
                    cum_ref = 0.0
                    for k in range(p_start, len(seg)):
                        if open_sum > 0.05:
                            cum_open += float(seg[k].get("unmatched_preres_open_gw") or 0.0)
                            cum_ref += float(seg[k].get("unmatched_preres_refund_gw") or 0.0)
                            strip_k = min(pre_strip, max(0.0, cum_open - cum_ref))
                            if k == len(seg) - 1 and strip_k == 0.0:
                                strip_k = pre_strip
                        else:
                            strip_k = pre_strip
                        stripped_k = max(gw_before, float(seg[k]["gw"]) - strip_k)
                        if k == len(seg) - 1:
                            cv = tail_corrected
                        else:
                            cv = max(prev_c, min(stripped_k, tail_corrected))
                        pending = max(0.0, float(seg[k]["gw"]) - cv)
                        seg[k]["pending_preres_gw"] = round(pending, 4)
                        seg[k]["gw"] = round(cv, 6)
                        prev_c = cv
                    _recompute_dgw_from(seg_start + p_start)
        elif 0.08 <= ex_tail < 0.45:
            p_start = None
            for k in range(1, len(seg)):
                if all((invs[m] - inv_base) >= 0.08 for m in range(k, len(seg))):
                    p_start = k
                    break
            if p_start is not None:
                open_sum = sum(
                    float(c.get("unmatched_preres_open_gw") or 0.0)
                    for c in seg[p_start:]
                )
                ref_sum = sum(
                    float(c.get("unmatched_preres_refund_gw") or 0.0)
                    for c in seg[p_start:]
                )
                net_open_pre_w = max(0.0, open_sum - ref_sum)
                gw_before = float(seg[p_start - 1]["gw"])
                t_pre = float(seg[p_start - 1]["ts"])
                local_since = sum(
                    float(
                        row_pool_theoretical_weekly(
                            r, weekly_rates, "gemini", rate_preset=rate_preset, rate_schedules=rate_schedules
                        )
                        or 0.0
                    )
                    for r in (ledger_rows or [])
                    if r.get("status") != "long_gap"
                    and row_touches_pool(r, "gemini")
                    and float(r.get("ts") or parse_iso_epoch(r.get("endIso")) or 0.0) > t_pre
                )
                if (
                    local_since > 0.005
                    and (int(seg[-1].get("localActive") or 0) == 0 or local_since > 0.01)
                    and float(seg[-1]["gw"]) > gw_before + local_since + 0.05
                ):
                    max_pre = max(min(0.95, ex_tail / pre_unit), net_open_pre_w)
                    stripped_tail = max(gw_before, float(seg[-1]["gw"]) - max_pre)
                    tail_corrected = min(
                        float(seg[-1]["gw"]),
                        max(gw_before + local_since, stripped_tail),
                    )
                    if tail_corrected < float(seg[-1]["gw"]) - 0.01:
                        prev_c = gw_before
                        cum_open = 0.0
                        cum_ref = 0.0
                        for k in range(p_start, len(seg)):
                            if open_sum > 0.05:
                                cum_open += float(seg[k].get("unmatched_preres_open_gw") or 0.0)
                                cum_ref += float(seg[k].get("unmatched_preres_refund_gw") or 0.0)
                                strip_k = min(max_pre, max(0.0, cum_open - cum_ref))
                                if k == len(seg) - 1 and strip_k == 0.0:
                                    strip_k = max_pre
                                target_k = min(
                                    tail_corrected,
                                    max(gw_before, float(seg[k]["gw"]) - strip_k),
                                )
                            else:
                                target_k = min(float(seg[k]["gw"]), tail_corrected)
                            if k == len(seg) - 1:
                                cv = tail_corrected
                            else:
                                cv = max(prev_c, target_k)
                            seg[k]["pending_preres_gw"] = round(max(0.0, float(seg[k]["gw"]) - cv), 4)
                            seg[k]["gw"] = round(cv, 6)
                            prev_c = cv
                        _recompute_dgw_from(seg_start + p_start)

    # --- Rule A: Post-session local-token deficit attribution correction ---
    preres_spans = []
    segs_bounds = []
    s0 = 0
    for i in range(1, len(out)):
        wr = out[i]["window_resets"]
        if wr.get("g5") or wr.get("gw"):
            segs_bounds.append((s0, i))
            s0 = i
    segs_bounds.append((s0, len(out)))

    for a, b in segs_bounds:
        if (b - a) < 3:
            continue
        invs = [float(out[k]["raw_gw"]) - ratio * float(out[k]["raw_g5"]) for k in range(a, b)]
        inv_smin = [0.0] * len(invs)
        m_val = invs[-1]
        for k in range(len(invs) - 1, -1, -1):
            if invs[k] < m_val:
                m_val = invs[k]
            inv_smin[k] = m_val
        span_start = None
        for k, ex in enumerate(invs[m] - inv_smin[m] for m in range(len(invs))):
            if ex > 0.20:
                if span_start is None:
                    span_start = float(out[a + k]["ts"])
            else:
                if span_start is not None:
                    preres_spans.append((span_start, float(out[a + k]["ts"])))
                    span_start = None
        if span_start is not None:
            preres_spans.append((span_start, float(out[b - 1]["ts"])))

    def _span_of(ts_val):
        for si, (sa, sb) in enumerate(preres_spans):
            if sa <= ts_val <= sb:
                return si
        return None

    gem_turns = []
    for r in ledger_rows or []:
        if r.get("status") == "long_gap" or not row_touches_pool(r, "gemini"):
            continue
        s_ep = float(r.get("startTs") or parse_iso_epoch(r.get("startIso")) or 0.0)
        e_ep = float(r.get("ts") or parse_iso_epoch(r.get("endIso")) or s_ep)
        est = row_pool_theoretical_weekly(
            r, weekly_rates, "gemini", rate_preset=rate_preset, rate_schedules=rate_schedules
        )
        if e_ep > 0.0 and est is not None and est > 0.0:
            gem_turns.append((s_ep, e_ep, float(est)))
    gem_turns.sort()

    sessions = []
    for s_ep, e_ep, est in gem_turns:
        if not sessions:
            sessions.append({"start": s_ep, "end": e_ep, "local": est})
            continue
        sp_prev = _span_of(sessions[-1]["end"])
        sp_cur = _span_of(s_ep)
        same_span = (sp_prev is not None and sp_prev == sp_cur)
        if (s_ep - sessions[-1]["end"]) <= 1200.0 or same_span:
            sessions[-1]["end"] = max(sessions[-1]["end"], e_ep)
            sessions[-1]["local"] += est
        else:
            sessions.append({"start": s_ep, "end": e_ep, "local": est})

    for sess in sessions:
        mon_act = sum(
            c["dgw_active"]
            for c in out
            if (sess["start"] - 60.0) <= c["ts"] <= (sess["end"] + 180.0)
        )
        deficit = sess["local"] - mon_act
        if deficit <= 0.005:
            continue
        sp_sess = _span_of(sess["start"])
        span_a = preres_spans[sp_sess][0] if sp_sess is not None else None

        cands = []
        for idx, c in enumerate(out):
            if c["dgw_idle_on"] <= 1e-4:
                continue
            dt_before = sess["start"] - c["ts"]
            in_pre = 0.0 <= dt_before <= 600.0
            in_mid = sess["start"] < c["ts"] <= (sess["end"] + 60.0)
            is_1to1 = (
                0.95 <= c["dgw_idle_on"] <= 1.08
                and 0.95 <= float(c.get("dg5") or 0.0) <= 1.08
            )
            is_partial_preres = (
                float(c.get("dg5") or 0.0) >= 0.90
                and c["dgw_idle_on"] >= 0.10
                and (c["dgw_idle_on"] - ratio * float(c.get("dg5") or 0.0)) > 0.01
            )
            in_span_open = bool(
                span_a is not None
                and span_a <= c["ts"] <= sess["start"]
                and (is_1to1 or is_partial_preres)
            )
            in_paired_pre = bool(
                0.0 <= dt_before <= 1800.0
                and (
                    c.get("preres_paired")
                    or abs(float(c["raw_gw"]) - float(c["gw"])) > 0.02
                )
            )
            if not (in_pre or in_mid or in_span_open or in_paired_pre):
                continue
            is_preres_or_clamped = (
                is_1to1
                or is_partial_preres
                or bool(c.get("preres_paired"))
                or abs(float(c["raw_gw"]) - float(c["gw"])) > 0.02
            )
            cands.append((0 if is_preres_or_clamped else 1, abs(dt_before), idx))

        cands.sort()
        for _, _, idx in cands:
            if deficit <= 1e-4:
                break
            c = out[idx]
            shift = min(deficit, c["dgw_idle_on"])
            c["dgw_idle_on"] = round(max(0.0, c["dgw_idle_on"] - shift), 6)
            c["dgw_active"] = round(c["dgw_active"] + shift, 6)
            c["token_corrected_gw"] = round(c["token_corrected_gw"] + shift, 6)
            deficit -= shift

    sum_corr = sum(c["token_corrected_gw"] for c in out)
    tail_pending = float(out[-1]["pending_preres_gw"]) if out else 0.0
    return out, {
        "tokenCorrectedGw": round(sum_corr, 4),
        "pendingPreReservationGw": round(tail_pending, 4),
    }


def reconcile_shared_pools(
    ledger_rows,
    monitor_rows,
    weekly_rates,
    since_dt,
    until_dt=None,
    live_snap=None,
    mon_summary=None,
    five_h_to_weekly=None,
    rate_preset="none",
    rate_schedules=None,
):
    """Compute closed-loop shared-pool reconciliation (`localEst` vs `external/groupmates`)."""
    import agy_monitor

    if five_h_to_weekly is None:
        gem_ratio, _, _ = estimate_five_h_ratio(ledger_rows or [], monitor_rows=monitor_rows, pool="gemini")
        five_h_to_weekly = 1.0 / gem_ratio

    s_ts = since_dt.timestamp()
    u_ts = until_dt.timestamp() if until_dt is not None else None
    if mon_summary is None:
        if monitor_rows:
            clean_all = agy_monitor.clean_monitor_timeline(
                monitor_rows, five_h_to_weekly=five_h_to_weekly
            )
            corrected_all, _corr_meta = apply_local_token_correction(
                clean_all,
                ledger_rows or [],
                weekly_rates or {},
                five_h_to_weekly=five_h_to_weekly,
                rate_preset=rate_preset,
                rate_schedules=rate_schedules,
            )
            mon_summary = agy_monitor.summarize_clean_rows(
                monitor_rows,
                corrected_all,
                since_ts=s_ts,
                until_ts=u_ts,
            )
        else:
            mon_summary = agy_monitor.summarize_monitor_rows(
                [],
                all_rows=[],
                since_ts=s_ts,
                until_ts=u_ts,
                five_h_to_weekly=five_h_to_weekly,
            )

    clean_list = mon_summary.get("clean_rows") or []
    has_mon = len(clean_list) > 0
    eff_since_dt = since_dt
    coverage_partial = False
    if until_dt is None and has_mon:
        ts_vals = [float(c["ts"]) for c in clean_list if c.get("ts") is not None]
        if ts_vals:
            first_mon_ts = min(ts_vals)
            if first_mon_ts > (s_ts + 300.0):
                import agy_monitor

                global_ts = [
                    float(agy_monitor._row_ts(r))
                    for r in (monitor_rows or [])
                    if isinstance(r, dict) and r.get("ok") and agy_monitor.is_valid_ok_record(r)
                ]
                global_first_mon_ts = min(global_ts) if global_ts else None
                if global_first_mon_ts is None or first_mon_ts <= (global_first_mon_ts + 1.0):
                    eff_since_dt = datetime.fromtimestamp(first_mon_ts)
                    coverage_partial = True

    period_sum = summarize_period(
        ledger_rows or [],
        eff_since_dt,
        weekly_rates,
        until_dt=until_dt,
        five_h_to_weekly=five_h_to_weekly,
        rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )
    live_pools = (live_snap or {}).get("pools") or {}

    def _build_one(mon_key, live_key, local_est, span_fallback):
        mon_total = float(mon_summary["pool_up"].get(mon_key) or 0.0)
        if has_mon:
            pool_total = mon_total
        else:
            live_used = (live_pools.get(live_key) or {}).get("usedPercent")
            if until_dt is None and live_used is not None:
                pool_total = float(live_used)
            else:
                pool_total = float(span_fallback or 0.0)

        mon_active = float(mon_summary.get(f"active_{mon_key}_up") or 0.0)
        mon_idle_on = float(mon_summary.get(f"online_idle_{mon_key}_up") or 0.0)
        mon_offline = float(mon_summary.get(f"offline_{mon_key}_up") or 0.0)

        ext_total = max(0.0, pool_total - local_est)
        ext_offline = min(ext_total, mon_offline)
        rem_ext = max(0.0, ext_total - ext_offline)
        ext_idle_on = min(rem_ext, mon_idle_on)
        ext_concurrent = max(0.0, rem_ext - ext_idle_on)

        denom = pool_total if pool_total > 1e-6 else local_est
        local_share = (100.0 * min(local_est, denom) / denom) if denom > 1e-6 else 0.0
        ext_share = (100.0 * ext_total / denom) if denom > 1e-6 else 0.0

        res = {
            "poolTotal": round(pool_total, 4),
            "localEst": round(local_est, 4),
            "monActive": round(mon_active, 4),
            "monIdleOnline": round(ext_idle_on, 4),
            "monOffline": round(ext_offline, 4),
            "externalConcurrent": round(ext_concurrent, 4),
            "externalTotal": round(ext_total, 4),
            "localSharePct": round(local_share, 1),
            "externalSharePct": round(ext_share, 1),
            "startClean": round(float((mon_summary.get("start_clean") or {}).get(mon_key) or 0.0), 4),
            "endClean": round(float((mon_summary.get("end_clean") or {}).get(mon_key) or 0.0), 4),
        }
        if mon_key == "gw":
            res["tokenCorrectedGw"] = round(float(mon_summary.get("token_corrected_gw") or 0.0), 4)
            res["pendingPreReservation"] = round(float(mon_summary.get("pending_preres_gw") or 0.0), 4)
        return res

    return {
        "sinceIso": since_dt.strftime("%Y-%m-%d %H:%M"),
        "coveragePartial": coverage_partial,
        "coverageSinceIso": eff_since_dt.strftime("%Y-%m-%d %H:%M"),
        "hasMonitor": has_mon,
        "hasFallbackEst": bool(period_sum.get("has_fallback_est_gw", period_sum["has_fallback_est"])),
        "hasFallbackEstGw": bool(period_sum.get("has_fallback_est_gw", period_sum["has_fallback_est"])),
        "hasFallbackEstCw": bool(period_sum.get("has_fallback_est_cw", False)),
        "period": period_sum,
        "gemini": _build_one("gw", "gemini_weekly", period_sum["local_est_gw"], period_sum["span_gw"]),
        "claude_gpt": _build_one("cw", "claude_gpt_weekly", period_sum["local_est_cw"], period_sum["span_cw"]),
    }


def print_shared_pool_reconciliation(rec_gem, rec_cg, live_info=None):
    print("\n=== 共享池周对账（已去噪: 本机 vs 外部/群友）===")
    hdr = (
        f"{pad_r('共享池 (周周期)', 18)} | {pad_l('全池总耗', 10)} | "
        f"{pad_l('本机估算', 10)} | {pad_l('外部/群友', 10)} | "
        f"{pad_l('静置 / 离线 / 并发', 26)} | {pad_l('外部占比', 8)}"
    )
    print(hdr)
    print("-" * disp_width(hdr))
    for label, d, fb in (
        ("Gemini 周", rec_gem["gemini"], rec_gem.get("hasFallbackEstGw", rec_gem["hasFallbackEst"])),
        ("Claude/GPT 周", rec_cg["claude_gpt"], rec_cg.get("hasFallbackEstCw", False)),
    ):
        est_s = f"{d['localEst']:8.4f}%*" if fb else f"{d['localEst']:9.4f}%"
        tot_s = f"{d['poolTotal']:.4f}%"
        ext_s = f"{d['externalTotal']:.4f}%"
        share_s = f"{d['externalSharePct']:.1f}%"
        bd = f"{d['monIdleOnline']:.2f}% / {d['monOffline']:.2f}% / {d['externalConcurrent']:.2f}%"
        print(
            f"{pad_r(label, 18)} | {pad_l(tot_s, 10)} | "
            f"{pad_l(est_s, 10)} | {pad_l(ext_s, 10)} | "
            f"{pad_l(bd, 26)} | {pad_l(share_s, 8)}"
        )
    gem = rec_gem.get("gemini") or {}
    notes = []
    if float(gem.get("tokenCorrectedGw") or 0.0) > 0.01:
        notes.append(f"已按本机 Token 修正预扣错位 {gem['tokenCorrectedGw']:.2f}%")
    if float(gem.get("pendingPreReservation") or 0.0) > 0.05:
        notes.append(f"当前尾部含未结算预扣约 {gem['pendingPreReservation']:.2f}%（已按 Token 暂扣除）")
    if rec_gem.get("coveragePartial") and rec_gem.get("coverageSinceIso"):
        notes.append(f"Gemini 监控覆盖自 {rec_gem['coverageSinceIso']} 起，共享池分账已按同区间对齐")
    if (
        rec_cg is not rec_gem
        and rec_cg.get("coveragePartial")
        and rec_cg.get("coverageSinceIso")
    ):
        notes.append(f"Claude/GPT 监控覆盖自 {rec_cg['coverageSinceIso']} 起，共享池分账已按同区间对齐")
    if live_info and live_info.get("steps", 0) > 0:
        live_parts = []
        if float(live_info.get("estGw") or 0.0) > 0.0:
            live_parts.append(f"Gem -{live_info['estGw']:.4f}%")
        if float(live_info.get("estCw") or 0.0) > 0.0:
            live_parts.append(f"C/G -{live_info['estCw']:.4f}%")
        if live_parts:
            notes.append(
                f"含进行中/待入账并发会话 {' / '.join(live_parts)}（{live_info['steps']} 步，已实时归入本机）"
            )
    if notes:
        print("* 对账修正：" + "；".join(notes) + "。")


def repair_ledger_mojibake(ledger_path=LEDGER_PATH):
    """
    Losslessly repair UTF-8-as-GBK mojibake in `workspace` / `workspacePath` fields
    inside `ledger.jsonl`, creating a timestamped backup before atomic rewrite.
    """
    if not ledger_path or not os.path.isfile(ledger_path):
        return {"updatedRows": 0, "backupPath": None, "changes": {}}

    changes = {}
    new_lines = []
    updated_rows = 0

    with file_lock(ledger_path + ".lock", timeout_sec=10.0):
        with open(ledger_path, "r", encoding="utf-8", errors="replace") as f:
            raw_lines = f.readlines()

        for raw in raw_lines:
            stripped = raw.rstrip("\r\n")
            if not stripped.strip():
                new_lines.append(stripped)
                continue
            try:
                obj = json.loads(stripped)
            except Exception:
                new_lines.append(stripped)
                continue
            if not isinstance(obj, dict):
                new_lines.append(stripped)
                continue

            row_changed = False
            for field in ("workspace", "workspacePath"):
                val = obj.get(field)
                if isinstance(val, str) and val and val != "-":
                    fixed = repair_mojibake_text(val)
                    if fixed != val:
                        obj[field] = fixed
                        changes[(val, fixed)] = changes.get((val, fixed), 0) + 1
                        row_changed = True
            if row_changed:
                updated_rows += 1
                new_lines.append(json.dumps(obj, ensure_ascii=False))
            else:
                new_lines.append(stripped)

        if updated_rows == 0:
            return {"updatedRows": 0, "backupPath": None, "changes": {}}

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = f"{ledger_path}.bak.{stamp}"
        seq = 1
        while os.path.exists(backup_path):
            backup_path = f"{ledger_path}.bak.{stamp}.{seq}"
            seq += 1
        shutil.copy2(ledger_path, backup_path)
        atomic_write_text(ledger_path, "\n".join(new_lines) + "\n")

    return {"updatedRows": updated_rows, "backupPath": backup_path, "changes": changes}


def _clip_cols(text, max_cols):
    """Clip a string so its East-Asian display width does not exceed `max_cols`."""
    s = str(text or "")
    if disp_width(s) <= max_cols:
        return s
    acc = []
    cur_w = 0
    for ch in s:
        w = 2 if disp_width(ch) >= 2 else 1
        if cur_w + w > max_cols - 3:
            break
        acc.append(ch)
        cur_w += w
    return "".join(acc) + "..."


def print_sessions_report(
    window="week",
    days=None,
    project="",
    top_n=20,
    group_orphans=True,
):
    import session_telemetry

    data = session_telemetry.build_sessions_overview(
        window=window,
        days=days,
        project=project,
        limit=top_n,
        group_orphans=group_orphans,
    )
    sum_d = data["summary"]
    cal = data["calibration"]
    rec = data["reconciliation"]

    safe_print(
        f"=== Antigravity 会话与子 Agent 精细透视 (窗口: {data['window']} | 起点: {data['windowSinceIso']}) ==="
    )
    uncal_note = (
        f" | 待校准Token: {fmt_tok(sum_d['uncalibratedTok'])}"
        if sum_d["uncalibratedTok"] > 0
        else ""
    )
    safe_print(
        f"活跃主会话: {sum_d['rootSessions']} | 子代理节点: {sum_d['subagentNodes']} | "
        f"总耗周池: -{sum_d['weeklyPct']:.4f}% (5h参考 -{sum_d['fiveHPct']:.2f}%) | "
        f"子代理占比: {sum_d['subagentSharePct']:.1f}% (-{sum_d['subagentWeeklyPct']:.4f}%){uncal_note}"
    )
    if rec.get("ledgerLocalEstGw") is not None:
        diff_val = float(rec.get("diffGw") or 0.0)
        sign = "+" if diff_val >= 0 else "-"
        safe_print(
            f"对账参考: 会话透视 Gemini -{rec['sessionsGemWeeklyPct']:.4f}% vs 主账本 localEst -{rec['ledgerLocalEstGw']:.4f}% "
            f"(差 {sign}{abs(diff_val):.4f}%, calibrated模型数={cal['calibratedModelCount']})"
        )

    projs = data.get("projects") or []
    if projs:
        safe_print("\n[按项目消耗分布]")
        p_hdr = f"{pad_r('项目', 18)} | {pad_l('会话/子', 9)} | {pad_l('步数', 6)} | {pad_l('总Token', 9)} | {pad_l('周耗额', 10)} | {pad_l('占比', 6)}"
        safe_print(p_hdr)
        safe_print("-" * disp_width(p_hdr))
        for p in projs[:12]:
            pname = "未绑定项目" if p["project"] == "outside-of-project" else p["project"]
            wk_s = f"-{p['weeklyPct']:.4f}%" if p["weeklyPct"] > 1e-6 else "-"
            sess_sub_s = f"{p['sessions']}/{p['subagents']}"
            share_s = f"{p['sharePct']:.1f}%"
            safe_print(
                f"{pad_r(_clip_cols(pname, 18), 18)} | {pad_l(sess_sub_s, 9)} | "
                f"{pad_l(p['steps'], 6)} | {pad_l(fmt_tok(p['totTok']), 9)} | "
                f"{pad_l(wk_s, 10)} | {pad_l(share_s, 6)}"
            )

    sessions = data.get("sessions") or []
    safe_print(f"\n[会话树排行 (展示 {len(sessions)} / {sum_d['matchedTrees']} 棵树)]")
    if not sessions:
        safe_print("当前筛选条件下暂无匹配的会话。")
        return

    s_hdr = (
        f"{pad_r('ID', 8)} | {pad_r('项目', 12)} | {pad_r('会话标题', 26)} | "
        f"{pad_l('子代理', 6)} | {pad_l('步数', 5)} | {pad_l('Token', 8)} | "
        f"{pad_l('树周耗', 9)} | {pad_l('子占比', 6)} | {'主模型'}"
    )
    safe_print(s_hdr)
    safe_print("-" * disp_width(s_hdr))
    for s in sessions:
        tm = s["tree"]
        pname = "未绑定" if s["projectName"] == "outside-of-project" else s["projectName"]
        wk_s = f"-{tm['weeklyPct']:.4f}%" if tm["weeklyPct"] > 1e-6 else ("待校准" if tm.get("uncalibratedTok") else "0.0000%")
        sub_c = tm.get("activeDescendantCount", tm.get("descendantCount", 0))
        sub_pct_s = f"{tm['subagentSharePct']:.1f}%" if sub_c > 0 else "-"
        safe_print(
            f"{pad_r(s['shortId'], 8)} | {pad_r(_clip_cols(pname, 12), 12)} | "
            f"{pad_r(_clip_cols(s['title'], 26), 26)} | {pad_l(sub_c, 6)} | "
            f"{pad_l(tm['steps'], 5)} | {pad_l(fmt_tok(tm['totTok']), 8)} | "
            f"{pad_l(wk_s, 9)} | {pad_l(sub_pct_s, 6)} | {short_model(s['mainModel'])}"
        )


def print_session_detail_report(target, window="all", days=None, group_orphans=True):
    import session_telemetry

    det = session_telemetry.build_session_detail(
        conv_id=target,
        window=window,
        days=days,
        top_steps=8,
        top_tools=10,
        group_orphans=group_orphans,
    )
    if not det.get("ok"):
        safe_print(f"未找到匹配会话: {target}")
        return

    meta = det["meta"]
    s = det["self"]
    t = det["tree"]
    ch = det["contextHealth"]
    pname = "未绑定项目" if meta["projectName"] == "outside-of-project" else meta["projectName"]
    safe_print(f"=== 会话精细剖析: {meta['title']} [{meta['shortId']}] ===")
    safe_print(
        f"项目: {pname} | 窗口: {det['window']} ({det['windowSinceIso']}) | "
        f"链接来源: {meta['linkSource']} | 最近活跃: {meta['lastIso']}"
    )
    safe_print(
        f"整树汇总: 周耗 -{t['weeklyPct']:.5f}% (5h参考 -{t['fiveHPct']:.3f}%) | "
        f"{t['steps']} 步 | {fmt_tok(t['totTok'])} Token | "
        f"自身 -{s['weeklyPct']:.5f}% + {t['activeDescendantCount']} 个子代理 -{t['subagentWeeklyPct']:.5f}% ({t['subagentSharePct']:.1f}%)"
    )
    hit_s = f"{ch['cacheHitPct']:.1f}%" if ch.get("cacheHitPct") is not None else "-"
    safe_print(
        f"上下文健康: 缓存命中 {hit_s} | 均Ctx {fmt_tok(ch['avgPromptTok'])} | 峰Ctx {fmt_tok(ch['maxPromptTok'])} | "
        f"压缩(CHECKPOINT) {ch['compactions']} 次 | 错误步 {ch['errorSteps']} 步"
    )

    models = det.get("models") or []
    if models:
        safe_print("\n[分模型拆解]")
        for m in models:
            m_hit = f"{m['cacheHitPct']:.1f}%" if m.get("cacheHitPct") is not None else "-"
            q_s = f"-{m['weeklyPct']:.5f}%" if m["rateQuality"] != "uncalibrated" else "待校准"
            safe_print(
                f"  - {pad_r(m['model'], 30)} | {pad_l(m['steps'], 4)}步 | "
                f"{pad_l(fmt_tok(m['totTok']), 8)} (In {fmt_tok(m['inTok'])}/C {fmt_tok(m['crTok'])}/Out {fmt_tok(m['outTok'])}) | "
                f"命中 {pad_l(m_hit, 6)} | {q_s} ({m['rateQuality']})"
            )

    tools = det.get("tools") or []
    if tools:
        safe_print("\n[Top 调用工具 (按所在推理步均摊)]")
        for tl in tools:
            safe_print(
                f"  - {pad_r(_clip_cols(tl['tool'], 28), 28)} | {pad_l(tl['calls'], 4)}次({tl['steps']}步) | "
                f"关联 {pad_l(fmt_tok(tl['attrTok']), 8)} | -{tl['attrWeeklyPct']:.5f}%"
            )

    steps = det.get("expensiveSteps") or []
    if steps:
        safe_print("\n[最烧钱单步 Top 8]")
        for sr in steps:
            flags = []
            if sr.get("isCheckpoint"):
                flags.append("CHECKPOINT")
            if sr.get("isError"):
                flags.append("ERROR")
            t_list = list(sr.get("tools") or []) + flags
            t_desc = ", ".join(t_list) if t_list else "-"
            q_s = f"-{sr['weeklyPct']:.5f}%" if sr["rateQuality"] != "uncalibrated" else "待校准"
            safe_print(
                f"  - #{sr['step']:<4} ({sr['nodeLabel']}, {sr['iso']}) | {short_model(sr['model'])} | "
                f"In {fmt_tok(sr['inTok'])}/C {fmt_tok(sr['crTok'])}/Out {fmt_tok(sr['outTok'])} | "
                f"{q_s} | [{t_desc}]"
            )

    children = det.get("children") or []
    if children:
        safe_print(f"\n[下属子代理 ({len(children)} 个直属节点)]")
        parent_wk = float(t["weeklyPct"] or 0.0)
        for ch_n in children[:25]:
            ct = ch_n["tree"]
            share = (100.0 * ct["weeklyPct"] / parent_wk) if parent_wk > 1e-9 else 0.0
            role = ch_n.get("agentName") or "child"
            tag = "[链]" if ch_n.get("linkSource") == "transcript" else ""
            safe_print(
                f"  ├─ [{ch_n['shortId']}] ({role}{tag}) {_clip_cols(ch_n['title'], 34)} | "
                f"{ct['steps']}步 | {fmt_tok(ct['totTok'])} | -{ct['weeklyPct']:.5f}% ({share:.1f}%)"
            )
        if len(children) > 25:
            safe_print(f"  └─ ... 还有 {len(children) - 25} 个子代理")


def print_footer_hint():
    print(
        "\nMore commands: `agy-usage --help`  "
        "(--live | --models | --sessions | --session ID | --steps N | --monitor)"
    )


def build_arg_parser():
    epilog_text = (
        "Examples:\n"
        "  agy-usage                     Show offline summary & calibrated model rates\n"
        "  agy-usage --live              Query live pool quota via LS RPC / Sidecar\n"
        "  agy-usage -n 25               Show recent 25 conversation groups\n"
        "  agy-usage --expand-subagents  Expand subagent waves instead of collapsing\n"
        "  agy-usage --steps 3           Show per-step tokens for the latest 3 turns\n"
        "  agy-usage --monitor           Show 1-minute monitor status & recent samples\n"
        "  agy-usage --monitor-changes   Show only monitor ticks with quota changes\n"
        "  agy-usage --monitor-watch     Follow monitor.jsonl live in terminal\n"
        "  agy-usage --on / --off        Toggle conversation hook tracking\n"
        "  agy-usage --preset ultra_5x   Set cold-start model rate preset (Ultra 5x/20x only)\n"
        "  agy-usage --backfill          Backfill missing tokens/step models from transcripts\n"
        "  agy-usage --repair-mojibake   Fix Windows GBK-decoded Chinese workspace names safely\n"
        "  agy-usage --sessions          Inspect per-session & subagent tree quota telemetry\n"
        "  agy-usage --session 0059ed5e  Inspect model/tool/step breakdown for one session\n"
    )
    parser = argparse.ArgumentParser(
        prog="agy-usage",
        description="Antigravity local quota reconciliation & token ledger analyzer",
        epilog=epilog_text,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    g_view = parser.add_argument_group("View Options")
    g_view.add_argument("-n", "--recent", type=int, default=12, metavar="N", help="Recent conversation groups (default 12)")
    g_view.add_argument("--expand-subagents", action="store_true", help="Expand consecutive subagent rows")
    g_view.add_argument("--live", action="store_true", help="Query live pool quota via LS RPC / Sidecar")
    g_view.add_argument("--models", action="store_true", help="Show summary and calibrated models only")
    g_view.add_argument("--steps", type=int, default=0, metavar="N", help="Show per-step tokens for latest N turns")

    g_mon = parser.add_argument_group("1-Minute Monitor (monitor.jsonl)")
    g_mon.add_argument("--monitor", action="store_true", help="Show monitor status and recent samples")
    g_mon.add_argument("--monitor-changes", action="store_true", help="Show only ticks with quota changes")
    g_mon.add_argument("--monitor-watch", action="store_true", help="Stream new monitor ticks in terminal")

    g_maint = parser.add_argument_group("Hook & Ledger Maintenance")
    g_maint.add_argument("--on", action="store_true", help="Enable conversation hook tracking")
    g_maint.add_argument("--off", action="store_true", help="Pause conversation hook tracking")
    g_maint.add_argument(
        "--preset",
        choices=VALID_RATE_PRESETS,
        default=None,
        help="Set cold-start model rate preset (Ultra 5x/20x only; not for Pro/Free)",
    )
    g_maint.add_argument("--status", action="store_true", help="Show hook status and storage paths")
    g_maint.add_argument("--backfill", action="store_true", help="Backfill missing tokens from local transcripts")
    g_maint.add_argument(
        "--repair-mojibake",
        action="store_true",
        help="Repair Windows GBK-decoded Chinese workspace names in ledger.jsonl (creates backup)",
    )

    g_sess = parser.add_argument_group("Session & Subagent Telemetry (Read-Only)")
    g_sess.add_argument("--sessions", action="store_true", help="Show fine-grained session & subagent tree overview")
    g_sess.add_argument("--session", type=str, default=None, metavar="ID_OR_TITLE", help="Inspect one session/subagent tree in detail")
    g_sess.add_argument("--window", choices=("today", "24h", "week", "7d", "all"), default=None, help="Session telemetry time window")
    g_sess.add_argument("--days", type=int, default=None, metavar="N", help="Look back N days for session telemetry (0 = all)")
    g_sess.add_argument("--project", type=str, default="", help="Filter sessions by project name")
    g_sess.add_argument("--top", type=int, default=20, metavar="N", help="Max sessions to display (default 20)")
    g_sess.add_argument("--show-orphans", action="store_true", help="List unparented background agents separately instead of grouping")
    return parser


def main():
    ensure_utf8_stdio()
    parser = build_arg_parser()
    args = parser.parse_args()

    if args.repair_mojibake:
        res = repair_ledger_mojibake()
        if res["updatedRows"] == 0:
            safe_print("账本中未检测到需要修复的中文乱码项目名。")
        else:
            safe_print(
                f"已无损修复 {res['updatedRows']} 条记录中的中文项目名乱码（原文件已备份至: {res['backupPath']}）。"
            )
            for (bad, good), cnt in sorted(res["changes"].items(), key=lambda kv: kv[1], reverse=True):
                safe_print(f"  - {bad} -> {good} ({cnt} 处)")
        return

    if args.session:
        eff_win = args.window if args.window is not None else ("all" if args.days is None else "7d")
        print_session_detail_report(
            args.session,
            window=eff_win,
            days=args.days,
            group_orphans=(not args.show_orphans),
        )
        return

    if args.sessions:
        eff_win = args.window or "week"
        print_sessions_report(
            window=eff_win,
            days=args.days,
            project=args.project,
            top_n=args.top,
            group_orphans=(not args.show_orphans),
        )
        return

    if args.monitor_watch or args.monitor or args.monitor_changes:
        import agy_monitor

        if args.monitor_watch:
            agy_monitor.watch_live()
            return
        rec_n = args.recent if ("-n" in sys.argv or "--recent" in sys.argv) else 20
        agy_monitor.print_status_and_log(recent_n=rec_n, changes_only=args.monitor_changes)
        print_footer_hint()
        return

    if args.on:
        set_hook_enabled(True)
        return
    if args.off:
        set_hook_enabled(False)
        return
    if args.preset is not None:
        chosen = set_rate_preset(args.preset)
        print(f"冷启动模型单价预设已更新: {chosen} ({CONFIG_PATH})")
        return
    if args.status:
        print(f"插件 Hook 当前状态: {'已启用 (ON)' if get_hook_enabled() else '已暂停 (OFF)'}")
        print(f"冷启动单价预设    : {get_rate_preset()}")
        print(f"Hook 配置文件位置 : {HOOKS_JSON_PATH}")
        print(f"偏好配置文件位置  : {CONFIG_PATH}")
        print(f"账本文件位置      : {LEDGER_PATH}")
        return
    if args.backfill:
        run_backfill()
        print()

    if args.live:
        print_live_quota()

    hook_on = get_hook_enabled()
    rate_preset = get_rate_preset()
    print(f"=== Antigravity 用量与 Token 账本 (默认口径: 周额度% | Hook: {'ON' if hook_on else 'OFF'}) ===")

    rows = load_entries()
    if not rows:
        print("暂无已记录的完整对话轮次（发送下一条消息并等待回复结束后即会自动入账）。")
        print(f"账本路径: {LEDGER_PATH}")
        print_footer_hint()
        return

    import agy_monitor

    monitor_rows = agy_monitor.load_monitor_rows()
    base_clean = agy_monitor.clean_monitor_timeline(monitor_rows) if monitor_rows else None
    annotate_pool_anomalies(rows)
    overlapping, all_clusters = build_overlap_clusters(rows)

    now = datetime.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    days7_start = now - timedelta(days=7)
    quota_wk_start = detect_quota_week_start(
        rows, days7_start, monitor_rows=monitor_rows, pool_key="gemini_weekly", clean_rows=base_clean
    )
    cg_wk_start = detect_quota_week_start(
        rows, days7_start, monitor_rows=monitor_rows, pool_key="claude_gpt_weekly", clean_rows=base_clean
    )
    live_cutoff = min(quota_wk_start, cg_wk_start).timestamp()
    live_rows = collect_live_unrecorded_turns(rows, live_cutoff)

    gem_ratio, gem_n, gem_cal = estimate_five_h_ratio(
        rows, monitor_rows=monitor_rows, pool="gemini", clean_rows=base_clean
    )
    five_h_to_w = 1.0 / gem_ratio
    weekly_rates, model_samples, rate_schedules = calibrate_weekly_model_rates(
        rows,
        overlapping,
        all_clusters,
        monitor_rows=monitor_rows,
        clean_rows=base_clean,
        gem_ratio=gem_ratio,
        return_schedules=True,
        extra_overlap_rows=live_rows,
    )

    if not args.live:
        print_last_snapshot_banner(rows)

    s_today = summarize_period(
        rows,
        today_start,
        weekly_rates,
        five_h_to_weekly=five_h_to_w,
        rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )
    s_gem_wk = summarize_period(
        rows,
        quota_wk_start,
        weekly_rates,
        five_h_to_weekly=five_h_to_w,
        rate_preset=rate_preset,
        rate_schedules=rate_schedules,
    )
    s_cg_wk = (
        s_gem_wk
        if cg_wk_start == quota_wk_start
        else summarize_period(
            rows,
            cg_wk_start,
            weekly_rates,
            five_h_to_weekly=five_h_to_w,
            rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )
    )

    hdr = (
        f"{pad_r('统计周期 (按池拆分)', 24)} | {pad_l('轮/步', 9)} | "
        f"{pad_l('本机 Token (In/Cache/Out)', 25)} | "
        f"{pad_l('本机理论', 10)} | {pad_l('对话实测', 10)} | {pad_l('全池总增', 10)}"
    )
    print("\n" + hdr)
    print("-" * disp_width(hdr))

    total_long_gaps = s_gem_wk["long_gap_count"]
    total_false_resets = s_gem_wk["false_reset_count"]
    has_fb_any = bool(
        s_today.get("has_fallback_est_gw")
        or s_today.get("has_fallback_est_cw")
        or s_gem_wk.get("has_fallback_est_gw")
        or s_cg_wk.get("has_fallback_est_cw")
    )

    summary_rows = [("今日 Gemini", s_today, "gemini")]
    if s_today["cg_turns"] > 0 or s_today["span_cw"] > 1e-6 or s_today["active_cw"] > 1e-6:
        summary_rows.append(("今日 Claude/GPT", s_today, "claude_gpt"))
    summary_rows.append(("当前周 Gemini", s_gem_wk, "gemini"))
    if s_cg_wk["cg_turns"] > 0 or s_cg_wk["span_cw"] > 1e-6 or s_cg_wk["active_cw"] > 1e-6:
        summary_rows.append(("当前周 Claude/GPT", s_cg_wk, "claude_gpt"))

    for label, s, pool_kind in summary_rows:
        if pool_kind == "claude_gpt":
            p_turns, p_steps = s["cg_turns"], s["cg_steps"]
            p_in, p_cr, p_out = s["cg_in_tok"], s["cg_cr_tok"], s["cg_out_tok"]
            p_est, p_fb = s["local_est_cw"], bool(s.get("has_fallback_est_cw"))
            p_act, p_spn = s["active_cw"], s["span_cw"]
        else:
            p_turns, p_steps = s["gem_turns"], s["gem_steps"]
            p_in, p_cr, p_out = s["gem_in_tok"], s["gem_cr_tok"], s["gem_out_tok"]
            p_est, p_fb = s["local_est_gw"], bool(s.get("has_fallback_est_gw"))
            p_act, p_spn = s["active_gw"], s["span_gw"]

        has_tok = (p_in + p_cr + p_out) > 0
        tok_str = f"{fmt_tok(p_in)}/{fmt_tok(p_cr)}/{fmt_tok(p_out)}" if has_tok else "-"
        if has_tok:
            est_str = f"{p_est:8.4f}%*" if p_fb else f"{p_est:9.4f}%"
        else:
            est_str = "-"
        ts_str = f"{p_turns}/{p_steps}"
        act_str = f"{p_act:9.4f}%"
        spn_str = f"{p_spn:9.4f}%"
        print(
            f"{pad_r(label, 24)} | {pad_l(ts_str, 9)} | "
            f"{pad_l(tok_str, 25)} | "
            f"{pad_l(est_str, 10)} | {pad_l(act_str, 10)} | {pad_l(spn_str, 10)}"
        )

    notes = []
    if rate_preset != "none":
        notes.append(f"冷启动单价预设: {rate_preset}（有本地实测时自动覆盖）")
    if gem_cal:
        notes.append(f"Gemini 5h:周 动态比例 {gem_ratio:.2f}:1 (n={gem_n})")
    if total_false_resets > 0:
        notes.append(f"{total_false_resets} 条服务端瞬时水位回退（假重置）已自动纠偏")
    if total_long_gaps > 0:
        notes.append(f"{total_long_gaps} 条跨休眠记录已自动剔除")
    if has_fb_any:
        notes.append("标 * 为同系列兜底或冷启动预设估算（待洁净样本校准）")
    if rate_schedules:
        shifted_notes = [
            f"{short_model(m)} {s['prevRate']:.2f}%->{s['newRate']:.2f}% ({s['shiftIso']})"
            for m, s in sorted(rate_schedules.items())
        ]
        notes.append("自动单价变点: " + ", ".join(shifted_notes))
    if notes:
        print("* 注：" + "；".join(notes) + "。")

    if monitor_rows:
        attr_rows = rows + live_rows
        live_est_gw = 0.0
        live_est_cw = 0.0
        live_steps = 0
        for lr in live_rows:
            live_steps += int((lr.get("tokens") or {}).get("billedSteps") or 0)
            est_g = row_pool_theoretical_weekly(
                lr, weekly_rates, "gemini", rate_preset=rate_preset, rate_schedules=rate_schedules
            )
            if est_g:
                live_est_gw += float(est_g)
            est_c = row_pool_theoretical_weekly(
                lr, weekly_rates, "claude_gpt", rate_preset=rate_preset, rate_schedules=rate_schedules
            )
            if est_c:
                live_est_cw += float(est_c)

        raw_clean = (
            base_clean
            if (base_clean is not None and abs(five_h_to_w - 0.25) < 1e-4)
            else agy_monitor.clean_monitor_timeline(monitor_rows, five_h_to_weekly=five_h_to_w)
        )
        corrected_all, _ = apply_local_token_correction(
            raw_clean,
            attr_rows,
            weekly_rates,
            five_h_to_weekly=five_h_to_w,
            rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )
        mon_sum_gem = agy_monitor.summarize_clean_rows(
            monitor_rows, corrected_all, since_ts=quota_wk_start.timestamp()
        )
        rec_gem = reconcile_shared_pools(
            attr_rows,
            monitor_rows,
            weekly_rates,
            quota_wk_start,
            mon_summary=mon_sum_gem,
            five_h_to_weekly=five_h_to_w,
            rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )
        if cg_wk_start == quota_wk_start:
            rec_cg = rec_gem
        else:
            mon_sum_cg = agy_monitor.summarize_clean_rows(
                monitor_rows, corrected_all, since_ts=cg_wk_start.timestamp()
            )
            rec_cg = reconcile_shared_pools(
                attr_rows,
                monitor_rows,
                weekly_rates,
                cg_wk_start,
                mon_summary=mon_sum_cg,
                five_h_to_weekly=five_h_to_w,
                rate_preset=rate_preset,
                rate_schedules=rate_schedules,
            )
        print_shared_pool_reconciliation(
            rec_gem,
            rec_cg,
            live_info={"steps": live_steps, "estGw": live_est_gw, "estCw": live_est_cw},
        )

    print_model_table(
        rows, weekly_rates, model_samples, rate_preset=rate_preset, rate_schedules=rate_schedules
    )

    if args.models and args.recent == 12 and "--recent" not in sys.argv and "-n" not in sys.argv:
        pass
    elif args.recent > 0:
        print_recent_table(
            rows,
            overlapping,
            weekly_rates,
            args.recent,
            args.expand_subagents,
            five_h_to_weekly=five_h_to_w,
            rate_preset=rate_preset,
            rate_schedules=rate_schedules,
        )

    if args.steps > 0:
        print_step_details(rows, args.steps)

    missing_tok = sum(1 for r in rows if is_missing_tokens_row(r))
    if missing_tok > 0:
        print(f"\n提示：账本中有 {missing_tok} 条旧记录尚未绑定本地 Token，可执行 `agy-usage --backfill` 回填。")

    print_footer_hint()


if __name__ == "__main__":
    main()

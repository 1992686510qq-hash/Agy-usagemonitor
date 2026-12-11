#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Read-only fine-grained session, subagent tree, model, tool, and step telemetry.
Strictly operates as a downstream read-only consumer of main monitor rates &
Antigravity local metadata/transcripts without modifying `monitor.jsonl` or `ledger.jsonl`.
Compatible with Python 3.9+ across macOS, Linux, and Windows (stdlib only).
"""

import contextlib
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlparse

import agy_monitor
import agy_usage
import common as _common
import paths as _paths
from common import atomic_write_text, parse_iso_epoch

_CACHE_WRITE_LOCK = threading.Lock()


@contextlib.contextmanager
def _fallback_file_lock(lock_path, timeout_sec=5.0):
    with _CACHE_WRITE_LOCK:
        yield


file_lock = getattr(_common, "file_lock", _fallback_file_lock)
repair_mojibake_text = getattr(_common, "repair_mojibake_text", lambda s: "" if s is None else str(s))

CACHE_VERSION = 2

_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)
_PBTXT_TITLE_RE = re.compile(r'title\s*:\s*"((?:\\.|[^"\\])*)"')
_PBTXT_ARCHIVED_RE = re.compile(r"\barchived\s*:\s*true\b", re.IGNORECASE)
_PBTXT_PINNED_RE = re.compile(r"\bpinned\s*:\s*true\b", re.IGNORECASE)
_USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)

_INTERESTING_LINE_MARKERS = (
    '"input_tokens"',
    '"cache_read_tokens"',
    '"output_tokens"',
    '"CHECKPOINT"',
    '"ERROR_MESSAGE"',
    '"USER_INPUT"',
    '"tool_calls"',
    "Created the following subagent",
    '"invoke_subagent"',
    '"run_workflow"',
    '"swarm"',
)

_MEM_CACHE_LOCK = threading.Lock()
_MEM_CACHE_STATE = {"path": None, "mtime_ns": None, "size": None, "data": None}
_DB_META_CACHE_LOCK = threading.Lock()
_DB_META_CACHE = {"key": None, "summaries": None, "parents": None}
_PROJ_CACHE_LOCK = threading.Lock()
_PROJ_CACHE = {"key": None, "data": None}
_ANN_CACHE_LOCK = threading.Lock()
_ANN_CACHE = {"key": None, "data": None}
_FOREST_CACHE_LOCK = threading.Lock()
_FOREST_CACHE = {}
FOREST_CACHE_TTL_SEC = 15.0
_FOREST_CACHE_MAX_ENTRIES = 8


def clear_caches():
    """Clear in-memory session telemetry disk-cache mirror, metadata & forest caches."""
    with _MEM_CACHE_LOCK:
        _MEM_CACHE_STATE["path"] = None
        _MEM_CACHE_STATE["mtime_ns"] = None
        _MEM_CACHE_STATE["size"] = None
        _MEM_CACHE_STATE["data"] = None
    with _DB_META_CACHE_LOCK:
        _DB_META_CACHE["key"] = None
        _DB_META_CACHE["summaries"] = None
        _DB_META_CACHE["parents"] = None
    with _PROJ_CACHE_LOCK:
        _PROJ_CACHE["key"] = None
        _PROJ_CACHE["data"] = None
    with _ANN_CACHE_LOCK:
        _ANN_CACHE["key"] = None
        _ANN_CACHE["data"] = None
    with _FOREST_CACHE_LOCK:
        _FOREST_CACHE.clear()


def _empty_cache():
    return {"version": CACHE_VERSION, "models": [""], "tools": [], "entries": {}}


def _decode_file_uri(uri):
    """Decode a file:/// URI to a normalized local filesystem path string."""
    if not uri or not isinstance(uri, str):
        return ""
    raw = uri.strip()
    if raw.startswith("file://"):
        parsed = urlparse(raw)
        path_part = unquote(parsed.path or "")
        if os.name == "nt" and len(path_part) >= 3 and path_part[0] == "/" and path_part[2] == ":":
            path_part = path_part[1:]
        elif len(path_part) >= 3 and path_part[0] == "/" and path_part[2] == ":" and path_part[1].isalpha():
            path_part = path_part[1:]
        return path_part.rstrip("/\\")
    return raw.rstrip("/\\")


def _basename_clean(path_str):
    if not path_str:
        return ""
    norm = str(path_str).replace("\\", "/").rstrip("/")
    base = norm.rsplit("/", 1)[-1] if "/" in norm else norm
    return repair_mojibake_text(base)


def _extract_first_prompt(content):
    """Extract concise first-line summary from USER_INPUT content."""
    if not content or not isinstance(content, str):
        return ""
    m = _USER_REQ_RE.search(content)
    inner = m.group(1) if m else content
    for raw_ln in inner.splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        if ln.startswith("<") and ln.endswith(">"):
            continue
        if set(ln) <= {"-", "=", "#", "*", " "}:
            continue
        if ln.startswith("The following were the most recent"):
            continue
        cleaned = re.sub(r"\s+", " ", ln).strip()
        if len(cleaned) > 88:
            cleaned = cleaned[:85] + "..."
        return cleaned
    return ""


def _unquote_arg(val):
    if val is None:
        return ""
    s = str(val).strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        try:
            decoded = json.loads(s)
            if isinstance(decoded, str):
                return decoded.strip()
        except Exception:
            return s[1:-1].strip()
    return s


def _extract_tool_names(tool_calls):
    if not isinstance(tool_calls, list):
        return []
    out = []
    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "").strip()
        if not name:
            continue
        if name == "call_mcp_tool":
            args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
            srv = _unquote_arg(args.get("ServerName"))
            tname = _unquote_arg(args.get("ToolName"))
            if srv and tname:
                out.append(f"mcp:{srv}.{tname}")
            elif tname:
                out.append(f"mcp:{tname}")
            else:
                out.append(name)
        else:
            out.append(name)
    return out


def _dir_ext_sig(dir_path, suffix):
    """Fast directory signature using scandir stats (zero extra syscalls on Windows)."""
    if not dir_path or not os.path.isdir(dir_path):
        return None
    try:
        real = os.path.realpath(dir_path)
        dst = os.stat(real)
        cnt = 0
        max_mt = 0
        tot_sz = 0
        with os.scandir(real) as it:
            for ent in it:
                if not ent.name.endswith(suffix):
                    continue
                cnt += 1
                try:
                    st = ent.stat()
                    if st.st_mtime_ns > max_mt:
                        max_mt = st.st_mtime_ns
                    tot_sz += st.st_size
                except OSError:
                    continue
        return (real, dst.st_mtime_ns, cnt, max_mt, tot_sz)
    except OSError:
        return None


def _load_projects_map(projects_dir):
    """Read ~/.gemini/config/projects/*.json safely into `project_id -> info`."""
    proj_map = {}
    if not projects_dir or not os.path.isdir(projects_dir):
        with _PROJ_CACHE_LOCK:
            _PROJ_CACHE["key"] = None
            _PROJ_CACHE["data"] = {}
        return proj_map
    sig = _dir_ext_sig(projects_dir, ".json")
    if sig is not None:
        with _PROJ_CACHE_LOCK:
            if _PROJ_CACHE["key"] == sig and _PROJ_CACHE["data"] is not None:
                return _PROJ_CACHE["data"]
    try:
        names = sorted(os.listdir(projects_dir))
    except OSError:
        with _PROJ_CACHE_LOCK:
            _PROJ_CACHE["key"] = None
            _PROJ_CACHE["data"] = {}
        return proj_map
    for fname in names:
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(projects_dir, fname)
        try:
            with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                continue
            pid = str(data.get("id") or fname[:-5]).strip()
            pname = repair_mojibake_text(str(data.get("name") or "").strip())
            folder_paths = []
            pr = data.get("projectResources")
            if isinstance(pr, dict):
                for res in pr.get("resources") or []:
                    if not isinstance(res, dict):
                        continue
                    uri = res.get("folderUri")
                    if not uri and isinstance(res.get("gitFolder"), dict):
                        uri = res["gitFolder"].get("folderUri")
                    if uri:
                        dec = _decode_file_uri(uri)
                        if dec:
                            folder_paths.append(repair_mojibake_text(dec))
            if not pname and folder_paths:
                pname = _basename_clean(folder_paths[0])
            if pid:
                proj_map[pid] = {
                    "id": pid,
                    "name": pname or pid[:8],
                    "paths": folder_paths,
                }
        except Exception:
            continue
    if sig is not None:
        with _PROJ_CACHE_LOCK:
            _PROJ_CACHE["key"] = sig
            _PROJ_CACHE["data"] = proj_map
    return proj_map


def _load_annotations_map(annotations_dir):
    """Read ~/.gemini/antigravity/annotations/*.pbtxt safely."""
    ann_map = {}
    if not annotations_dir or not os.path.isdir(annotations_dir):
        with _ANN_CACHE_LOCK:
            _ANN_CACHE["key"] = None
            _ANN_CACHE["data"] = {}
        return ann_map
    sig = _dir_ext_sig(annotations_dir, ".pbtxt")
    if sig is not None:
        with _ANN_CACHE_LOCK:
            if _ANN_CACHE["key"] == sig and _ANN_CACHE["data"] is not None:
                return _ANN_CACHE["data"]
    try:
        names = os.listdir(annotations_dir)
    except OSError:
        with _ANN_CACHE_LOCK:
            _ANN_CACHE["key"] = None
            _ANN_CACHE["data"] = {}
        return ann_map
    for fname in names:
        if not fname.endswith(".pbtxt"):
            continue
        cid = fname[:-6]
        fpath = os.path.join(annotations_dir, fname)
        try:
            with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                raw = f.read(16384)
            title = ""
            m_t = _PBTXT_TITLE_RE.search(raw)
            if m_t:
                try:
                    title = json.loads('"' + m_t.group(1) + '"')
                except Exception:
                    title = m_t.group(1).replace('\\"', '"')
                title = repair_mojibake_text(title.strip())
            ann_map[cid] = {
                "title": title,
                "archived": bool(_PBTXT_ARCHIVED_RE.search(raw)),
                "pinned": bool(_PBTXT_PINNED_RE.search(raw)),
            }
        except Exception:
            continue
    if sig is not None:
        with _ANN_CACHE_LOCK:
            _ANN_CACHE["key"] = sig
            _ANN_CACHE["data"] = ann_map
    return ann_map


def _load_db_metadata(db_path):
    """
    Strictly read-only query against `conversation_summaries.db`.
    Opens via `file://...?mode=ro` (WITHOUT `immutable=1`) so WAL commits remain visible.
    """
    summaries = {}
    parents_tbl = {}
    if not db_path or not os.path.isfile(db_path):
        return summaries, parents_tbl

    db_key = (
        agy_usage._file_stat_key(db_path),
        agy_usage._file_stat_key(db_path + "-wal"),
    )
    if db_key[0] is not None:
        with _DB_META_CACHE_LOCK:
            if (
                _DB_META_CACHE["key"] == db_key
                and _DB_META_CACHE["summaries"] is not None
                and _DB_META_CACHE["parents"] is not None
            ):
                return _DB_META_CACHE["summaries"], _DB_META_CACHE["parents"]

    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    conn = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        cur = conn.cursor()
        tables = {
            r[0]
            for r in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "conversation_summaries" in tables:
            cols_info = cur.execute("PRAGMA table_info(conversation_summaries)").fetchall()
            avail_cols = {r[1] for r in cols_info}
            wanted = [
                "conversation_id",
                "title",
                "step_count",
                "last_modified_time",
                "workspace_uris",
                "status",
                "project_id",
                "agent_name",
                "parent_conversation_id",
                "nesting_depth",
                "last_user_input_time",
            ]
            select_exprs = [
                c if c in avail_cols else f"'' AS {c}"
                for c in wanted
            ]
            sql = f"SELECT {', '.join(select_exprs)} FROM conversation_summaries"
            for row in cur.execute(sql).fetchall():
                cid = str(row[0] or "").strip()
                if not cid:
                    continue
                summaries[cid] = {
                    "conversationId": cid,
                    "title": repair_mojibake_text(str(row[1] or "").strip()),
                    "stepCount": int(row[2] or 0) if str(row[2] or "").lstrip("-").isdigit() else 0,
                    "lastModifiedIso": str(row[3] or "").strip(),
                    "workspaceUris": str(row[4] or "").strip(),
                    "status": str(row[5] or "").strip(),
                    "projectId": str(row[6] or "").strip(),
                    "agentName": str(row[7] or "").strip(),
                    "parentConversationId": str(row[8] or "").strip(),
                    "nestingDepth": int(row[9] or 0) if str(row[9] or "").lstrip("-").isdigit() else 0,
                    "lastUserInputIso": str(row[10] or "").strip(),
                }
        if "conversation_parents" in tables:
            for row in cur.execute(
                "SELECT conversation_id, parent_id FROM conversation_parents"
            ).fetchall():
                cid = str(row[0] or "").strip()
                pid = str(row[1] or "").strip()
                if cid and pid and cid != pid:
                    parents_tbl[cid] = pid
    except Exception:
        return summaries, parents_tbl
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    if db_key[0] is not None:
        with _DB_META_CACHE_LOCK:
            _DB_META_CACHE["key"] = db_key
            _DB_META_CACHE["summaries"] = summaries
            _DB_META_CACHE["parents"] = parents_tbl
    return summaries, parents_tbl


def _load_disk_cache(cache_path):
    if not cache_path or not os.path.isfile(cache_path):
        return _empty_cache(), None
    try:
        st = os.stat(cache_path)
        key = (os.path.realpath(cache_path), st.st_mtime_ns, st.st_size)
    except OSError:
        return _empty_cache(), None

    with _MEM_CACHE_LOCK:
        if (
            _MEM_CACHE_STATE["data"] is not None
            and _MEM_CACHE_STATE["path"] == key[0]
            and _MEM_CACHE_STATE["mtime_ns"] == key[1]
            and _MEM_CACHE_STATE["size"] == key[2]
        ):
            return _MEM_CACHE_STATE["data"], key

    try:
        with open(cache_path, "r", encoding="utf-8", errors="replace") as f:
            raw = json.load(f)
        if (
            isinstance(raw, dict)
            and raw.get("version") == CACHE_VERSION
            and isinstance(raw.get("models"), list)
            and bool(raw["models"])
            and raw["models"][0] == ""
            and isinstance(raw.get("tools"), list)
            and isinstance(raw.get("entries"), dict)
        ):
            with _MEM_CACHE_LOCK:
                _MEM_CACHE_STATE["path"] = key[0]
                _MEM_CACHE_STATE["mtime_ns"] = key[1]
                _MEM_CACHE_STATE["size"] = key[2]
                _MEM_CACHE_STATE["data"] = raw
            return raw, key
    except Exception:
        pass
    return _empty_cache(), None


def _save_disk_cache(cache_path, cache_obj):
    if not cache_path:
        return
    try:
        payload = json.dumps(cache_obj, ensure_ascii=False, separators=(",", ":"))
        with file_lock(cache_path + ".lock", timeout_sec=5.0):
            atomic_write_text(cache_path, payload)
        st = os.stat(cache_path)
        with _MEM_CACHE_LOCK:
            _MEM_CACHE_STATE["path"] = os.path.realpath(cache_path)
            _MEM_CACHE_STATE["mtime_ns"] = st.st_mtime_ns
            _MEM_CACHE_STATE["size"] = st.st_size
            _MEM_CACHE_STATE["data"] = cache_obj
    except Exception:
        pass


def _parse_transcript_for_cache(conv_id, tp, model_idx_map, models_list, tool_idx_map, tools_list, mtime_ns, size):
    """Parse one `transcript.jsonl` into compact cached step tuples."""
    raw_steps = []
    seen_pos = {}
    first_prompt = ""
    spawned = []
    spawned_seen = set()
    min_ep = None
    max_ep = None

    def _model_id(name):
        m = str(name or "").strip()
        if not m:
            return 0
        idx = model_idx_map.get(m)
        if idx is None:
            idx = len(models_list)
            models_list.append(m)
            model_idx_map[m] = idx
        return idx

    def _tool_id(name):
        t = str(name or "").strip()
        idx = tool_idx_map.get(t)
        if idx is None:
            idx = len(tools_list)
            tools_list.append(t)
            tool_idx_map[t] = idx
        return idx

    try:
        with open(tp, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s_ln = line.strip()
                if not s_ln:
                    continue
                if not any(mk in s_ln for mk in _INTERESTING_LINE_MARKERS):
                    continue
                try:
                    obj = json.loads(s_ln)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue

                typ = str(obj.get("type") or "")
                ep = parse_iso_epoch(obj.get("created_at"))
                if ep is not None:
                    if min_ep is None or ep < min_ep:
                        min_ep = ep
                    if max_ep is None or ep > max_ep:
                        max_ep = ep

                if typ == "USER_INPUT" and not first_prompt:
                    fp = _extract_first_prompt(obj.get("content") or "")
                    if fp:
                        first_prompt = fp

                # Check for child conversation IDs spawned by subagents / workflows
                if typ == "GENERIC":
                    content_str = str(obj.get("content") or "")
                    if "Created the following subagent" in content_str or '"conversationId"' in content_str:
                        for m_uid in _UUID_RE.findall(content_str):
                            u_low = m_uid.lower()
                            if u_low != conv_id.lower() and u_low not in spawned_seen:
                                spawned_seen.add(u_low)
                                spawned.append(u_low)

                if obj.get("step_index") is None:
                    continue
                try:
                    step_idx = int(obj["step_index"])
                except (TypeError, ValueError):
                    continue

                in_t = int(obj.get("input_tokens") or 0)
                cr_t = int(obj.get("cache_read_tokens") or 0)
                out_t = int(obj.get("output_tokens") or 0)
                flags = (1 if typ == "CHECKPOINT" else 0) | (2 if typ == "ERROR_MESSAGE" else 0)
                t_names = _extract_tool_names(obj.get("tool_calls"))
                billed_or_sig = (in_t > 0 or cr_t > 0 or out_t > 0 or flags > 0 or bool(t_names))
                if not billed_or_sig:
                    continue

                at_str = str(obj.get("created_at") or "").strip()
                s_key = agy_usage._step_identity_key(step_idx, at_str)
                pos = seen_pos.get(s_key)
                if pos is not None:
                    prev = raw_steps[pos]
                    if prev[3] > 0 or prev[4] > 0 or prev[5] > 0:
                        continue

                m_name = str(obj.get("model") or "").strip()
                t_ids = [_tool_id(tn) for tn in t_names]
                rec = [
                    step_idx,
                    int(round(ep)) if ep is not None else 0,
                    m_name,
                    in_t,
                    cr_t,
                    out_t,
                    flags,
                    t_ids,
                ]
                if pos is not None:
                    raw_steps[pos] = rec
                else:
                    seen_pos[s_key] = len(raw_steps)
                    raw_steps.append(rec)
    except Exception:
        return None

    # Backfill empty model on CHECKPOINT / ERROR steps using neighbor model
    first_nonempty_model = ""
    for st in raw_steps:
        if st[2]:
            first_nonempty_model = st[2]
            break

    last_m = first_nonempty_model
    compact_steps = []
    for st in raw_steps:
        m_str = st[2]
        if m_str:
            last_m = m_str
        else:
            m_str = last_m
        compact_steps.append([
            st[0],
            st[1],
            _model_id(m_str),
            st[3],
            st[4],
            st[5],
            st[6],
            st[7],
        ])

    return {
        "mtimeNs": int(mtime_ns),
        "size": int(size),
        "firstPrompt": first_prompt,
        "firstTs": round(min_ep, 2) if min_ep is not None else 0.0,
        "lastTs": round(max_ep, 2) if max_ep is not None else 0.0,
        "spawned": spawned,
        "steps": compact_steps,
    }


def _sync_transcript_cache(conv_ids, brain_dir, cache_path):
    """Incrementally update `session_telemetry_cache.json` for changed transcripts only."""
    cache_obj, _ = _load_disk_cache(cache_path)
    models_list = cache_obj["models"]
    tools_list = cache_obj["tools"]
    entries = cache_obj["entries"]

    model_idx_map = {m: i for i, m in enumerate(models_list)}
    tool_idx_map = {t: i for i, t in enumerate(tools_list)}

    dirty = False
    reparsed = 0
    for cid in conv_ids:
        tp = os.path.join(brain_dir, cid, ".system_generated", "logs", "transcript.jsonl")
        if not os.path.isfile(tp):
            continue
        try:
            st = os.stat(tp)
        except OSError:
            continue
        existing = entries.get(cid)
        if (
            isinstance(existing, dict)
            and existing.get("mtimeNs") == st.st_mtime_ns
            and existing.get("size") == st.st_size
            and isinstance(existing.get("steps"), list)
        ):
            continue
        parsed = _parse_transcript_for_cache(
            cid,
            tp,
            model_idx_map,
            models_list,
            tool_idx_map,
            tools_list,
            st.st_mtime_ns,
            st.st_size,
        )
        if parsed is not None:
            entries[cid] = parsed
            dirty = True
            reparsed += 1

    if dirty:
        _save_disk_cache(cache_path, cache_obj)

    return cache_obj, reparsed


def _parse_db_ts(iso_str):
    """Parse DB datetime strings like `2026-12-06 10:15:30.123456+00:00` safely."""
    if not iso_str:
        return 0.0
    s = str(iso_str).strip()
    if " " in s and "T" not in s:
        s = s.replace(" ", "T", 1)
    ep = parse_iso_epoch(s)
    return float(ep) if ep is not None else 0.0


def _collect_ledger_workspace_map(ledger_rows):
    ws_by_uuid = {}
    for r in ledger_rows or []:
        ws = repair_mojibake_text(str(r.get("workspace") or "").strip())
        if not ws or ws == "-":
            continue
        cuuid = str(r.get("conversationUuid") or "").strip()
        if cuuid and cuuid not in ws_by_uuid:
            ws_by_uuid[cuuid] = ws
        cid8 = str(r.get("conversationId") or "").strip()
        if cid8 and cid8 not in ws_by_uuid:
            ws_by_uuid[cid8] = ws
    return ws_by_uuid


def _discover_conv_ids(brain_dir, db_summaries, ledger_rows):
    cids = set(db_summaries.keys())
    if brain_dir and os.path.isdir(brain_dir):
        try:
            for name in os.listdir(brain_dir):
                tp = os.path.join(brain_dir, name, ".system_generated", "logs", "transcript.jsonl")
                if os.path.isfile(tp):
                    cids.add(name)
        except OSError:
            pass
    for r in ledger_rows or []:
        cu = str(r.get("conversationUuid") or "").strip()
        if cu and len(cu) >= 12:
            cids.add(cu)
    return sorted(cids)


def _get_calibration_context(ledger_rows=None):
    """Read-only snapshot of main monitor calibrated rates, ratios & quota week boundaries."""
    rate_preset = agy_usage.get_rate_preset()
    if ledger_rows is None:
        snap = agy_usage.get_calibration_snapshot_cached(_paths.MONITOR_LOG, _paths.LEDGER_PATH)
        rows = snap["ledgerRows"]
        mon_rows = snap["monAll"]
        base_clean = snap["baseClean"]
        gem_ratio = snap["gemRatio"]
        gem_n = snap["gemN"]
        gem_cal = snap["gemCal"]
        cg_ratio = snap["cgRatio"]
        cg_n = snap["cgN"]
        cg_cal = snap["cgCal"]
        weekly_rates = snap["weeklyRates"]
        model_samples = snap["modelSamples"]
        rate_schedules = snap["rateSchedules"]
    else:
        rows = ledger_rows
        mon_rows = agy_usage.load_monitor_rows_cached(_paths.MONITOR_LOG)
        base_clean = agy_usage.clean_monitor_timeline_cached(_paths.MONITOR_LOG, mon_all=mon_rows) if mon_rows else None
        if rows:
            agy_usage.annotate_pool_anomalies(rows)
            overlapping, all_clusters = agy_usage.build_overlap_clusters(rows)
            gem_ratio, gem_n, gem_cal = agy_usage.estimate_five_h_ratio(
                rows, monitor_rows=mon_rows, pool="gemini", clean_rows=base_clean
            )
            cg_ratio, cg_n, cg_cal = agy_usage.estimate_five_h_ratio(
                rows, monitor_rows=mon_rows, pool="claude_gpt", clean_rows=base_clean
            )
            weekly_rates, model_samples, rate_schedules = agy_usage.calibrate_weekly_model_rates(
                rows,
                overlapping,
                all_clusters,
                monitor_rows=mon_rows,
                clean_rows=base_clean,
                gem_ratio=gem_ratio,
                return_schedules=True,
            )
        else:
            gem_ratio, gem_n, gem_cal = agy_usage.estimate_five_h_ratio(
                [], monitor_rows=mon_rows, pool="gemini", clean_rows=base_clean
            )
            cg_ratio, cg_n, cg_cal = agy_usage.estimate_five_h_ratio(
                [], monitor_rows=mon_rows, pool="claude_gpt", clean_rows=base_clean
            )
            weekly_rates, model_samples, rate_schedules = {}, {}, {}

    now = datetime.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    days7_start = now - timedelta(days=7)
    quota_wk_start = agy_usage.detect_quota_week_start(
        rows,
        days7_start,
        monitor_rows=mon_rows,
        pool_key="gemini_weekly",
        clean_rows=base_clean,
    )
    return {
        "rows": rows,
        "now": now,
        "todayStart": today_start,
        "quotaWkStart": quota_wk_start,
        "weeklyRates": weekly_rates,
        "rateSchedules": rate_schedules,
        "modelSamples": model_samples,
        "ratePreset": rate_preset,
        "gemRatio": float(gem_ratio or 4.0),
        "gemCalibrated": bool(gem_cal),
        "gemSamples": int(gem_n or 0),
        "cgRatio": float(cg_ratio or 4.0),
        "cgCalibrated": bool(cg_cal),
        "cgSamples": int(cg_n or 0),
    }


def _resolve_window(window, days, cal):
    now = cal["now"]
    if days is not None:
        d = int(days)
        if d <= 0:
            return "all", None, 0.0
        dt = now - timedelta(days=d)
        return f"{d}d", dt, dt.timestamp()

    w = str(window or "week").strip().lower()
    if w == "today":
        dt = cal["todayStart"]
        return "today", dt, dt.timestamp()
    if w == "24h":
        dt = now - timedelta(hours=24)
        return "24h", dt, dt.timestamp()
    if w == "7d":
        dt = now - timedelta(days=7)
        return "7d", dt, dt.timestamp()
    if w == "all":
        return "all", None, 0.0
    dt = cal["quotaWkStart"]
    return "week", dt, dt.timestamp()


def _resolve_node_meta(cid, db_rec, ann_rec, entry_rec, proj_map, ws_by_uuid):
    proj_id = (db_rec or {}).get("projectId") or ""
    p_info = proj_map.get(proj_id)
    proj_name = ""
    if p_info and p_info.get("name"):
        proj_name = p_info["name"]
    elif db_rec and db_rec.get("workspaceUris"):
        try:
            uris = json.loads(db_rec["workspaceUris"])
            if isinstance(uris, list) and uris:
                proj_name = _basename_clean(_decode_file_uri(uris[0]))
        except Exception:
            pass
    if not proj_name:
        proj_name = ws_by_uuid.get(cid) or ws_by_uuid.get(cid[:8]) or ""
    if not proj_name:
        if proj_id == "outside-of-project":
            proj_name = "outside-of-project"
        elif proj_id:
            proj_name = proj_id[:8]
        else:
            proj_name = "-"

    db_title = (db_rec or {}).get("title") or ""
    ann_title = (ann_rec or {}).get("title") or ""
    prompt_title = (entry_rec or {}).get("firstPrompt") or ""
    agent_name = (db_rec or {}).get("agentName") or ""

    has_explicit_title = bool(db_title or ann_title)
    title = db_title or ann_title or prompt_title
    if not title:
        title = f"[{agent_name}] {cid[:8]}" if agent_name else cid[:8]

    db_last_ts = _parse_db_ts((db_rec or {}).get("lastModifiedIso") or "")
    tr_last_ts = float((entry_rec or {}).get("lastTs") or 0.0)
    last_ts = max(db_last_ts, tr_last_ts)
    first_ts = float((entry_rec or {}).get("firstTs") or 0.0) or last_ts

    return {
        "id": cid,
        "shortId": cid[:8],
        "title": title,
        "hasExplicitTitle": has_explicit_title,
        "agentName": agent_name,
        "isSubagentRole": bool(agent_name),
        "projectId": proj_id,
        "projectName": proj_name,
        "archived": bool((ann_rec or {}).get("archived")),
        "pinned": bool((ann_rec or {}).get("pinned")),
        "firstTs": first_ts,
        "lastTs": last_ts,
        "lastIso": (
            datetime.fromtimestamp(last_ts).astimezone().strftime("%Y-%m-%d %H:%M")
            if last_ts > 0
            else "-"
        ),
    }


def _evaluate_node_steps(entry_rec, models_list, tools_list, cal, cutoff_ts, last_ts_hint=0.0):
    """Aggregate window-filtered metrics, per-model breakdown, tool attribution & expensive steps."""
    steps = (entry_rec or {}).get("steps") or []
    weekly_rates = cal["weeklyRates"]
    rate_schedules = cal["rateSchedules"]
    rate_preset = cal["ratePreset"]
    gem_ratio = cal["gemRatio"]
    cg_ratio = cal["cgRatio"]

    m_cnt = len(models_list)
    t_cnt = len(tools_list)

    tot_steps = 0
    in_tok = 0
    cr_tok = 0
    out_tok = 0
    eq_1m_sum = 0.0
    gem_wk = 0.0
    gem_5h = 0.0
    cg_wk = 0.0
    cg_5h = 0.0
    compactions = 0
    error_steps = 0
    prompt_sum = 0
    prompt_max = 0
    uncal_tok = 0
    cal_tok = 0
    qualities = set()
    by_model = {}
    by_tool = {}
    step_records = []
    win_last_ts = 0.0

    for st in steps:
        # [step_idx, ts_int, model_id, in_t, cr_t, out_t, flags, tool_ids]
        step_idx = int(st[0])
        ts_val = float(st[1] or 0)
        eff_ts = ts_val if ts_val > 0 else float(last_ts_hint or 0.0)
        if cutoff_ts > 0.0 and eff_ts < cutoff_ts:
            continue

        if eff_ts > win_last_ts:
            win_last_ts = eff_ts

        mid = int(st[2] or 0)
        m_name = models_list[mid] if 0 <= mid < m_cnt else ""
        m_label = m_name or "auto"
        s_in = int(st[3] or 0)
        s_cr = int(st[4] or 0)
        s_out = int(st[5] or 0)
        flags = int(st[6] or 0)
        t_ids = st[7] or []
        s_tot = s_in + s_cr + s_out
        s_prompt = s_in + s_cr

        tot_steps += 1
        in_tok += s_in
        cr_tok += s_cr
        out_tok += s_out
        prompt_sum += s_prompt
        if s_prompt > prompt_max:
            prompt_max = s_prompt
        if flags & 1:
            compactions += 1
        if flags & 2:
            error_steps += 1

        eq_1m = agy_usage.eq_input_1m({"input": s_in, "cacheRead": s_cr, "output": s_out})
        eq_1m_sum += eq_1m

        w_rate, is_est, src_m = agy_usage.resolve_model_rate(
            m_label,
            weekly_rates,
            rate_preset=rate_preset,
            at_ts=(ts_val if ts_val > 0 else None),
            rate_schedules=rate_schedules,
        )
        if w_rate is None:
            step_wk = 0.0
            qual = "uncalibrated"
            uncal_tok += s_tot
        else:
            step_wk = eq_1m * float(w_rate)
            cal_tok += s_tot
            if str(src_m).startswith("preset:"):
                qual = "preset"
            elif is_est:
                qual = "sibling"
            else:
                qual = "calibrated"
        qualities.add(qual)

        is_3p = agy_usage.is_third_party_model(m_label)
        ratio = cg_ratio if is_3p else gem_ratio
        step_5h = step_wk * ratio
        if is_3p:
            cg_wk += step_wk
            cg_5h += step_5h
        else:
            gem_wk += step_wk
            gem_5h += step_5h

        bm = by_model.get(m_label)
        if bm is None:
            bm = {
                "model": m_label,
                "is3p": is_3p,
                "steps": 0,
                "inTok": 0,
                "crTok": 0,
                "outTok": 0,
                "totTok": 0,
                "eqIn1M": 0.0,
                "weeklyPct": 0.0,
                "fiveHPct": 0.0,
                "rateWeekly": float(w_rate) if w_rate is not None else None,
                "rateQuality": qual,
            }
            by_model[m_label] = bm
        bm["steps"] += 1
        bm["inTok"] += s_in
        bm["crTok"] += s_cr
        bm["outTok"] += s_out
        bm["totTok"] += s_tot
        bm["eqIn1M"] += eq_1m
        bm["weeklyPct"] += step_wk
        bm["fiveHPct"] += step_5h

        step_tools = [tools_list[tid] for tid in t_ids if 0 <= tid < t_cnt]
        if step_tools:
            share = 1.0 / float(len(step_tools))
            seen_in_step = set()
            for tname in step_tools:
                bt = by_tool.get(tname)
                if bt is None:
                    bt = {
                        "tool": tname,
                        "calls": 0,
                        "steps": 0,
                        "attrWeeklyPct": 0.0,
                        "attrFiveHPct": 0.0,
                        "attrEqIn1M": 0.0,
                        "attrTok": 0.0,
                    }
                    by_tool[tname] = bt
                bt["calls"] += 1
                if tname not in seen_in_step:
                    bt["steps"] += 1
                    seen_in_step.add(tname)
                bt["attrWeeklyPct"] += step_wk * share
                bt["attrFiveHPct"] += step_5h * share
                bt["attrEqIn1M"] += eq_1m * share
                bt["attrTok"] += s_tot * share

        if s_tot > 0 or step_tools or flags:
            step_records.append(
                {
                    "step": step_idx,
                    "ts": ts_val,
                    "iso": (
                        datetime.fromtimestamp(ts_val).astimezone().strftime("%m-%d %H:%M:%S")
                        if ts_val > 0
                        else "-"
                    ),
                    "model": m_label,
                    "inTok": s_in,
                    "crTok": s_cr,
                    "outTok": s_out,
                    "totTok": s_tot,
                    "eqIn1M": eq_1m,
                    "weeklyPct": step_wk,
                    "fiveHPct": step_5h,
                    "rateQuality": qual,
                    "is3p": is_3p,
                    "tools": step_tools,
                    "isCheckpoint": bool(flags & 1),
                    "isError": bool(flags & 2),
                }
            )

    tot_tok = in_tok + cr_tok + out_tok
    hit_pct = round(100.0 * cr_tok / (in_tok + cr_tok), 1) if (in_tok + cr_tok) > 0 else None
    if not tot_steps:
        rate_qual = "none"
    elif "uncalibrated" in qualities and len(qualities) > 1:
        rate_qual = "mixed"
    elif "uncalibrated" in qualities:
        rate_qual = "uncalibrated"
    elif "preset" in qualities:
        rate_qual = "preset"
    elif "sibling" in qualities:
        rate_qual = "sibling"
    else:
        rate_qual = "calibrated"

    self_metrics = {
        "steps": tot_steps,
        "inTok": in_tok,
        "crTok": cr_tok,
        "outTok": out_tok,
        "totTok": tot_tok,
        "eqIn1M": round(eq_1m_sum, 4),
        "gemWeeklyPct": round(gem_wk, 5),
        "gem5hPct": round(gem_5h, 5),
        "cgWeeklyPct": round(cg_wk, 5),
        "cg5hPct": round(cg_5h, 5),
        "weeklyPct": round(gem_wk + cg_wk, 5),
        "fiveHPct": round(gem_5h + cg_5h, 5),
        "cacheHitPct": hit_pct,
        "avgPromptTok": round(prompt_sum / tot_steps, 1) if tot_steps > 0 else 0,
        "maxPromptTok": prompt_max,
        "compactions": compactions,
        "errorSteps": error_steps,
        "uncalibratedTok": uncal_tok,
        "calibratedTok": cal_tok,
        "rateQuality": rate_qual,
        "winLastTs": win_last_ts,
        "models": list(by_model.values()),
    }
    return self_metrics, by_model, by_tool, step_records


def _build_forest_and_metrics(
    window="week",
    days=None,
    cal=None,
    ledger_rows=None,
    group_orphans=True,
):
    """Build complete session tree + cached metrics across all local sessions."""
    brain_dir = _paths.BRAIN_DIR
    cache_path = _paths.SESSION_CACHE_PATH
    db_path = _paths.CONV_DB_PATH
    ann_dir = _paths.ANNOTATIONS_DIR
    proj_dir = _paths.PROJECTS_DIR

    use_forest_cache = (cal is None and ledger_rows is None)
    if cal is None:
        cal = _get_calibration_context(ledger_rows=ledger_rows)
    rows = ledger_rows if ledger_rows is not None else cal["rows"]

    win_key, win_start_dt, cutoff_ts = _resolve_window(window, days, cal)

    proj_map = _load_projects_map(proj_dir)
    ann_map = _load_annotations_map(ann_dir)
    db_summaries, db_parents = _load_db_metadata(db_path)
    ws_by_uuid = _collect_ledger_workspace_map(rows)

    all_cids = _discover_conv_ids(brain_dir, db_summaries, rows)
    all_cid_set = set(all_cids)
    cache_obj, reparsed = _sync_transcript_cache(all_cids, brain_dir, cache_path)
    models_list = cache_obj["models"]
    tools_list = cache_obj["tools"]
    entries = cache_obj["entries"]

    def _make_forest_cache_key():
        with _MEM_CACHE_LOCK:
            tr_sig = (_MEM_CACHE_STATE["path"], _MEM_CACHE_STATE["mtime_ns"], _MEM_CACHE_STATE["size"])
        with _DB_META_CACHE_LOCK:
            db_sig = _DB_META_CACHE["key"]
        with _PROJ_CACHE_LOCK:
            proj_sig = _PROJ_CACHE["key"]
        with _ANN_CACHE_LOCK:
            ann_sig = _ANN_CACHE["key"]
        rates_sig = tuple(sorted((k, round(float(v), 6)) for k, v in (cal.get("weeklyRates") or {}).items()))
        sched_sig = tuple(
            (
                k,
                round(float(v.get("shiftTs") or 0.0), 3),
                round(float(v.get("prevRate") or 0.0), 6),
                round(float(v.get("newRate") or 0.0), 6),
            )
            for k, v in sorted((cal.get("rateSchedules") or {}).items())
            if isinstance(v, dict)
        )
        if win_start_dt is None:
            win_start_sig = ""
        elif win_key in ("today", "week"):
            win_start_sig = win_start_dt.strftime("%Y-%m-%d %H:%M:%S")
        else:
            win_start_sig = win_start_dt.strftime("%Y-%m-%d %H:%M")
        return (
            win_key,
            days,
            win_start_sig,
            bool(group_orphans),
            os.path.realpath(brain_dir) if brain_dir and os.path.isdir(brain_dir) else "",
            len(all_cids),
            len(rows),
            cal.get("ratePreset"),
            round(float(cal.get("gemRatio") or 4.0), 4),
            round(float(cal.get("cgRatio") or 4.0), 4),
            cal["quotaWkStart"].strftime("%Y-%m-%d %H:%M:%S") if cal.get("quotaWkStart") else "",
            rates_sig,
            sched_sig,
            tr_sig,
            db_sig,
            proj_sig,
            ann_sig,
        )

    if use_forest_cache and reparsed == 0:
        forest_cache_key = _make_forest_cache_key()
        now_mono = time.monotonic()
        with _FOREST_CACHE_LOCK:
            hit = _FOREST_CACHE.get(forest_cache_key)
            if hit is not None and (now_mono - hit[0]) <= FOREST_CACHE_TTL_SEC:
                cached_forest = dict(hit[1])
                cached_forest["cal"] = cal
                cached_forest["cacheStats"] = dict(hit[1]["cacheStats"], reparsed=0)
                return cached_forest

    nodes = {}
    for cid in all_cids:
        db_rec = db_summaries.get(cid)
        ann_rec = ann_map.get(cid)
        entry_rec = entries.get(cid)
        meta = _resolve_node_meta(cid, db_rec, ann_rec, entry_rec, proj_map, ws_by_uuid)
        self_m, by_m, by_t, step_recs = _evaluate_node_steps(
            entry_rec, models_list, tools_list, cal, cutoff_ts, last_ts_hint=meta["lastTs"]
        )
        nodes[cid] = {
            "meta": meta,
            "db": db_rec or {},
            "entry": entry_rec or {},
            "self": self_m,
            "byModel": by_m,
            "byTool": by_t,
            "stepRecords": step_recs,
            "parentId": "",
            "linkSource": "root",
            "childrenIds": [],
            "isSyntheticGroup": False,
        }

    # Build transcript-inferred parent candidates (earliest parent wins on collision)
    spawned_parent_cands = {}
    for pcid, node in nodes.items():
        p_first = node["meta"]["firstTs"] or node["meta"]["lastTs"] or 0.0
        for child_uid in (node["entry"].get("spawned") or []):
            # Resolve exact case against all_cid_set
            if child_uid in all_cid_set and child_uid != pcid:
                prev = spawned_parent_cands.get(child_uid)
                if prev is None or p_first < prev[0]:
                    spawned_parent_cands[child_uid] = (p_first, pcid)

    # Link parent -> child with explicit priority + cycle guard
    def _would_cycle(child_id, parent_id):
        cur = parent_id
        seen = {child_id}
        while cur:
            if cur in seen:
                return True
            seen.add(cur)
            p_node = nodes.get(cur)
            cur = p_node["parentId"] if p_node else ""
        return False

    for cid, node in nodes.items():
        p_cand = ""
        l_src = "root"
        db_pid = node["db"].get("parentConversationId") or ""
        if db_pid and db_pid in nodes and db_pid != cid:
            p_cand = db_pid
            l_src = "db"
        elif cid in db_parents and db_parents[cid] in nodes and db_parents[cid] != cid:
            p_cand = db_parents[cid]
            l_src = "db_parents"
        elif cid in spawned_parent_cands:
            t_pid = spawned_parent_cands[cid][1]
            if t_pid in nodes and t_pid != cid:
                p_cand = t_pid
                l_src = "transcript"

        if p_cand and not _would_cycle(cid, p_cand):
            node["parentId"] = p_cand
            node["linkSource"] = l_src

    # Inherit projectName from parent when child lacks one
    def _inherit_proj(cid, seen=None):
        seen = seen or set()
        if cid in seen:
            return
        seen.add(cid)
        nd = nodes[cid]
        if nd["meta"]["projectName"] in ("", "-", "outside-of-project") and nd["parentId"]:
            p_id = nd["parentId"]
            if p_id in nodes:
                _inherit_proj(p_id, seen)
                p_pname = nodes[p_id]["meta"]["projectName"]
                if p_pname and p_pname not in ("", "-", "outside-of-project"):
                    nd["meta"]["projectName"] = p_pname
                    nd["meta"]["projectId"] = nodes[p_id]["meta"]["projectId"]

    for cid in nodes:
        _inherit_proj(cid)

    # Collect children per parent
    for cid, node in nodes.items():
        pid = node["parentId"]
        if pid and pid in nodes:
            nodes[pid]["childrenIds"].append(cid)

    # Group unparented background/workflow agents into synthetic per-project containers when requested
    root_ids = [cid for cid, nd in nodes.items() if not nd["parentId"]]
    orphan_bg_groups = {}
    real_roots = []
    for cid in root_ids:
        nd = nodes[cid]
        meta = nd["meta"]
        is_bg_orphan = (
            not meta["hasExplicitTitle"]
            and bool(meta["agentName"])
            and not nd["childrenIds"]
        )
        meta["isBackgroundOrphan"] = is_bg_orphan
        if group_orphans and is_bg_orphan:
            pkey = meta["projectName"] or "-"
            orphan_bg_groups.setdefault(pkey, []).append(cid)
        else:
            real_roots.append(cid)

    synthetic_ids = []
    if group_orphans:
        for pkey, cids in sorted(orphan_bg_groups.items()):
            gid = f"__bg_group__:{pkey}"
            for cid in cids:
                nodes[cid]["parentId"] = gid
                nodes[cid]["linkSource"] = "orphan_group"
            max_ts = max((nodes[c]["meta"]["lastTs"] for c in cids), default=0.0)
            min_ts = min((nodes[c]["meta"]["firstTs"] for c in cids if nodes[c]["meta"]["firstTs"] > 0), default=max_ts)
            nodes[gid] = {
                "meta": {
                    "id": gid,
                    "shortId": f"bg:{len(cids)}",
                    "title": f"后台/工作流代理 ({pkey})",
                    "hasExplicitTitle": False,
                    "agentName": "background-group",
                    "isSubagentRole": True,
                    "isBackgroundOrphan": True,
                    "projectId": "",
                    "projectName": pkey,
                    "archived": False,
                    "pinned": False,
                    "firstTs": min_ts,
                    "lastTs": max_ts,
                    "lastIso": (
                        datetime.fromtimestamp(max_ts).astimezone().strftime("%Y-%m-%d %H:%M")
                        if max_ts > 0
                        else "-"
                    ),
                },
                "db": {},
                "entry": {},
                "self": {
                    "steps": 0, "inTok": 0, "crTok": 0, "outTok": 0, "totTok": 0, "eqIn1M": 0.0,
                    "gemWeeklyPct": 0.0, "gem5hPct": 0.0, "cgWeeklyPct": 0.0, "cg5hPct": 0.0,
                    "weeklyPct": 0.0, "fiveHPct": 0.0, "cacheHitPct": None,
                    "avgPromptTok": 0, "maxPromptTok": 0, "compactions": 0, "errorSteps": 0,
                    "uncalibratedTok": 0, "calibratedTok": 0, "rateQuality": "none",
                    "winLastTs": 0.0, "models": [],
                },
                "byModel": {},
                "byTool": {},
                "stepRecords": [],
                "parentId": "",
                "linkSource": "synthetic",
                "childrenIds": list(cids),
                "isSyntheticGroup": True,
            }
            synthetic_ids.append(gid)

    top_root_ids = real_roots + synthetic_ids

    # Bottom-up tree metrics computation
    def _compute_tree(cid, stack=None):
        stack = stack or set()
        nd = nodes[cid]
        if "tree" in nd:
            return nd["tree"]
        if cid in stack:
            return dict(nd["self"], descendantCount=0, activeDescendantCount=0, subagentWeeklyPct=0.0, subagentTok=0, subagentSharePct=0.0, winLastTs=nd["self"]["winLastTs"], mainModel="-", treeModels={})
        stack.add(cid)

        s = nd["self"]
        t_steps = s["steps"]
        t_in = s["inTok"]
        t_cr = s["crTok"]
        t_out = s["outTok"]
        t_tot = s["totTok"]
        t_eq = s["eqIn1M"]
        t_gwk = s["gemWeeklyPct"]
        t_g5h = s["gem5hPct"]
        t_cwk = s["cgWeeklyPct"]
        t_c5h = s["cg5hPct"]
        t_comp = s["compactions"]
        t_err = s["errorSteps"]
        t_uncal = s["uncalibratedTok"]
        t_cal = s["calibratedTok"]
        t_last = s["winLastTs"]
        desc_cnt = 0
        act_desc_cnt = 0
        sub_wk = 0.0
        sub_tok = 0
        tree_models = {m: d["totTok"] for m, d in nd["byModel"].items()}
        child_quals = set()

        for ch_id in nd["childrenIds"]:
            if ch_id not in nodes:
                continue
            ch_t = _compute_tree(ch_id, stack)
            if ch_t["steps"] > 0 or ch_t["totTok"] > 0:
                cq = ch_t.get("rateQuality")
                if cq and cq != "none":
                    child_quals.add(cq)
            t_steps += ch_t["steps"]
            t_in += ch_t["inTok"]
            t_cr += ch_t["crTok"]
            t_out += ch_t["outTok"]
            t_tot += ch_t["totTok"]
            t_eq += ch_t["eqIn1M"]
            t_gwk += ch_t["gemWeeklyPct"]
            t_g5h += ch_t["gem5hPct"]
            t_cwk += ch_t["cgWeeklyPct"]
            t_c5h += ch_t["cg5hPct"]
            t_comp += ch_t["compactions"]
            t_err += ch_t["errorSteps"]
            t_uncal += ch_t["uncalibratedTok"]
            t_cal += ch_t["calibratedTok"]
            if ch_t["winLastTs"] > t_last:
                t_last = ch_t["winLastTs"]
            add_cnt = 0 if nodes[ch_id]["isSyntheticGroup"] else 1
            desc_cnt += add_cnt + ch_t["descendantCount"]
            ch_active = (not nodes[ch_id]["isSyntheticGroup"]) and (ch_t["steps"] > 0 or ch_t["totTok"] > 0)
            act_desc_cnt += (1 if ch_active else 0) + ch_t["activeDescendantCount"]
            sub_wk += ch_t["weeklyPct"]
            sub_tok += ch_t["totTok"]
            for mm, mtok in ch_t["treeModels"].items():
                tree_models[mm] = tree_models.get(mm, 0) + mtok

        stack.remove(cid)
        t_wk = t_gwk + t_cwk
        t_5h = t_g5h + t_c5h
        sub_share = 0.0
        if t_wk > 1e-9:
            sub_share = min(100.0, max(0.0, 100.0 * sub_wk / t_wk))
        elif t_tot > 0:
            sub_share = min(100.0, max(0.0, 100.0 * sub_tok / t_tot))

        hit_pct = round(100.0 * t_cr / (t_in + t_cr), 1) if (t_in + t_cr) > 0 else None
        main_model = "-"
        if tree_models:
            main_model = max(tree_models.items(), key=lambda kv: kv[1])[0]

        if t_steps <= 0:
            t_qual = "none"
        elif t_uncal > 0 and t_cal > 0:
            t_qual = "mixed"
        elif t_uncal > 0:
            t_qual = "uncalibrated"
        elif s["steps"] > 0:
            if s["rateQuality"] == "preset" or "preset" in child_quals:
                t_qual = "preset"
            elif s["rateQuality"] == "sibling" or "sibling" in child_quals:
                t_qual = "sibling"
            else:
                t_qual = s["rateQuality"]
        elif "preset" in child_quals:
            t_qual = "preset"
        elif "sibling" in child_quals:
            t_qual = "sibling"
        else:
            t_qual = "calibrated"

        res = {
            "steps": t_steps,
            "inTok": t_in,
            "crTok": t_cr,
            "outTok": t_out,
            "totTok": t_tot,
            "eqIn1M": round(t_eq, 4),
            "gemWeeklyPct": round(t_gwk, 5),
            "gem5hPct": round(t_g5h, 5),
            "cgWeeklyPct": round(t_cwk, 5),
            "cg5hPct": round(t_c5h, 5),
            "weeklyPct": round(t_wk, 5),
            "fiveHPct": round(t_5h, 5),
            "cacheHitPct": hit_pct,
            "compactions": t_comp,
            "errorSteps": t_err,
            "uncalibratedTok": t_uncal,
            "calibratedTok": t_cal,
            "rateQuality": t_qual,
            "descendantCount": desc_cnt,
            "activeDescendantCount": act_desc_cnt,
            "subagentWeeklyPct": round(sub_wk, 5),
            "subagentTok": sub_tok,
            "subagentSharePct": round(sub_share, 1),
            "winLastTs": t_last,
            "winLastIso": (
                datetime.fromtimestamp(t_last).astimezone().strftime("%Y-%m-%d %H:%M")
                if t_last > 0
                else nd["meta"]["lastIso"]
            ),
            "mainModel": main_model,
            "treeModels": tree_models,
        }
        nd["tree"] = res
        return res

    for rid in top_root_ids:
        _compute_tree(rid)

    result_forest = {
        "cal": cal,
        "winKey": win_key,
        "winStartDt": win_start_dt,
        "cutoffTs": cutoff_ts,
        "nodes": nodes,
        "topRootIds": top_root_ids,
        "cacheStats": {
            "totalIndexed": len(entries),
            "reparsed": reparsed,
            "modelsCount": max(0, len(models_list) - 1),
            "toolsCount": len(tools_list),
            "cachePath": cache_path,
        },
    }
    if use_forest_cache:
        store_key = _make_forest_cache_key()
        with _FOREST_CACHE_LOCK:
            if len(_FOREST_CACHE) >= _FOREST_CACHE_MAX_ENTRIES:
                oldest_k = min(_FOREST_CACHE.items(), key=lambda kv: kv[1][0])[0]
                _FOREST_CACHE.pop(oldest_k, None)
            _FOREST_CACHE[store_key] = (time.monotonic(), result_forest)
    return result_forest


def _serialize_tree_node(cid, nodes, sort_by="tree_quota"):
    nd = nodes[cid]
    meta = nd["meta"]
    s = nd["self"]
    t = nd["tree"]

    child_items = []
    for ch_id in nd["childrenIds"]:
        ch_nd = nodes.get(ch_id)
        if not ch_nd:
            continue
        if ch_nd["tree"]["steps"] <= 0 and ch_nd["tree"]["totTok"] <= 0:
            continue
        child_items.append(_serialize_tree_node(ch_id, nodes, sort_by=sort_by))

    if sort_by == "tokens":
        child_items.sort(key=lambda x: (x["tree"]["totTok"], x["tree"]["weeklyPct"], x["lastTs"]), reverse=True)
    elif sort_by == "recent":
        child_items.sort(key=lambda x: (x["winLastTs"], x["lastTs"], x["tree"]["weeklyPct"]), reverse=True)
    else:
        child_items.sort(key=lambda x: (x["tree"]["weeklyPct"], x["tree"]["totTok"], x["lastTs"]), reverse=True)

    return {
        "id": meta["id"],
        "shortId": meta["shortId"],
        "title": meta["title"],
        "agentName": meta["agentName"],
        "isSubagentRole": meta["isSubagentRole"],
        "isSyntheticGroup": nd["isSyntheticGroup"],
        "isBackgroundOrphan": meta.get("isBackgroundOrphan", False),
        "linkSource": nd["linkSource"],
        "parentId": nd["parentId"],
        "projectId": meta["projectId"],
        "projectName": meta["projectName"],
        "archived": meta["archived"],
        "pinned": meta["pinned"],
        "lastTs": meta["lastTs"],
        "lastIso": meta["lastIso"],
        "winLastTs": t["winLastTs"] or meta["lastTs"],
        "winLastIso": t["winLastIso"],
        "mainModel": t["mainModel"],
        "self": {
            "steps": s["steps"],
            "inTok": s["inTok"],
            "crTok": s["crTok"],
            "outTok": s["outTok"],
            "totTok": s["totTok"],
            "eqIn1M": s["eqIn1M"],
            "weeklyPct": s["weeklyPct"],
            "fiveHPct": s["fiveHPct"],
            "gemWeeklyPct": s["gemWeeklyPct"],
            "cgWeeklyPct": s["cgWeeklyPct"],
            "cacheHitPct": s["cacheHitPct"],
            "compactions": s["compactions"],
            "errorSteps": s["errorSteps"],
            "rateQuality": s["rateQuality"],
        },
        "tree": {
            "steps": t["steps"],
            "inTok": t["inTok"],
            "crTok": t["crTok"],
            "outTok": t["outTok"],
            "totTok": t["totTok"],
            "eqIn1M": t["eqIn1M"],
            "weeklyPct": t["weeklyPct"],
            "fiveHPct": t["fiveHPct"],
            "gemWeeklyPct": t["gemWeeklyPct"],
            "cgWeeklyPct": t["cgWeeklyPct"],
            "cacheHitPct": t["cacheHitPct"],
            "compactions": t["compactions"],
            "errorSteps": t["errorSteps"],
            "uncalibratedTok": t["uncalibratedTok"],
            "rateQuality": t["rateQuality"],
            "descendantCount": t["descendantCount"],
            "activeDescendantCount": t["activeDescendantCount"],
            "subagentWeeklyPct": t["subagentWeeklyPct"],
            "subagentTok": t["subagentTok"],
            "subagentSharePct": t["subagentSharePct"],
        },
        "children": child_items,
    }


def build_sessions_overview(
    window="week",
    project="",
    query="",
    sort_by="tree_quota",
    limit=50,
    group_orphans=True,
    days=None,
    ledger_rows=None,
):
    """Build project rollup, reconciliation bar & top session/subagent tree list."""
    forest = _build_forest_and_metrics(
        window=window,
        days=days,
        ledger_rows=ledger_rows,
        group_orphans=bool(group_orphans),
    )
    cal = forest["cal"]
    nodes = forest["nodes"]
    win_key = forest["winKey"]
    win_start_dt = forest["winStartDt"]

    # Global (unfiltered) sums over real nodes only (zero double-counting!)
    real_nodes_active = [
        nd for nd in nodes.values()
        if (not nd["isSyntheticGroup"]) and (nd["self"]["steps"] > 0 or nd["self"]["totTok"] > 0)
    ]
    sess_gem_wk = sum(nd["self"]["gemWeeklyPct"] for nd in real_nodes_active)
    sess_cg_wk = sum(nd["self"]["cgWeeklyPct"] for nd in real_nodes_active)
    sess_total_wk = sess_gem_wk + sess_cg_wk
    sess_total_5h = sum(nd["self"]["fiveHPct"] for nd in real_nodes_active)
    sess_total_tok = sum(nd["self"]["totTok"] for nd in real_nodes_active)
    sess_uncal_tok = sum(nd["self"]["uncalibratedTok"] for nd in real_nodes_active)

    active_root_trees = []
    for rid in forest["topRootIds"]:
        nd = nodes[rid]
        if nd["tree"]["steps"] <= 0 and nd["tree"]["totTok"] <= 0:
            continue
        active_root_trees.append(nd)

    total_subagent_wk = 0.0
    total_subagent_tok = 0
    total_subagent_nodes = 0
    total_root_sessions = 0
    for nd in active_root_trees:
        if nd["isSyntheticGroup"]:
            total_subagent_wk += nd["tree"]["weeklyPct"]
            total_subagent_tok += nd["tree"]["totTok"]
            total_subagent_nodes += nd["tree"]["activeDescendantCount"]
        else:
            total_root_sessions += 1
            total_subagent_wk += nd["tree"]["subagentWeeklyPct"]
            total_subagent_tok += nd["tree"]["subagentTok"]
            total_subagent_nodes += nd["tree"]["activeDescendantCount"]

    # Project breakdown (aggregated across real active nodes)
    proj_agg = {}
    for nd in real_nodes_active:
        pname = nd["meta"]["projectName"] or "-"
        pa = proj_agg.get(pname)
        if pa is None:
            pa = {
                "project": pname,
                "sessions": 0,
                "subagents": 0,
                "steps": 0,
                "totTok": 0,
                "weeklyPct": 0.0,
                "fiveHPct": 0.0,
                "gemWeeklyPct": 0.0,
                "cgWeeklyPct": 0.0,
            }
            proj_agg[pname] = pa
        is_sub = bool(nd["parentId"] or nd["meta"].get("isBackgroundOrphan"))
        if is_sub:
            pa["subagents"] += 1
        else:
            pa["sessions"] += 1
        pa["steps"] += nd["self"]["steps"]
        pa["totTok"] += nd["self"]["totTok"]
        pa["weeklyPct"] += nd["self"]["weeklyPct"]
        pa["fiveHPct"] += nd["self"]["fiveHPct"]
        pa["gemWeeklyPct"] += nd["self"]["gemWeeklyPct"]
        pa["cgWeeklyPct"] += nd["self"]["cgWeeklyPct"]

    projects_list = sorted(
        proj_agg.values(),
        key=lambda p: (p["weeklyPct"], p["totTok"]),
        reverse=True,
    )
    for p in projects_list:
        p["weeklyPct"] = round(p["weeklyPct"], 5)
        p["fiveHPct"] = round(p["fiveHPct"], 5)
        p["gemWeeklyPct"] = round(p["gemWeeklyPct"], 5)
        p["cgWeeklyPct"] = round(p["cgWeeklyPct"], 5)
        p["sharePct"] = round(
            (100.0 * p["weeklyPct"] / sess_total_wk) if sess_total_wk > 1e-9 else (100.0 * p["totTok"] / sess_total_tok if sess_total_tok > 0 else 0.0),
            1,
        )

    # Filter & serialize top trees
    proj_filter = repair_mojibake_text(str(project or "").strip())
    q_low = str(query or "").strip().lower()

    def _has_project(ser_node, pname):
        if ser_node["projectName"] == pname:
            return True
        return any(_has_project(ch, pname) for ch in (ser_node.get("children") or []))

    def _matches_node_tree(ser_node):
        if proj_filter and not _has_project(ser_node, proj_filter):
            return False
        if not q_low:
            return True
        if (
            q_low in ser_node["title"].lower()
            or q_low in ser_node["shortId"].lower()
            or q_low in ser_node["id"].lower()
            or q_low in ser_node["projectName"].lower()
            or q_low in (ser_node.get("agentName") or "").lower()
            or q_low in (ser_node.get("mainModel") or "").lower()
        ):
            return True
        return any(_matches_node_tree(ch) for ch in (ser_node.get("children") or []))

    serialized_roots = []
    for nd in active_root_trees:
        ser = _serialize_tree_node(nd["meta"]["id"], nodes, sort_by=sort_by)
        if _matches_node_tree(ser):
            serialized_roots.append(ser)

    sort_key = str(sort_by or "tree_quota").strip().lower()
    if sort_key == "subagent_quota":
        serialized_roots.sort(
            key=lambda x: (
                x["tree"]["weeklyPct"] if x["isSyntheticGroup"] else x["tree"]["subagentWeeklyPct"],
                x["tree"]["subagentTok"],
                x["winLastTs"],
            ),
            reverse=True,
        )
    elif sort_key == "tokens":
        serialized_roots.sort(
            key=lambda x: (x["tree"]["totTok"], x["tree"]["weeklyPct"], x["winLastTs"]),
            reverse=True,
        )
    elif sort_key == "recent":
        serialized_roots.sort(
            key=lambda x: (x["winLastTs"], x["lastTs"], x["tree"]["weeklyPct"]),
            reverse=True,
        )
    else:
        serialized_roots.sort(
            key=lambda x: (x["tree"]["weeklyPct"], x["tree"]["totTok"], x["winLastTs"]),
            reverse=True,
        )

    lim = max(1, int(limit or 50))
    total_matched = len(serialized_roots)
    sliced = serialized_roots[:lim]

    # Reconciliation against main monitor period ledger (`localEstGw`)
    ledger_local_gw = None
    ledger_local_cw = None
    ledger_tok = None
    if win_start_dt is not None and cal["rows"]:
        p_sum = agy_usage.summarize_period(
            cal["rows"],
            win_start_dt,
            cal["weeklyRates"],
            five_h_to_weekly=(1.0 / cal["gemRatio"]),
            rate_preset=cal["ratePreset"],
            rate_schedules=cal["rateSchedules"],
        )
        ledger_local_gw = round(float(p_sum["local_est_gw"]), 5)
        ledger_local_cw = round(float(p_sum["local_est_cw"]), 5)
        ledger_tok = int(p_sum["in_tok"] + p_sum["cr_tok"] + p_sum["out_tok"])

    sub_share_global = 0.0
    if sess_total_wk > 1e-9:
        sub_share_global = min(100.0, max(0.0, 100.0 * total_subagent_wk / sess_total_wk))
    elif sess_total_tok > 0:
        sub_share_global = min(100.0, max(0.0, 100.0 * total_subagent_tok / sess_total_tok))

    return {
        "ok": True,
        "generatedAt": cal["now"].strftime("%Y-%m-%d %H:%M:%S"),
        "window": win_key,
        "windowSinceIso": win_start_dt.strftime("%Y-%m-%d %H:%M") if win_start_dt else "all",
        "calibration": {
            "ratePreset": cal["ratePreset"],
            "gemRatio": round(cal["gemRatio"], 4),
            "gemCalibrated": cal["gemCalibrated"],
            "cgRatio": round(cal["cgRatio"], 4),
            "cgCalibrated": cal["cgCalibrated"],
            "calibratedModelCount": len(cal["weeklyRates"]),
        },
        "summary": {
            "rootSessions": total_root_sessions,
            "subagentNodes": total_subagent_nodes,
            "activeNodesTotal": len(real_nodes_active),
            "matchedTrees": total_matched,
            "totTok": sess_total_tok,
            "uncalibratedTok": sess_uncal_tok,
            "weeklyPct": round(sess_total_wk, 5),
            "fiveHPct": round(sess_total_5h, 5),
            "gemWeeklyPct": round(sess_gem_wk, 5),
            "cgWeeklyPct": round(sess_cg_wk, 5),
            "subagentWeeklyPct": round(total_subagent_wk, 5),
            "subagentTok": total_subagent_tok,
            "subagentSharePct": round(sub_share_global, 1),
        },
        "reconciliation": {
            "sessionsGemWeeklyPct": round(sess_gem_wk, 5),
            "sessionsCgWeeklyPct": round(sess_cg_wk, 5),
            "sessionsTotTok": sess_total_tok,
            "ledgerLocalEstGw": ledger_local_gw,
            "ledgerLocalEstCw": ledger_local_cw,
            "ledgerTotTok": ledger_tok,
            "diffGw": round(sess_gem_wk - ledger_local_gw, 5) if ledger_local_gw is not None else None,
            "diffCw": round(sess_cg_wk - ledger_local_cw, 5) if ledger_local_cw is not None else None,
            "diffTok": (sess_total_tok - ledger_tok) if ledger_tok is not None else None,
            "uncalibratedTok": sess_uncal_tok,
        },
        "projects": projects_list,
        "sessions": sliced,
        "cacheStats": forest["cacheStats"],
    }


def _find_target_node(nodes, target):
    q = str(target or "").strip()
    if not q:
        return None
    if q in nodes:
        return q
    q_low = q.lower()
    prefix_matches = [cid for cid in nodes if cid.lower().startswith(q_low)]
    if len(prefix_matches) == 1:
        return prefix_matches[0]
    if prefix_matches:
        prefix_matches.sort(key=lambda c: nodes[c]["meta"]["lastTs"], reverse=True)
        return prefix_matches[0]
    title_matches = [
        cid for cid, nd in nodes.items()
        if q_low in nd["meta"]["title"].lower()
    ]
    if title_matches:
        title_matches.sort(
            key=lambda c: (not nodes[c]["isSyntheticGroup"], nodes[c]["tree"]["weeklyPct"], nodes[c]["meta"]["lastTs"]),
            reverse=True,
        )
        return title_matches[0]
    return None


def build_session_detail(
    conv_id,
    window="all",
    top_steps=8,
    top_tools=12,
    days=None,
    group_orphans=True,
    ledger_rows=None,
):
    """Return deep model, context health, tool attribution & expensive-step detail for one tree node."""
    forest = _build_forest_and_metrics(
        window=window,
        days=days,
        ledger_rows=ledger_rows,
        group_orphans=bool(group_orphans),
    )
    nodes = forest["nodes"]
    target_id = _find_target_node(nodes, conv_id)
    if not target_id:
        return {"ok": False, "error": f"session_not_found:{conv_id}"}

    root_nd = nodes[target_id]
    meta = root_nd["meta"]

    # Collect subtree node IDs (pre-order, cycle-safe)
    subtree_ids = []
    seen = set()

    def _walk(cid):
        if cid in seen or cid not in nodes:
            return
        seen.add(cid)
        subtree_ids.append(cid)
        for ch_id in nodes[cid]["childrenIds"]:
            _walk(ch_id)

    _walk(target_id)

    # Aggregate models, tools, context health & steps across the subtree (and also track self vs tree)
    merged_models = {}
    merged_tools = {}
    all_steps = []
    total_prompt_sum = 0
    total_steps_cnt = 0
    max_prompt = 0
    for cid in subtree_ids:
        nd = nodes[cid]
        total_prompt_sum += nd["self"]["avgPromptTok"] * nd["self"]["steps"]
        total_steps_cnt += nd["self"]["steps"]
        if nd["self"]["maxPromptTok"] > max_prompt:
            max_prompt = nd["self"]["maxPromptTok"]

        for m_name, bm in nd["byModel"].items():
            mm = merged_models.get(m_name)
            if mm is None:
                mm = dict(bm)
                merged_models[m_name] = mm
            else:
                mm["steps"] += bm["steps"]
                mm["inTok"] += bm["inTok"]
                mm["crTok"] += bm["crTok"]
                mm["outTok"] += bm["outTok"]
                mm["totTok"] += bm["totTok"]
                mm["eqIn1M"] += bm["eqIn1M"]
                mm["weeklyPct"] += bm["weeklyPct"]
                mm["fiveHPct"] += bm["fiveHPct"]

        for t_name, bt in nd["byTool"].items():
            mt = merged_tools.get(t_name)
            if mt is None:
                mt = dict(bt)
                merged_tools[t_name] = mt
            else:
                mt["calls"] += bt["calls"]
                mt["steps"] += bt["steps"]
                mt["attrWeeklyPct"] += bt["attrWeeklyPct"]
                mt["attrFiveHPct"] += bt["attrFiveHPct"]
                mt["attrEqIn1M"] += bt["attrEqIn1M"]
                mt["attrTok"] += bt["attrTok"]

        node_tag = meta["shortId"] if cid == target_id else f"{nodes[cid]['meta']['agentName'] or 'child'}@{cid[:6]}"
        for sr in nd["stepRecords"]:
            item = dict(sr)
            item["nodeId"] = cid[:8]
            item["nodeLabel"] = node_tag
            item["isSelf"] = (cid == target_id)
            all_steps.append(item)

    models_out = []
    for mm in merged_models.values():
        denom = mm["inTok"] + mm["crTok"]
        models_out.append(
            {
                "model": mm["model"],
                "is3p": mm["is3p"],
                "steps": mm["steps"],
                "inTok": mm["inTok"],
                "crTok": mm["crTok"],
                "outTok": mm["outTok"],
                "totTok": mm["totTok"],
                "eqIn1M": round(mm["eqIn1M"], 4),
                "weeklyPct": round(mm["weeklyPct"], 5),
                "fiveHPct": round(mm["fiveHPct"], 5),
                "rateWeekly": mm["rateWeekly"],
                "rateQuality": mm["rateQuality"],
                "cacheHitPct": round(100.0 * mm["crTok"] / denom, 1) if denom > 0 else None,
            }
        )
    models_out.sort(key=lambda x: (x["weeklyPct"], x["totTok"]), reverse=True)

    tools_out = sorted(
        merged_tools.values(),
        key=lambda x: (x["attrWeeklyPct"], x["calls"], x["attrTok"]),
        reverse=True,
    )[: max(1, int(top_tools or 12))]
    for t in tools_out:
        t["attrWeeklyPct"] = round(t["attrWeeklyPct"], 5)
        t["attrFiveHPct"] = round(t["attrFiveHPct"], 5)
        t["attrEqIn1M"] = round(t["attrEqIn1M"], 4)
        t["attrTok"] = int(round(t["attrTok"]))

    all_steps.sort(key=lambda x: (x["weeklyPct"], x["eqIn1M"], x["totTok"]), reverse=True)
    top_steps_out = []
    for sr in all_steps[: max(1, int(top_steps or 8))]:
        top_steps_out.append(
            {
                "step": sr["step"],
                "iso": sr["iso"],
                "nodeId": sr["nodeId"],
                "nodeLabel": sr["nodeLabel"],
                "isSelf": sr["isSelf"],
                "model": sr["model"],
                "inTok": sr["inTok"],
                "crTok": sr["crTok"],
                "outTok": sr["outTok"],
                "totTok": sr["totTok"],
                "eqIn1M": round(sr["eqIn1M"], 4),
                "weeklyPct": round(sr["weeklyPct"], 5),
                "fiveHPct": round(sr["fiveHPct"], 5),
                "rateQuality": sr["rateQuality"],
                "tools": sr["tools"],
                "isCheckpoint": sr["isCheckpoint"],
                "isError": sr["isError"],
            }
        )

    ser_node = _serialize_tree_node(target_id, nodes, sort_by="tree_quota")
    tree_m = ser_node["tree"]
    return {
        "ok": True,
        "window": forest["winKey"],
        "windowSinceIso": forest["winStartDt"].strftime("%Y-%m-%d %H:%M") if forest["winStartDt"] else "all",
        "meta": {
            "id": meta["id"],
            "shortId": meta["shortId"],
            "title": meta["title"],
            "agentName": meta["agentName"],
            "projectName": meta["projectName"],
            "parentId": root_nd["parentId"],
            "linkSource": root_nd["linkSource"],
            "isSyntheticGroup": root_nd["isSyntheticGroup"],
            "lastIso": ser_node["winLastIso"],
            "mainModel": ser_node["mainModel"],
        },
        "self": ser_node["self"],
        "tree": tree_m,
        "contextHealth": {
            "cacheHitPct": tree_m["cacheHitPct"],
            "avgPromptTok": round(total_prompt_sum / total_steps_cnt, 1) if total_steps_cnt > 0 else 0,
            "maxPromptTok": max_prompt,
            "compactions": tree_m["compactions"],
            "errorSteps": tree_m["errorSteps"],
        },
        "models": models_out,
        "tools": tools_out,
        "expensiveSteps": top_steps_out,
        "children": ser_node["children"],
    }

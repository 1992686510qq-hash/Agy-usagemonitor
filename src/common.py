#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared formatting, timestamp parsing, cross-platform process & LS RPC quota helpers."""

import contextlib
import ctypes
import json
import os
import plistlib
import re
import sys
import threading
import time
import unicodedata
import urllib.request
import uuid
from datetime import datetime

try:
    import fcntl
except ImportError:
    fcntl = None

try:
    import msvcrt
except ImportError:
    msvcrt = None

from paths import SIDECAR_STATE_PATH

CANONICAL_POOL_ORDER = (
    "gemini_5h",
    "gemini_weekly",
    "gemini_argon_5h",
    "gemini_argon_weekly",
    "claude_gpt_5h",
    "claude_gpt_weekly",
)


def disp_width(s):
    """Display column width accounting for East Asian wide characters."""
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in str(s))


def pad_r(s, width):
    """Right-pad string to target display column width."""
    s = str(s)
    return s + " " * max(0, width - disp_width(s))


def pad_l(s, width):
    """Left-pad string to target display column width."""
    s = str(s)
    return " " * max(0, width - disp_width(s)) + s


def parse_iso_epoch(iso_str):
    """Parse ISO-8601 timestamp to Unix epoch seconds (Python 3.9+ compatible)."""
    if not iso_str or not isinstance(iso_str, str):
        return None
    s = iso_str.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if "." in s:
        tz_pos = max(s.rfind("+"), s.rfind("-", 10))
        if tz_pos > 0:
            main, tz = s[:tz_pos], s[tz_pos:]
        else:
            main, tz = s, ""
        head, frac = main.split(".", 1)
        frac = (frac + "000000")[:6]
        s = f"{head}.{frac}{tz}"
    try:
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return None


def parse_local_naive(iso_str):
    """Parse ISO-8601 timestamp into local naive datetime."""
    if not iso_str or not isinstance(iso_str, str):
        return None
    s = iso_str.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if "." in s:
        tz_pos = max(s.rfind("+"), s.rfind("-", 10))
        if tz_pos > 0:
            main, tz = s[:tz_pos], s[tz_pos:]
        else:
            main, tz = s, ""
        head, frac = main.split(".", 1)
        frac = (frac + "000000")[:6]
        s = f"{head}.{frac}{tz}"
    try:
        return datetime.fromisoformat(s).astimezone().replace(tzinfo=None)
    except Exception:
        return None


def is_pid_alive(pid):
    """Cross-platform check whether process ID is alive."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False

    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = None
        try:
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                return False
            code = ctypes.c_ulong(0)
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok and code.value == STILL_ACTIVE)
        except Exception:
            return False
        finally:
            if handle:
                try:
                    ctypes.windll.kernel32.CloseHandle(handle)
                except Exception:
                    pass

    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def _extract_fraction(bucket):
    """Extract remainingFraction in [0.0, 1.0] from canonical or nested adapter fields."""
    if not isinstance(bucket, dict):
        return None
    raw = bucket.get("remainingFraction")
    if raw is None and isinstance(bucket.get("remaining"), dict):
        raw = bucket["remaining"].get("remainingFraction")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if val != val:  # NaN
        return None
    return max(0.0, min(1.0, val))


def _classify_bucket(bucket_id, group_label="", explicit_window=None):
    """Map raw Antigravity bucketId into canonical key, family, and cadence."""
    bid = str(bucket_id or "").strip()
    low = bid.lower()
    grp_low = str(group_label or "").lower()

    cadence = ""
    if explicit_window in ("5h", "weekly"):
        cadence = explicit_window
    elif low.endswith("-5h") or low.endswith("_5h") or "-5h" in low:
        cadence = "5h"
    elif low.endswith("-weekly") or low.endswith("_weekly") or "weekly" in low:
        cadence = "weekly"
    else:
        cadence = "other"

    if "argon" in low or "argon" in grp_low:
        family = "argon"
        if cadence == "weekly":
            key = "gemini_argon_weekly"
        elif cadence == "5h":
            key = "gemini_argon_5h"
        else:
            key = re.sub(r"[^a-z0-9]+", "_", low).strip("_") or "gemini_argon"
        return key, family, cadence

    if "gemini-5h" in low or low == "gemini_5h":
        return "gemini_5h", "gemini", "5h"
    if "gemini-weekly" in low or low == "gemini_weekly":
        return "gemini_weekly", "gemini", "weekly"
    if "3p-5h" in low or low == "claude_gpt_5h":
        return "claude_gpt_5h", "claude_gpt", "5h"
    if "3p-weekly" in low or low == "claude_gpt_weekly":
        return "claude_gpt_weekly", "claude_gpt", "weekly"

    if "3p" in low or "claude" in low or "gpt" in low or "claude" in grp_low:
        family = "claude_gpt"
    elif "gemini" in low or "gemini" in grp_low or "carbon" in low or "neon" in low or "hydrogen" in low:
        family = "gemini"
    else:
        family = re.sub(r"[^a-z0-9]+", "_", grp_low or low).strip("_") or "other"

    clean_key = re.sub(r"[^a-z0-9]+", "_", low).strip("_") or f"{family}_{cadence}"
    return clean_key, family, cadence


def _order_pool_keys(pool_keys):
    seen = set()
    ordered = []
    for k in CANONICAL_POOL_ORDER:
        if k in pool_keys and k not in seen:
            ordered.append(k)
            seen.add(k)
    for k in sorted(pool_keys):
        if k not in seen:
            ordered.append(k)
            seen.add(k)
    return ordered


def _parse_ls_quota_response(data):
    """
    Normalize RetrieveUserQuotaSummary JSON into dynamic multi-subscription pools.
    Preserves canonical 4-pool keys plus Argon and any extra quota buckets returned by LS.
    """
    if not isinstance(data, dict):
        return None
    resp = data.get("response") if isinstance(data.get("response"), dict) else data
    groups = resp.get("groups")
    if not isinstance(groups, list):
        return None

    pools = {}
    for grp in groups:
        if not isinstance(grp, dict):
            continue
        grp_label = str(grp.get("displayName") or grp.get("name") or grp.get("id") or "")
        for b in grp.get("buckets") or []:
            if not isinstance(b, dict):
                continue
            bid = str(b.get("bucketId") or "")
            rem = _extract_fraction(b)
            if not bid or rem is None:
                continue
            key, family, cadence = _classify_bucket(bid, grp_label, b.get("window"))
            used_pct = round(max(0.0, min(100.0, (1.0 - rem) * 100.0)), 6)
            rem_pct = round(max(0.0, min(100.0, rem * 100.0)), 6)
            pools[key] = {
                "bucketId": bid,
                "groupLabel": grp_label,
                "family": family,
                "cadence": cadence,
                "usedPercent": used_pct,
                "remainingPercent": rem_pct,
                "resetsAt": str(b.get("resetTime") or ""),
                "description": str(b.get("description") or ""),
                "disabled": bool(b.get("disabled") is True),
            }

    return {
        "source": "ls_rpc",
        "billingMode": "subscription" if pools else "unknown",
        "plan": "",
        "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "pools": pools,
        "poolOrder": _order_pool_keys(pools.keys()),
    }


def _ls_post_json(addr, csrf, method, body_bytes, timeout_sec):
    url = f"http://{addr}/exa.language_server_pb.LanguageServerService/{method}"
    req = urllib.request.Request(
        url,
        data=body_bytes,
        headers={
            "Content-Type": "application/json",
            "x-codeium-csrf-token": csrf,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        if resp.status != 200:
            return None
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def fetch_ls_quota(ls_addr=None, csrf_token=None, timeout_sec=4.0, force_refresh=True):
    """Query local Antigravity Language Server RPC RetrieveUserQuotaSummary (+ GetUserStatus if empty)."""
    addr = ls_addr or os.environ.get("ANTIGRAVITY_LS_ADDRESS")
    csrf = csrf_token or os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
    if not addr or not csrf:
        return None
    attempts = (
        [(b'{"forceRefresh":true}', timeout_sec), (b"{}", min(1.0, timeout_sec))]
        if force_refresh
        else [(b"{}", timeout_sec)]
    )
    empty_parsed = None
    for body, req_timeout in attempts:
        try:
            payload = _ls_post_json(addr, csrf, "RetrieveUserQuotaSummary", body, req_timeout)
            parsed = _parse_ls_quota_response(payload)
            if parsed and parsed.get("pools"):
                return parsed
            if parsed is not None:
                empty_parsed = parsed
        except Exception:
            continue

    if empty_parsed is not None:
        try:
            st_payload = _ls_post_json(addr, csrf, "GetUserStatus", b"{}", min(2.0, timeout_sec))
            if isinstance(st_payload, dict):
                tier_id = (
                    ((st_payload.get("userStatus") or {}).get("userTier") or {}).get("id") or ""
                )
                if tier_id == "agy-business-paygo-tier":
                    empty_parsed["billingMode"] = "paygo"
                    empty_parsed["plan"] = str(tier_id)
                elif tier_id:
                    empty_parsed["plan"] = str(tier_id)
        except Exception:
            pass
        return empty_parsed
    return None


def read_sidecar_state(state_path=SIDECAR_STATE_PATH):
    """Return active sidecar runtime info dict if its PID is alive, else None."""
    if not os.path.isfile(state_path):
        return None
    try:
        with open(state_path, "r", encoding="utf-8") as f:
            info = json.load(f)
        pid = int(info.get("pid") or 0)
        port = int(info.get("port") or 0)
        if pid <= 0 or port <= 0:
            return None
        if not is_pid_alive(pid):
            return None
        return info
    except Exception:
        return None


def fetch_sidecar_quota(timeout_sec=2.5, state_path=SIDECAR_STATE_PATH):
    """Fetch live quota from the local UsageMonitor sidecar HTTP bridge."""
    info = read_sidecar_state(state_path=state_path)
    if not info:
        return None
    url = f"http://127.0.0.1:{int(info['port'])}/quota"
    try:
        with urllib.request.urlopen(url, timeout=timeout_sec) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(data, dict) and (
            (isinstance(data.get("pools"), dict) and data["pools"])
            or data.get("billingMode") == "paygo"
        ):
            return data
    except Exception:
        return None
    return None


def fetch_quota_best(timeout_sec=4.0):
    """
    Resolve live Antigravity quota with minimal latency and zero external dependency:
      1. Direct local LS RPC (when ANTIGRAVITY_LS_ADDRESS + CSRF are in env)
      2. Local UsageMonitor sidecar HTTP bridge (http://127.0.0.1:<port>/quota)
    Returns (snap_dict_or_None, elapsed_ms).
    """
    t0 = time.time()
    for fn in (
        lambda: fetch_ls_quota(timeout_sec=min(4.0, timeout_sec)),
        lambda: fetch_sidecar_quota(timeout_sec=min(4.5, timeout_sec)),
    ):
        snap = fn()
        if snap and (snap.get("pools") or snap.get("billingMode") == "paygo"):
            return snap, int(round((time.time() - t0) * 1000))
    return None, int(round((time.time() - t0) * 1000))


_THREAD_LOCKS = {}
_THREAD_LOCKS_GUARD = threading.Lock()


@contextlib.contextmanager
def file_lock(lock_path, timeout_sec=10.0):
    """Cross-platform (POSIX flock / Windows msvcrt) exclusive file + thread lock."""
    abs_lock = os.path.normcase(os.path.abspath(lock_path))
    parent = os.path.dirname(abs_lock)
    if parent:
        os.makedirs(parent, exist_ok=True)

    with _THREAD_LOCKS_GUARD:
        tlock = _THREAD_LOCKS.get(abs_lock)
        if tlock is None:
            tlock = threading.Lock()
            _THREAD_LOCKS[abs_lock] = tlock

    deadline = time.monotonic() + max(0.05, float(timeout_sec))
    if not tlock.acquire(timeout=max(0.05, float(timeout_sec))):
        raise TimeoutError(f"Timed out waiting for thread lock: {abs_lock}")

    lock_f = None
    locked_os = False
    try:
        lock_f = open(abs_lock, "a+b")
        fd = lock_f.fileno()
        if fcntl is not None:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked_os = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for file lock: {abs_lock}")
                    time.sleep(0.02)
        elif os.name == "nt" and msvcrt is not None:
            lock_f.seek(0, os.SEEK_END)
            if lock_f.tell() == 0:
                lock_f.write(b"\0")
                lock_f.flush()
            while True:
                try:
                    lock_f.seek(0)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked_os = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for Windows file lock: {abs_lock}")
                    time.sleep(0.02)
        yield
    finally:
        if lock_f is not None:
            if locked_os:
                try:
                    if fcntl is not None:
                        fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
                    elif os.name == "nt" and msvcrt is not None:
                        lock_f.seek(0)
                        msvcrt.locking(lock_f.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            try:
                lock_f.close()
            except OSError:
                pass
        tlock.release()


def atomic_write_text(path, content, retries=5):
    """Atomically write UTF-8 text via a unique temp file and os.replace (with Win32 retry)."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp_path = os.path.join(
        parent,
        f".{os.path.basename(path)}.tmp.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:6]}",
    )
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(content)
        max_attempts = max(1, int(retries)) if os.name == "nt" else 1
        for attempt in range(max_attempts):
            try:
                os.replace(tmp_path, path)
                return
            except PermissionError:
                if attempt + 1 >= max_attempts:
                    raise
                time.sleep(0.02 * (attempt + 1))
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        raise


def ensure_utf8_stdio():
    """Reconfigure stdout/stderr to UTF-8 with replacement on narrow consoles (e.g., Windows cp1252)."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def safe_print(*args, **kwargs):
    """Print cleanly even on narrow console encodings (such as Windows cp1252) without raising."""
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        sep = kwargs.get("sep", " ")
        end = kwargs.get("end", "\n")
        flush = bool(kwargs.get("flush", False))
        stream = kwargs.get("file") or sys.stdout
        if sep is None:
            sep = " "
        if end is None:
            end = "\n"
        text = sep.join(str(a) for a in args) + end
        enc = getattr(stream, "encoding", None) or "utf-8"
        safe_text = text.encode(enc, errors="replace").decode(enc, errors="replace")
        stream.write(safe_text)
        if flush:
            stream.flush()


_APP_VER_CACHE = {"ts": 0.0, "info": None}
_STARTING_APP_RE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?:\.\d+)?\].*Starting app \(v([^)]+)\)"
)


def _antigravity_main_log_candidates():
    """Return cross-platform candidate paths for Antigravity desktop main.log."""
    cands = []
    if sys.platform == "darwin":
        cands.append(os.path.expanduser("~/Library/Logs/Antigravity/main.log"))
    elif os.name == "nt":
        appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
        cands.append(os.path.join(appdata, "Antigravity", "logs", "main.log"))
    else:
        xdg_cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        cands.append(os.path.join(xdg_cfg, "Antigravity", "logs", "main.log"))
    return cands


def _detect_windows_registry_app_version():
    """Best-effort read-only Antigravity DisplayVersion lookup from Windows Uninstall registry."""
    if os.name != "nt":
        return ""
    try:
        import winreg
    except ImportError:
        return ""
    subkey_path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, subkey_path) as root_key:
                idx = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(root_key, idx)
                    except OSError:
                        break
                    idx += 1
                    try:
                        with winreg.OpenKey(root_key, sub_name) as sub_key:
                            disp_name, _ = winreg.QueryValueEx(sub_key, "DisplayName")
                            if not str(disp_name or "").startswith("Antigravity"):
                                continue
                            disp_ver, _ = winreg.QueryValueEx(sub_key, "DisplayVersion")
                            ver = str(disp_ver or "").strip()
                            if ver:
                                return ver
                    except OSError:
                        continue
        except OSError:
            continue
    return ""


def detect_antigravity_app_version():
    """
    Detect installed Antigravity desktop version & when this version started running locally.
    Cached in memory for 60s; strictly fail-open across macOS/Linux/Windows.
    """
    now = time.time()
    cached = _APP_VER_CACHE.get("info")
    if cached is not None and (now - float(_APP_VER_CACHE.get("ts") or 0.0)) < 60.0:
        return cached

    cur_ver = ""
    if sys.platform == "darwin":
        info_plist = "/Applications/Antigravity.app/Contents/Info.plist"
        if os.path.isfile(info_plist):
            try:
                with open(info_plist, "rb") as f:
                    pl = plistlib.load(f)
                cur_ver = str(
                    pl.get("CFBundleShortVersionString") or pl.get("CFBundleVersion") or ""
                ).strip()
            except Exception:
                cur_ver = ""

    log_entries = []
    for main_log in _antigravity_main_log_candidates():
        if not os.path.isfile(main_log):
            continue
        try:
            with open(main_log, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if "Starting app (v" not in line:
                        continue
                    m = _STARTING_APP_RE.match(line)
                    if m:
                        log_entries.append((m.group(1), m.group(2).strip()))
            if log_entries:
                break
        except Exception:
            continue

    if not cur_ver and log_entries:
        cur_ver = log_entries[-1][1]
    if not cur_ver and os.name == "nt":
        cur_ver = _detect_windows_registry_app_version()

    since_ts = None
    since_iso = ""
    if cur_ver:
        prev_ver = None
        since_str = ""
        for ts_str, ver in log_entries:
            if ver == cur_ver and prev_ver != cur_ver:
                since_str = ts_str
            prev_ver = ver
        if since_str:
            try:
                dt = datetime.strptime(since_str, "%Y-%m-%d %H:%M:%S")
                since_ts = dt.timestamp()
                since_iso = since_str
            except Exception:
                since_ts = None
                since_iso = ""

        if since_ts is None and sys.platform == "darwin" and os.path.exists("/Applications/Antigravity.app"):
            try:
                ct = float(os.stat("/Applications/Antigravity.app").st_ctime)
                since_ts = ct
                since_iso = datetime.fromtimestamp(ct).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                pass

    res = {"version": cur_ver, "sinceTs": since_ts, "sinceIso": since_iso}
    _APP_VER_CACHE["ts"] = now
    _APP_VER_CACHE["info"] = res
    return res


def is_current_app_version_row(row, app_ver_info):
    """Return True when `row` belongs to the currently installed Antigravity app version."""
    if not app_ver_info or not app_ver_info.get("version"):
        return True
    cur_ver = str(app_ver_info["version"]).strip()
    row_ver = str((row or {}).get("appVersion") or "").strip()
    if row_ver:
        return row_ver == cur_ver
    since_ts = app_ver_info.get("sinceTs")
    if since_ts is None:
        return True
    try:
        r_ts = float(
            (row or {}).get("startTs")
            or (row or {}).get("ts")
            or parse_iso_epoch((row or {}).get("endIso"))
            or 0.0
        )
    except (TypeError, ValueError):
        return False
    return r_ts >= float(since_ts)


def repair_mojibake_text(text):
    """
    Safely recover UTF-8 Chinese text mis-decoded as GBK/cp936 on Windows
    (e.g., '鎴戠殑椤圭洰' -> '我的项目', '绀轰緥宸ョ▼' -> '示例工程') via strict round-trip validation.
    Leaves pure ASCII, real existing paths, and valid Chinese text untouched.
    """
    if not text or not isinstance(text, str):
        return text
    if all(ord(ch) < 128 for ch in text):
        return text
    try:
        if os.path.exists(text):
            return text
    except OSError:
        pass
    try:
        raw_gbk = text.encode("gbk")
        rec = raw_gbk.decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
    if not rec or rec == text or len(rec) >= len(text):
        return text
    if not any("\u4e00" <= ch <= "\u9fff" for ch in rec):
        return text
    try:
        if rec.encode("utf-8").decode("gbk") != text:
            return text
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
    return rec

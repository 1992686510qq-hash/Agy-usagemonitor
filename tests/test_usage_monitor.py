#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Comprehensive cross-platform unit tests for Antigravity Usage Monitor (v0.2.1)."""

import hashlib
import importlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
for _p in (SRC_DIR, SCRIPTS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)


class AgyUsageMonitorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = os.path.join(self.tmp.name, "data_runtime")
        self.plugin_dir = os.path.join(self.tmp.name, "plugin")
        self.hooks_path = os.path.join(self.plugin_dir, "hooks.json")
        self.brain_dir = os.path.join(self.tmp.name, "brain")
        self.conv_db_path = os.path.join(self.tmp.name, "conversation_summaries.db")
        self.annotations_dir = os.path.join(self.tmp.name, "annotations")
        self.projects_dir = os.path.join(self.tmp.name, "projects")
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.plugin_dir, exist_ok=True)
        os.makedirs(self.brain_dir, exist_ok=True)

        self._old_env = {
            k: os.environ.get(k)
            for k in (
                "AGY_USAGE_DATA_DIR",
                "AGY_USAGE_PLUGIN_DIR",
                "AGY_HOOKS_JSON_PATH",
                "AGY_BRAIN_DIR",
                "AGY_CONV_DB_PATH",
                "AGY_ANNOTATIONS_DIR",
                "AGY_PROJECTS_DIR",
                "AGY_USAGE_PROJECT_ROOT",
            )
        }
        os.environ["AGY_USAGE_DATA_DIR"] = self.data_dir
        os.environ["AGY_USAGE_PLUGIN_DIR"] = self.plugin_dir
        os.environ["AGY_HOOKS_JSON_PATH"] = self.hooks_path
        os.environ["AGY_BRAIN_DIR"] = self.brain_dir
        os.environ["AGY_CONV_DB_PATH"] = self.conv_db_path
        os.environ["AGY_ANNOTATIONS_DIR"] = self.annotations_dir
        os.environ["AGY_PROJECTS_DIR"] = self.projects_dir
        os.environ["AGY_USAGE_PROJECT_ROOT"] = REPO_ROOT

        for mod_name in (
            "paths",
            "common",
            "agy_monitor",
            "agy_usage",
            "hook",
            "session_telemetry",
            "dashboard_data",
            "dashboard_ui",
            "sidecar_daemon",
        ):
            if mod_name in sys.modules:
                importlib.reload(sys.modules[mod_name])
            else:
                importlib.import_module(mod_name)

        self.paths = sys.modules["paths"]
        self.common = sys.modules["common"]
        self.agy_monitor = sys.modules["agy_monitor"]
        self.agy_usage = sys.modules["agy_usage"]
        self.session_telemetry = sys.modules["session_telemetry"]
        self.dashboard_data = sys.modules["dashboard_data"]
        self.dashboard_ui = sys.modules["dashboard_ui"]
        self.sidecar_daemon = sys.modules["sidecar_daemon"]

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _seed_sample_logs(self):
        now_ts = time.time()
        t1_s = now_ts - 7200.0
        t1_e = now_ts - 7180.0
        t2_s = now_ts - 1800.0
        t2_e = now_ts - 1780.0
        ledger_rows = [
            {
                "ts": t1_e,
                "startTs": t1_s,
                "startIso": datetime.fromtimestamp(t1_s).astimezone().isoformat(timespec="seconds"),
                "endIso": datetime.fromtimestamp(t1_e).astimezone().isoformat(timespec="seconds"),
                "durationSec": 20.0,
                "conversationId": "conv1111",
                "workspace": "ProjA",
                "model": "gemini-4-hydrogen-high",
                "invocations": 2,
                "terminationReason": "NO_TOOL_CALL",
                "status": "ok",
                "tokens": {
                    "input": 10000,
                    "cacheRead": 50000,
                    "output": 1000,
                    "total": 61000,
                    "billedSteps": 2,
                    "compactions": 0,
                },
                "tokenSteps": [],
                "pools": {
                    "gemini_5h": {"start": 10.0, "end": 10.2, "delta": 0.2, "reset": False, "resetsAt": "2099-01-01T18:00:00Z"},
                    "gemini_weekly": {"start": 5.0, "end": 5.05, "delta": 0.05, "reset": False, "resetsAt": "2099-01-07T07:01:45Z"},
                    "claude_gpt_5h": {"start": 0.0, "end": 0.0, "delta": 0.0, "reset": False, "resetsAt": ""},
                    "claude_gpt_weekly": {"start": 1.0, "end": 1.0, "delta": 0.0, "reset": False, "resetsAt": ""},
                },
            },
            {
                "ts": t2_e,
                "startTs": t2_s,
                "startIso": datetime.fromtimestamp(t2_s).astimezone().isoformat(timespec="seconds"),
                "endIso": datetime.fromtimestamp(t2_e).astimezone().isoformat(timespec="seconds"),
                "durationSec": 20.0,
                "conversationId": "conv2222",
                "workspace": "ProjB",
                "model": "gemini-4-hydrogen-high",
                "invocations": 1,
                "terminationReason": "NO_TOOL_CALL",
                "status": "ok",
                "tokens": {
                    "input": 5000,
                    "cacheRead": 20000,
                    "output": 500,
                    "total": 25500,
                    "billedSteps": 1,
                    "compactions": 0,
                },
                "tokenSteps": [],
                "pools": {
                    "gemini_5h": {"start": 10.2, "end": 10.3, "delta": 0.1, "reset": False, "resetsAt": "2099-01-01T18:00:00Z"},
                    "gemini_weekly": {"start": 5.05, "end": 5.075, "delta": 0.025, "reset": False, "resetsAt": "2099-01-07T07:01:45Z"},
                    "claude_gpt_5h": {"start": 0.0, "end": 0.0, "delta": 0.0, "reset": False, "resetsAt": ""},
                    "claude_gpt_weekly": {"start": 1.0, "end": 1.0, "delta": 0.0, "reset": False, "resetsAt": ""},
                },
            },
        ]
        with open(self.paths.LEDGER_PATH, "w", encoding="utf-8") as f:
            for r in ledger_rows:
                f.write(json.dumps(r) + "\n")

        monitor_rows = [
            {
                "ts": t1_e - 10.0,
                "iso": datetime.fromtimestamp(t1_e - 10.0).astimezone().isoformat(timespec="seconds"),
                "ok": True,
                "idleSec": 5.0,
                "localActive": 1,
                "changed": True,
                "g5": 10.2, "gw": 5.05, "c5": 0.0, "cw": 1.0,
                "dg5": 0.2, "dgw": 0.05, "dc5": 0.0, "dcw": 0.0,
                "events": [],
                "resets": {"g5": "2099-01-01T18:00:00Z", "gw": "2099-01-07T07:01:45Z", "c5": "", "cw": ""},
            },
            {
                "ts": t2_e - 10.0,
                "iso": datetime.fromtimestamp(t2_e - 10.0).astimezone().isoformat(timespec="seconds"),
                "ok": True,
                "idleSec": 300.0,
                "localActive": 0,
                "changed": True,
                "g5": 10.3, "gw": 5.10, "c5": 0.0, "cw": 1.25,
                "dg5": 0.1, "dgw": 0.05, "dc5": 0.0, "dcw": 0.25,
                "events": [],
                "resets": {"g5": "2099-01-01T18:00:00Z", "gw": "2099-01-07T07:01:45Z", "c5": "", "cw": ""},
            },
        ]
        with open(self.paths.MONITOR_LOG, "w", encoding="utf-8") as f:
            for r in monitor_rows:
                f.write(json.dumps(r) + "\n")

    def test_atomic_write_cleans_tmp_on_replace_failure(self):
        orig_replace = os.replace

        def fail_replace(_src, _dst):
            raise PermissionError("simulated EPERM")

        os.replace = fail_replace
        try:
            target = os.path.join(self.data_dir, "fail.json")
            with self.assertRaises(PermissionError):
                self.common.atomic_write_text(target, "hello")
        finally:
            os.replace = orig_replace
        leftover = [n for n in os.listdir(self.data_dir) if ".tmp." in n]
        self.assertEqual(leftover, [])

    def test_dynamic_multi_pool_and_argon_and_paygo_parsing(self):
        import urllib.request

        sample = {
            "response": {
                "groups": [
                    {
                        "displayName": "Gemini",
                        "buckets": [
                            {"bucketId": "gemini-5h", "remainingFraction": 0.875, "resetTime": "2026-11-20T12:51:16Z"},
                            {"bucketId": "gemini-weekly", "remaining": {"remainingFraction": "0.9125"}, "resetTime": "2026-11-25T00:35:06Z"},
                        ],
                    },
                    {
                        "displayName": "Argon",
                        "buckets": [
                            {"bucketId": "gemini-argon-wtu-weekly", "remainingFraction": 0.6, "resetTime": "2026-11-25T00:35:06Z"},
                        ],
                    },
                    {
                        "displayName": "Claude / GPT",
                        "buckets": [
                            {"bucketId": "3p-weekly", "remainingFraction": 0.95, "resetTime": "2026-11-26T09:38:27Z"},
                            {"bucketId": "custom-bonus-daily", "window": "weekly", "remainingFraction": 0.5, "resetTime": ""},
                        ],
                    },
                ]
            }
        }
        parsed = self.common._parse_ls_quota_response(sample)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["billingMode"], "subscription")
        self.assertIn("gemini_argon_weekly", parsed["pools"])
        self.assertAlmostEqual(parsed["pools"]["gemini_argon_weekly"]["usedPercent"], 40.0, places=4)
        self.assertAlmostEqual(parsed["pools"]["gemini_weekly"]["usedPercent"], 8.75, places=4)
        self.assertIn("custom_bonus_daily", parsed["pools"])
        self.assertEqual(parsed["pools"]["custom_bonus_daily"]["cadence"], "weekly")
        self.assertNotIn("claude_gpt_5h", parsed["pools"])

        # Pay-As-You-Go detection via GetUserStatus fallback when groups == []
        calls = []

        class _Resp:
            def __init__(self, obj):
                self._b = json.dumps(obj).encode("utf-8")
                self.status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return self._b

        def fake_urlopen(req, timeout=0):
            calls.append(req.full_url)
            if "GetUserStatus" in req.full_url:
                return _Resp({"userStatus": {"userTier": {"id": "agy-business-paygo-tier"}}})
            return _Resp({"response": {"groups": []}})

        with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
            snap = self.common.fetch_ls_quota(ls_addr="127.0.0.1:9999", csrf_token="tok", timeout_sec=2.0)

        self.assertIsNotNone(snap)
        self.assertEqual(snap["billingMode"], "paygo")
        self.assertEqual(snap["pools"], {})
        self.assertTrue(any("GetUserStatus" in u for u in calls))

    def test_fetch_ls_quota_sends_force_refresh_and_fallbacks(self):
        import urllib.request

        seen_bodies = []
        sample_resp = {
            "response": {
                "groups": [
                    {"buckets": [{"bucketId": "gemini-weekly", "remainingFraction": 0.9, "resetTime": ""}]}
                ]
            }
        }

        class _FakeResp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(sample_resp).encode("utf-8")

        def fake_urlopen(req, timeout=0):
            seen_bodies.append(req.data)
            if len(seen_bodies) == 1:
                raise RuntimeError("simulated forceRefresh error")
            return _FakeResp()

        with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
            snap = self.common.fetch_ls_quota(ls_addr="127.0.0.1:9999", csrf_token="tok", timeout_sec=2.0)

        self.assertIsNotNone(snap)
        self.assertEqual(seen_bodies, [b'{"forceRefresh":true}', b"{}"])
        self.assertAlmostEqual(snap["pools"]["gemini_weekly"]["usedPercent"], 10.0, places=5)

    def test_monitor_ignores_stale_backward_resets_at_flaps(self):
        rows = [
            {
                "iso": "2026-11-18T07:27:00+08:00",
                "ok": True,
                "idleSec": 1000.0,
                "localActive": 0,
                "g5": 0.0, "gw": 18.49, "c5": 0.0, "cw": 28.38,
                "events": [],
                "resets": {"g5": "2026-11-18T04:27:00Z", "gw": "2026-11-22T07:01:45Z", "c5": "2026-11-18T04:27:00Z", "cw": "2026-11-22T14:42:02Z"},
            },
            {
                "iso": "2026-11-18T07:28:00+08:00",
                "ok": True,
                "idleSec": 1060.0,
                "localActive": 0,
                "g5": 0.0, "gw": 0.0, "c5": 0.0, "cw": 0.0,
                "events": ["reset:gw", "reset:cw"],
                "resets": {"g5": "2026-11-18T04:28:00Z", "gw": "2026-11-24T23:28:00Z", "c5": "2026-11-18T04:28:00Z", "cw": "2026-11-24T23:28:00Z"},
            },
            {
                "iso": "2026-11-18T07:29:00+08:00",
                "ok": True,
                "idleSec": 1120.0,
                "localActive": 0,
                "g5": 0.0, "gw": 18.49, "c5": 0.0, "cw": 28.38,
                "events": ["reset:gw", "reset:cw"],
                "resets": {"g5": "2026-11-18T04:29:00Z", "gw": "2026-11-22T07:01:45Z", "c5": "2026-11-18T04:29:00Z", "cw": "2026-11-22T14:42:02Z"},
            },
            {
                "iso": "2026-11-18T08:35:00+08:00",
                "ok": True,
                "idleSec": 5000.0,
                "localActive": 0,
                "g5": 1.0, "gw": 1.0, "c5": 0.0, "cw": 0.0,
                "events": ["reset:g5", "reset:gw"],
                "resets": {"g5": "2026-11-18T05:35:00Z", "gw": "2026-11-25T00:35:00Z", "c5": "2026-11-18T05:35:00Z", "cw": "2026-11-25T00:35:00Z"},
            },
        ]
        s = self.agy_monitor.summarize_monitor_rows(rows)
        self.assertAlmostEqual(s["idle_gw_up"], 1.0, places=5)
        self.assertAlmostEqual(s["idle_cw_up"], 0.0, places=5)
        self.assertEqual(s["reset_counts"]["gw"], 1)
        self.assertEqual(s["reset_counts"]["cw"], 1)

    def test_denoiser_erases_phantom_pulse_and_rollback_without_stealing_local(self):
        rows = [
            {
                "ts": 1794958000.0, "iso": "2026-11-18T08:34:00+08:00", "ok": True, "idleSec": 40000.0, "localActive": 0,
                "g5": 0.0, "gw": 0.0, "c5": 0.0, "cw": 0.0, "events": [],
                "resets": {"g5": "2026-11-18T05:34:00Z", "gw": "2026-11-25T00:34:00Z", "c5": "", "cw": ""},
            },
            {
                "ts": 1794958060.0, "iso": "2026-11-18T08:35:00+08:00", "ok": True, "idleSec": 40060.0, "localActive": 0,
                "g5": 1.001334, "gw": 1.00033, "c5": 0.0, "cw": 0.0, "events": ["reset:g5", "reset:gw"],
                "resets": {"g5": "2026-11-18T05:35:06Z", "gw": "2026-11-25T00:35:06Z", "c5": "", "cw": ""},
            },
            {
                "ts": 1794958900.0, "iso": "2026-11-18T08:49:00+08:00", "ok": True, "idleSec": 40900.0, "localActive": 0,
                "g5": 2.00267, "gw": 2.00066, "c5": 0.0, "cw": 0.0, "events": [],
                "resets": {"g5": "2026-11-18T05:35:06Z", "gw": "2026-11-25T00:35:06Z", "c5": "", "cw": ""},
            },
            {
                "ts": 1794963120.0, "iso": "2026-11-18T09:59:00+08:00", "ok": True, "idleSec": 45120.0, "localActive": 0,
                "g5": 0.86611, "gw": 0.21653, "c5": 0.0, "cw": 0.0, "events": ["rollback:g5(-0.5081%)", "rollback:gw(-0.8770%)"],
                "resets": {"g5": "2026-11-18T05:35:06Z", "gw": "2026-11-25T00:35:06Z", "c5": "", "cw": ""},
            },
            {
                "ts": 1794972000.0, "iso": "2026-11-18T12:27:00+08:00", "ok": True, "idleSec": 5.0, "localActive": 1,
                "g5": 2.0, "gw": 0.50, "c5": 0.0, "cw": 0.0, "events": [],
                "resets": {"g5": "2026-11-18T05:35:06Z", "gw": "2026-11-25T00:35:06Z", "c5": "", "cw": ""},
            },
        ]
        s = self.agy_monitor.summarize_monitor_rows(rows)
        self.assertAlmostEqual(s["idle_gw_up"], 0.21653, places=5)
        self.assertAlmostEqual(s["active_gw_up"], 0.50 - 0.21653, places=5)
        self.assertAlmostEqual(s["pool_up"]["gw"], 0.50, places=5)

    def test_denoiser_repairs_isolated_downward_dip(self):
        base_ts = 1794900000.0
        vals = [10.0, 10.2, 9.5, 10.2, 10.3]
        rows = [
            {
                "ts": base_ts + i * 60.0,
                "iso": f"2026-11-18T01:0{i}:00+08:00",
                "ok": True,
                "idleSec": 5.0,
                "localActive": 1,
                "g5": v * 4.0, "gw": v, "c5": 0.0, "cw": 0.0,
                "events": [],
                "resets": {"g5": "2026-11-18T00:00:00Z", "gw": "2026-11-25T00:00:00Z", "c5": "", "cw": ""},
            }
            for i, v in enumerate(vals)
        ]
        s = self.agy_monitor.summarize_monitor_rows(rows)
        self.assertAlmostEqual(s["pool_up"]["gw"], 0.3, places=5)

    def test_cross_day_continuous_attribution_captures_sleep_offline(self):
        ts_21 = datetime(2026, 11, 21, 23, 1, 0).timestamp()
        ts_22 = datetime(2026, 11, 22, 16, 48, 0).timestamp()
        rows = [
            {
                "ts": ts_21, "iso": "2026-11-21T23:01:00+08:00", "ok": True, "idleSec": 15000.0, "localActive": 0,
                "g5": 28.53, "gw": 7.88, "c5": 0.0, "cw": 100.0, "events": [],
                "resets": {"g5": "2026-11-21T15:38:38Z", "gw": "2026-11-28T10:38:38Z", "c5": "", "cw": "2026-11-26T09:38:27Z"},
            },
            {
                "ts": ts_22, "iso": "2026-11-22T16:48:00+08:00", "ok": True, "idleSec": 79560.0, "localActive": 0,
                "g5": 15.87, "gw": 26.53, "c5": 0.0, "cw": 100.0, "events": [],
                "resets": {"g5": "2026-11-22T13:15:57Z", "gw": "2026-11-28T10:38:38Z", "c5": "", "cw": "2026-11-26T09:38:27Z"},
            },
        ]
        day22_start = datetime(2026, 11, 22, 0, 0, 0).timestamp()
        day22_end = datetime(2026, 11, 23, 0, 0, 0).timestamp()
        s22 = self.agy_monitor.summarize_monitor_rows(
            [rows[1]], all_rows=rows, since_ts=day22_start, until_ts=day22_end
        )
        self.assertAlmostEqual(s22["offline_gw_up"], 18.65, places=4)
        self.assertAlmostEqual(s22["idle_gw_up"], 18.65, places=4)

    def test_external_bursts_bridges_clamped_plateau_clusters(self):
        def _mk(ts, iso, g5, gw, raw_gw, dg5, dgw, idle=False):
            return {
                "ts": ts, "iso": iso, "g5": g5, "gw": gw, "raw_gw": raw_gw,
                "c5": 0.0, "cw": 0.0, "dg5": dg5, "dgw": dgw, "dc5": 0.0, "dcw": 0.0,
                "pool_gaps": {"gw": 60.0, "cw": 60.0},
                "window_resets": {"g5": False, "gw": False, "c5": False, "cw": False},
                "idle": idle, "gap_sec": 60.0,
            }

        clean_rows = [
            _mk(1000.0, "2026-11-23T12:54:00+08:00", 0.60, 34.19, 34.19, 0.60, 0.15, idle=False),
            _mk(1120.0, "2026-11-23T12:56:00+08:00", 1.00, 34.56, 35.04, 0.40, 0.37, idle=False),
            _mk(1240.0, "2026-11-23T12:58:00+08:00", 1.80, 34.56, 34.65, 0.00, 0.00, idle=True),
            _mk(1360.0, "2026-11-23T13:08:00+08:00", 1.96, 34.56, 34.65, 0.16, 0.00, idle=False),
            _mk(1420.0, "2026-11-23T13:09:00+08:00", 2.06, 34.56, 35.43, 0.10, 0.00, idle=False),
            _mk(1480.0, "2026-11-23T13:10:00+08:00", 2.06, 34.56, 34.56, 0.00, 0.00, idle=True),
        ]
        ledger_rows = [
            {
                "ts": 1110.0, "startTs": 1000.0, "model": "gemini-4-hydrogen-high", "status": "ok",
                "tokens": {"input": 112000, "cacheRead": 0, "output": 0, "billedSteps": 1},
            },
            {
                "ts": 1410.0, "startTs": 1360.0, "model": "gemini-4-hydrogen-high", "status": "ok",
                "tokens": {"input": 96000, "cacheRead": 0, "output": 0, "billedSteps": 1},
            },
        ]
        rates = {"gemini-4-hydrogen-high": 2.5}
        self.assertEqual(
            self.dashboard_data._build_external_bursts(clean_rows, ledger_rows, weekly_rates=rates),
            [],
        )

        unclamped = [dict(r) for r in clean_rows]
        unclamped[1]["raw_gw"] = unclamped[1]["gw"]
        bursts_unclamped = self.dashboard_data._build_external_bursts(unclamped, ledger_rows, weekly_rates=rates)
        self.assertEqual(len(bursts_unclamped), 1)
        self.assertTrue(bursts_unclamped[0]["hasConcurrent"])
        self.assertAlmostEqual(bursts_unclamped[0]["concurrentGwDelta"], 0.24, places=2)

    def test_dynamic_five_h_to_weekly_ratio_calibration(self):
        # Simulate a non-Ultra 5:1 subscription tier (5h delta = 5x weekly delta) + weekly-only pool
        rows_5to1 = []
        base_ts = 1795400000.0
        for i in range(4):
            s = base_ts + i * 300.0
            e = s + 20.0
            rows_5to1.append(
                {
                    "ts": e,
                    "startTs": s,
                    "startIso": datetime.fromtimestamp(s).astimezone().isoformat(timespec="seconds"),
                    "endIso": datetime.fromtimestamp(e).astimezone().isoformat(timespec="seconds"),
                    "model": "gemini-4-hydrogen-high",
                    "status": "ok",
                    "invocations": 1,
                    "tokens": {"input": 100000, "cacheRead": 0, "output": 0, "billedSteps": 1},
                    "pools": {
                        "gemini_5h": {"start": i * 0.5, "end": (i + 1) * 0.5, "delta": 0.5, "reset": False, "resetsAt": "2099-01-01T12:00:00Z"},
                        "gemini_weekly": {"start": i * 0.1, "end": (i + 1) * 0.1, "delta": 0.1, "reset": False, "resetsAt": "2099-01-07T00:00:00Z"},
                    },
                }
            )
        self.agy_usage.annotate_pool_anomalies(rows_5to1)
        ratio, n_s, cal_ok = self.agy_usage.estimate_five_h_ratio(rows_5to1, pool="gemini")
        self.assertTrue(cal_ok)
        self.assertEqual(n_s, 4)
        self.assertAlmostEqual(ratio, 5.0, places=3)

        ov, cl = self.agy_usage.build_overlap_clusters(rows_5to1)
        rates, _ = self.agy_usage.calibrate_weekly_model_rates(rows_5to1, ov, cl)
        # 0.5% 5h * (1/5) = 0.10% weekly per 0.1M eqIn -> 1.00% / 1M EqIn!
        self.assertAlmostEqual(rates["gemini-4-hydrogen-high"], 1.0, places=4)

        # Weekly-only turn (missing gemini_5h pool) calibrates directly from weekly delta
        weekly_only_row = {
            "ts": base_ts + 2000.0,
            "startTs": base_ts + 1980.0,
            "model": "gemini-4-neon-high",
            "status": "ok",
            "invocations": 1,
            "tokens": {"input": 200000, "cacheRead": 0, "output": 0, "billedSteps": 1},
            "pools": {
                "gemini_weekly": {"start": 1.0, "end": 1.4, "delta": 0.4, "reset": False, "resetsAt": "2099-01-07T00:00:00Z"},
            },
        }
        self.agy_usage.annotate_pool_anomalies([weekly_only_row])
        ov2, cl2 = self.agy_usage.build_overlap_clusters([weekly_only_row])
        rates2, _ = self.agy_usage.calibrate_weekly_model_rates([weekly_only_row], ov2, cl2)
        self.assertAlmostEqual(rates2["gemini-4-neon-high"], 2.0, places=4)

    def test_per_step_model_and_quiet_window_golden_calibration(self):
        tp = os.path.join(self.tmp.name, "transcript_hybrid.jsonl")
        entries = [
            {"step_index": 10, "type": "PLANNER_RESPONSE", "created_at": "2026-11-22T10:00:05Z", "model": "gemini-4-neon-xhigh", "input_tokens": 100000, "cache_read_tokens": 0, "output_tokens": 0},
            {"step_index": 11, "type": "PLANNER_RESPONSE", "created_at": "2026-11-22T10:00:15Z", "model": "gemini-4-hydrogen-high", "input_tokens": 200000, "cache_read_tokens": 0, "output_tokens": 0},
        ]
        with open(tp, "w", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")

        hook_mod = sys.modules["hook"]
        summary, steps = hook_mod.collect_turn_tokens(tp, start_step_index=9)
        self.assertEqual(summary["models"], ["gemini-4-hydrogen-high", "gemini-4-neon-xhigh"])
        self.assertEqual(steps[0]["model"], "gemini-4-neon-xhigh")

        t0 = datetime(2026, 11, 22, 11, 0, 0).timestamp()
        t_mix_s = t0 + 900.0
        t_mix_e = t_mix_s + 20.0
        mon_rows = [
            {"ts": t0 - 120.0, "ok": True, "g5": 4.0, "gw": 1.0, "c5": 0.0, "cw": 0.0, "resets": {"g5": "r1", "gw": "w1"}},
            {"ts": t0 - 60.0, "ok": True, "g5": 4.0, "gw": 1.0, "c5": 0.0, "cw": 0.0, "resets": {"g5": "r1", "gw": "w1"}},
            {"ts": t0 + 60.0, "ok": True, "g5": 4.2, "gw": 1.05, "c5": 0.0, "cw": 0.0, "resets": {"g5": "r1", "gw": "w1"}},
            {"ts": t0 + 120.0, "ok": True, "g5": 4.2, "gw": 1.05, "c5": 0.0, "cw": 0.0, "resets": {"g5": "r1", "gw": "w1"}},
            {"ts": t_mix_s - 120.0, "ok": True, "g5": 4.2, "gw": 1.05, "c5": 0.0, "cw": 0.0, "resets": {"g5": "r1", "gw": "w1"}},
            {"ts": t_mix_s - 60.0, "ok": True, "g5": 4.2, "gw": 1.05, "c5": 0.0, "cw": 0.0, "resets": {"g5": "r1", "gw": "w1"}},
            {"ts": t_mix_e + 60.0, "ok": True, "g5": 4.8, "gw": 1.20, "c5": 0.0, "cw": 0.0, "resets": {"g5": "r1", "gw": "w1"}},
            {"ts": t_mix_e + 120.0, "ok": True, "g5": 4.8, "gw": 1.20, "c5": 0.0, "cw": 0.0, "resets": {"g5": "r1", "gw": "w1"}},
        ]
        solo_golden = {
            "ts": t0 + 20.0, "startTs": t0, "model": "gemini-4-hydrogen-high", "status": "ok",
            "tokens": {"input": 200000, "cacheRead": 0, "output": 0, "billedSteps": 1, "searchWebCalls": 0, "errorSteps": 0},
            "tokenSteps": [{"step": 1, "model": "gemini-4-hydrogen-high", "in": 200000, "cache": 0, "out": 0}],
            "pools": {
                "gemini_5h": {"start": 4.0, "end": 4.2, "delta": 0.2, "reset": False, "resetsAt": "r1"},
                "gemini_weekly": {"start": 1.0, "end": 1.05, "delta": 0.05, "reset": False, "resetsAt": "w1"},
            },
        }
        mixed_golden = {
            "ts": t_mix_e, "startTs": t_mix_s, "model": "gemini-4-hydrogen-high", "status": "ok",
            "tokens": {"input": 300000, "cacheRead": 0, "output": 0, "billedSteps": 2, "searchWebCalls": 0, "errorSteps": 0},
            "tokenSteps": [
                {"step": 10, "model": "gemini-4-neon-xhigh", "in": 200000, "cache": 0, "out": 0},
                {"step": 11, "model": "gemini-4-hydrogen-high", "in": 200000, "cache": 0, "out": 0},
            ],
            "pools": {
                "gemini_5h": {"start": 4.2, "end": 4.8, "delta": 0.6, "reset": False, "resetsAt": "r1"},
                "gemini_weekly": {"start": 1.05, "end": 1.20, "delta": 0.15, "reset": False, "resetsAt": "w1"},
            },
        }
        rows = [solo_golden, mixed_golden]
        self.agy_usage.annotate_pool_anomalies(rows)
        ov, cl = self.agy_usage.build_overlap_clusters(rows)
        rates, _ = self.agy_usage.calibrate_weekly_model_rates(rows, ov, cl, monitor_rows=mon_rows)
        self.assertAlmostEqual(rates["gemini-4-hydrogen-high"], 0.25, places=4)
        self.assertAlmostEqual(rates["gemini-4-neon-xhigh"], 0.50, places=4)

    def test_backfill_enriches_existing_steps_losslessly(self):
        brain_tmp = os.path.join(self.tmp.name, "brain")
        conv_dir = os.path.join(brain_tmp, "abcd1234-9999-0000-1111-222233334444", ".system_generated", "logs")
        os.makedirs(conv_dir, exist_ok=True)
        with open(os.path.join(conv_dir, "transcript.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"step_index": 10, "type": "PLANNER_RESPONSE", "status": "DONE", "model": "gemini-4-neon-xhigh", "tool_calls": [{"name": "search_web"}]}) + "\n")
            f.write(json.dumps({"step_index": 11, "type": "PLANNER_RESPONSE", "status": "DONE", "model": "gemini-4-hydrogen-high", "tool_calls": []}) + "\n")

        legacy_row = {
            "ts": 1795300000.0, "startTs": 1795299980.0, "conversationId": "abcd1234",
            "model": "gemini-4-hydrogen-high", "status": "ok",
            "tokens": {"input": 12345, "cacheRead": 67890, "output": 1111, "total": 81346, "billedSteps": 2, "stepStart": 10, "stepEnd": 12},
            "tokenSteps": [
                {"step": 10, "in": 10000, "cache": 50000, "out": 500},
                {"step": 11, "in": 2345, "cache": 17890, "out": 611},
            ],
            "pools": {},
        }
        with open(self.paths.LEDGER_PATH, "w", encoding="utf-8") as f:
            f.write(json.dumps(legacy_row) + "\n")

        old_brain = self.agy_usage.BRAIN_DIR
        self.agy_usage.BRAIN_DIR = brain_tmp
        try:
            self.agy_usage.run_backfill()
        finally:
            self.agy_usage.BRAIN_DIR = old_brain

        loaded = self.agy_usage.load_entries()
        self.assertEqual(loaded[0]["tokens"]["input"], 12345)
        self.assertEqual(loaded[0]["tokens"]["models"], ["gemini-4-hydrogen-high", "gemini-4-neon-xhigh"])
        self.assertEqual(loaded[0]["tokens"]["searchWebCalls"], 1)
        self.assertEqual(loaded[0]["tokenSteps"][0]["model"], "gemini-4-neon-xhigh")

    def test_recent_changes_excludes_denoised_zero_noise_and_bilingual_ui(self):
        self._seed_sample_logs()
        now_ts = time.time()
        base_ts = now_ts - 600.0
        recs = [
            {
                "ts": base_ts, "iso": datetime.fromtimestamp(base_ts).astimezone().isoformat(timespec="seconds"),
                "ok": True, "idleSec": 10.0, "localActive": 1, "g5": 1.0, "gw": 10.0, "c5": 0.0, "cw": 5.0,
                "dg5": 0.0, "dgw": 0.0, "dc5": 0.0, "dcw": 0.0, "events": [],
                "resets": {"g5": "2099-01-01T00:00:00Z", "gw": "2099-01-07T00:00:00Z", "c5": "", "cw": ""},
            },
            {
                "ts": base_ts + 60.0, "iso": datetime.fromtimestamp(base_ts + 60.0).astimezone().isoformat(timespec="seconds"),
                "ok": True, "idleSec": 300.0, "localActive": 0, "g5": 1.75, "gw": 10.75, "c5": 0.0, "cw": 5.0,
                "dg5": 0.75, "dgw": 0.75, "dc5": 0.0, "dcw": 0.0, "events": [],
                "resets": {"g5": "2099-01-01T00:00:00Z", "gw": "2099-01-07T00:00:00Z", "c5": "", "cw": ""},
            },
            {
                "ts": base_ts + 120.0, "iso": datetime.fromtimestamp(base_ts + 120.0).astimezone().isoformat(timespec="seconds"),
                "ok": True, "idleSec": 360.0, "localActive": 0, "g5": 1.0, "gw": 10.0, "c5": 0.0, "cw": 5.0,
                "dg5": -0.75, "dgw": -0.75, "dc5": 0.0, "dcw": 0.0, "events": ["rollback:g5", "rollback:gw"],
                "resets": {"g5": "2099-01-01T00:00:00Z", "gw": "2099-01-07T00:00:00Z", "c5": "", "cw": ""},
            },
            {
                "ts": base_ts + 180.0, "iso": datetime.fromtimestamp(base_ts + 180.0).astimezone().isoformat(timespec="seconds"),
                "ok": True, "idleSec": 5.0, "localActive": 1, "g5": 1.40, "gw": 10.10, "c5": 0.0, "cw": 5.0,
                "dg5": 0.40, "dgw": 0.10, "dc5": 0.0, "dcw": 0.0, "events": [],
                "resets": {"g5": "2099-01-01T00:00:00Z", "gw": "2099-01-07T00:00:00Z", "c5": "", "cw": ""},
            },
        ]
        with open(self.paths.MONITOR_LOG, "w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r) + "\n")

        payload = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)
        chgs = payload["monitor"]["recentChanges"]
        self.assertEqual(len(chgs), 1)
        self.assertAlmostEqual(chgs[0]["dgw"], 0.10, places=4)
        self.assertIn("diagnostics", payload)
        self.assertEqual(payload["diagnostics"]["version"], "0.3.1")

        # Verify in-memory summary generation writes zero files
        before_files = set(os.listdir(self.data_dir))
        for lang in ("zh-CN", "en"):
            res = self.dashboard_data.perform_action("export_summary", {"lang": lang})
            self.assertTrue(res["ok"])
            self.assertIn("0.3.1", res["content"])
        self.assertEqual(set(os.listdir(self.data_dir)), before_files)

        # Verify bilingual UI markers & zero host CSS regressions
        html = self.dashboard_ui.DASHBOARD_HTML
        self.assertNotIn("var(--muted)", html)
        self.assertNotIn('preserveAspectRatio="none"', html)
        for token in ("rem.toFixed(3)", "fmtNegDelta(r.dg5)", "Remaining Quota", "当前剩余额度", "paygoNotice"):
            self.assertIn(token, html)

    def test_sidecar_hot_reload_cascades_upstream_to_downstream(self):
        sidecar_daemon = sys.modules["sidecar_daemon"]
        sidecar_daemon._maybe_reload_web_modules(force=True)
        sidecar_daemon._WEB_MTIMES["agy_usage"] -= 10.0

        reloaded_names = []

        def _fake_reload(mod):
            reloaded_names.append(mod.__name__)
            return mod

        with mock.patch("sidecar_daemon.importlib.reload", side_effect=_fake_reload):
            sidecar_daemon._maybe_reload_web_modules(force=True)

        self.assertEqual(reloaded_names, ["agy_usage", "session_telemetry", "dashboard_data"])
        self.assertNotIn("dashboard_ui", reloaded_names)

    def test_manage_install_uninstall_and_package_roundtrip(self):
        import manage

        p_dir = os.path.join(self.tmp.name, "installed_plugin")
        cli_dst = os.path.join(self.tmp.name, "bin", "agy-usage")
        info = manage.install_plugin(plugin_dir=p_dir, with_cli=True, cli_path=cli_dst)

        self.assertTrue(os.path.isfile(os.path.join(p_dir, "plugin.json")))
        self.assertTrue(os.path.isfile(os.path.join(p_dir, "logo.svg")))
        self.assertTrue(os.path.isfile(os.path.join(p_dir, "hooks.json")))
        self.assertTrue(os.path.isfile(os.path.join(p_dir, "skills", "agy-usage", "SKILL.md")))
        self.assertTrue(os.path.isfile(os.path.join(p_dir, "sidecars", "usage_monitor_daemon", "sidecar.json")))
        self.assertTrue(os.path.isfile(os.path.join(p_dir, "sidecars", "usage_monitor_daemon", "sidecar_daemon.py")))
        self.assertTrue(os.path.isfile(info["cliPath"]))

        # Preserve hook disabled state across upgrade/reinstall
        with open(os.path.join(p_dir, "hooks.json"), "r", encoding="utf-8") as f:
            hcfg = json.load(f)
        hcfg["antigravity-quota-tracker"]["enabled"] = False
        with open(os.path.join(p_dir, "hooks.json"), "w", encoding="utf-8") as f:
            json.dump(hcfg, f)

        reinstall = manage.install_plugin(plugin_dir=p_dir, with_cli=False)
        self.assertFalse(reinstall["hookEnabled"])
        with open(os.path.join(p_dir, "hooks.json"), "r", encoding="utf-8") as f:
            self.assertFalse(json.load(f)["antigravity-quota-tracker"]["enabled"])

        # Test release packaging + sha256 verification
        pkg_dir = os.path.join(self.tmp.name, "dist_out")
        pkg = manage.package_release(out_dir=pkg_dir)
        self.assertTrue(os.path.isfile(pkg["zipPath"]))
        self.assertTrue(os.path.isfile(pkg["sha256Path"]))
        with zipfile.ZipFile(pkg["zipPath"], "r") as zf:
            names = set(zf.namelist())
            self.assertIn("agy-usagemonitor-0.3.1/src/sidecar_daemon.py", names)
            self.assertIn("agy-usagemonitor-0.3.1/scripts/manage.py", names)
            self.assertIn("agy-usagemonitor-0.3.1/plugin/plugin.json", names)

        h = hashlib.sha256()
        with open(pkg["zipPath"], "rb") as f:
            h.update(f.read())
        self.assertEqual(h.hexdigest(), pkg["sha256"])

        # Test uninstall removes plugin while preserving DATA_DIR
        self._seed_sample_logs()
        un = manage.uninstall_plugin(plugin_dir=p_dir, purge_data=False, cli_path=cli_dst)
        self.assertTrue(un["removedPlugin"])
        self.assertTrue(un["removedCli"])
        self.assertFalse(un["removedData"])
        self.assertFalse(os.path.exists(p_dir))
        self.assertTrue(os.path.isfile(self.paths.LEDGER_PATH))

    def test_cold_start_rate_presets_and_local_override(self):
        # 1. Default preset is 'none' (no hardcoded rates injected, read-only)
        self.assertEqual(self.agy_usage.get_rate_preset(), "none")
        self.assertFalse(os.path.exists(self.paths.CONFIG_PATH))
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-4-carbon-medium", {}, "none"), (None, False, ""))

        # 2. Ultra 5x priors: carbon/neon/hydrogen/orchestrator only; argon & 3p remain None
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-4-carbon-medium", {}, "ultra_5x"), (2.0, True, "preset:ultra_5x"))
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-pro-orchestrator", {}, "ultra_5x"), (1.0, True, "preset:ultra_5x"))
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-4-neon-high", {}, "ultra_5x"), (0.5, True, "preset:ultra_5x"))
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-4-hydrogen-high", {}, "ultra_5x"), (0.25, True, "preset:ultra_5x"))
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-flash-worker-agy", {}, "ultra_5x"), (0.25, True, "preset:ultra_5x"))
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-4-argon-high", {}, "ultra_5x"), (None, False, ""))
        self.assertEqual(self.agy_usage.resolve_model_rate("claude-4-sonnet", {}, "ultra_5x"), (None, False, ""))

        # 3. Ultra 20x scales weekly % per 1M EqIn by 0.25 (4x pool capacity)
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-4-carbon-medium", {}, "ultra_20x"), (0.5, True, "preset:ultra_20x"))
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-4-neon-medium", {}, "ultra_20x"), (0.125, True, "preset:ultra_20x"))
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-4-hydrogen-xhigh", {}, "ultra_20x"), (0.0625, True, "preset:ultra_20x"))
        self.assertEqual(self.agy_usage.resolve_model_rate("gemini-4-argon-medium", {}, "ultra_20x"), (None, False, ""))

        # 4. Local exact & same-family calibrated rates always override preset priors
        local_rates = {"gemini-4-hydrogen-high": 0.30, "gemini-4-neon-high": 0.55}
        self.assertEqual(
            self.agy_usage.resolve_model_rate("gemini-4-hydrogen-high", local_rates, "ultra_5x"),
            (0.30, False, "gemini-4-hydrogen-high"),
        )
        self.assertEqual(
            self.agy_usage.resolve_model_rate("gemini-4-neon-xhigh", local_rates, "ultra_5x"),
            (0.55, True, "gemini-4-neon-high"),
        )
        self.assertEqual(
            self.agy_usage.resolve_model_rate("gemini-4-carbon-medium", local_rates, "ultra_5x"),
            (2.0, True, "preset:ultra_5x"),
        )

        # 5. Dashboard action persists preset & reflects in payload + HTML
        bad_res = self.dashboard_data.perform_action("set_preset", {"preset": "pro_tier"})
        self.assertFalse(bad_res["ok"])

        self._seed_sample_logs()
        with open(self.paths.LEDGER_PATH, "a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "ts": time.time() - 600.0,
                        "startTs": time.time() - 620.0,
                        "startIso": datetime.fromtimestamp(time.time() - 620.0).astimezone().isoformat(timespec="seconds"),
                        "endIso": datetime.fromtimestamp(time.time() - 600.0).astimezone().isoformat(timespec="seconds"),
                        "model": "gemini-4-carbon-medium",
                        "status": "ok",
                        "invocations": 1,
                        "tokens": {"input": 100000, "cacheRead": 0, "output": 0, "billedSteps": 1},
                        "pools": {},
                    }
                )
                + "\n"
            )

        ok_res = self.dashboard_data.perform_action("set_preset", {"preset": "ultra_20x"})
        self.assertTrue(ok_res["ok"])
        self.assertEqual(self.agy_usage.get_rate_preset(), "ultra_20x")

        payload = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)
        self.assertEqual(payload["ratePreset"], "ultra_20x")
        self.assertEqual(payload["diagnostics"]["ratePreset"], "ultra_20x")
        carbon_row = next(m for m in payload["models"] if m["model"] == "gemini-4-carbon-medium")
        self.assertEqual(carbon_row["rateKind"], "preset")
        self.assertAlmostEqual(carbon_row["rateWeekly"], 0.5, places=4)
        self.assertAlmostEqual(carbon_row["estGw"], 0.05, places=4)

        html = self.dashboard_ui.DASHBOARD_HTML
        self.assertIn("presetSelect", html)
        self.assertIn("set_preset", html)

    def test_pass15_gemini_prereservation_pairing_and_weekly_only_guard(self):
        # Delayed >2h rollback should restore settled real spend back to its active origin ticks,
        # erase 1-tick exact bounces, and skip weekly-only segments without a 5h pool.
        base_ts = 1795500000.0
        resets_ok = {"g5": "2099-01-01T14:00:00Z", "gw": "2099-01-07T07:00:00Z", "c5": "", "cw": ""}
        rows = [
            {"ts": base_ts + 0.0, "iso": "2026-11-26T09:20:00+08:00", "ok": True, "idleSec": 5.0, "localActive": 1, "g5": 0.0, "gw": 1.0000, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
            # 1-tick exact replica bounce
            {"ts": base_ts + 60.0, "iso": "2026-11-26T09:21:00+08:00", "ok": True, "idleSec": 5.0, "localActive": 1, "g5": 0.4, "gw": 1.8000, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
            {"ts": base_ts + 120.0, "iso": "2026-11-26T09:22:00+08:00", "ok": True, "idleSec": 5.0, "localActive": 1, "g5": 0.0, "gw": 1.0000, "c5": 0.0, "cw": 0.0, "events": ["rollback:gw(-0.8000%)"], "resets": resets_ok},
            # Pre-reservation #1 (+1.0000%) + real active spend (+0.2211% gw, +0.8844% g5)
            {"ts": base_ts + 180.0, "iso": "2026-11-26T09:23:00+08:00", "ok": True, "idleSec": 10.0, "localActive": 1, "g5": 0.8844, "gw": 2.2211, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
            # Pre-reservation #2 + real active spend (+0.1544% gw, +0.6176% g5)
            {"ts": base_ts + 2580.0, "iso": "2026-11-26T10:03:00+08:00", "ok": True, "idleSec": 10.0, "localActive": 1, "g5": 1.5020, "gw": 2.3755, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
            # Delayed TTL refund of 1.0000%
            {"ts": base_ts + 9000.0, "iso": "2026-11-26T11:50:00+08:00", "ok": True, "idleSec": 300.0, "localActive": 0, "g5": 1.5020, "gw": 1.3755, "c5": 0.0, "cw": 0.0, "events": ["rollback:gw(-1.0000%)"], "resets": resets_ok},
        ]
        tl = self.agy_monitor.clean_monitor_timeline(rows, five_h_to_weekly=0.25)
        self.assertEqual(tl[1]["dgw"], 0.0)
        self.assertAlmostEqual(tl[3]["dgw"], 0.2211, places=4)
        self.assertTrue(tl[3]["preres_paired"])
        self.assertAlmostEqual(tl[4]["dgw"], 0.1544, places=4)
        self.assertAlmostEqual(tl[-1]["gw"], 1.3755, places=4)

        # Weekly-only guard: when g5 is empty/absent, Pass 1.5b must not mis-classify weekly ticks
        wk_resets = {"g5": "", "gw": "2099-01-07T07:00:00Z", "c5": "", "cw": ""}
        wk_rows = [
            {"ts": base_ts + 0.0, "iso": "2026-11-26T09:00:00+08:00", "ok": True, "idleSec": 10.0, "localActive": 1, "g5": 0.0, "gw": 1.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": wk_resets},
            {"ts": base_ts + 60.0, "iso": "2026-11-26T09:01:00+08:00", "ok": True, "idleSec": 10.0, "localActive": 1, "g5": 0.0, "gw": 2.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": wk_resets},
            {"ts": base_ts + 120.0, "iso": "2026-11-26T09:02:00+08:00", "ok": True, "idleSec": 10.0, "localActive": 1, "g5": 0.0, "gw": 2.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": wk_resets},
        ]
        wk_tl = self.agy_monitor.clean_monitor_timeline(wk_rows, five_h_to_weekly=0.25)
        self.assertEqual(wk_tl[1]["unmatched_preres_open_gw"], 0.0)
        self.assertFalse(wk_tl[1]["preres_paired"])

    def test_pass3_active_aware_anchor_alignment_prevents_idle_teleport(self):
        base_ts = 1795600000.0
        resets_ok = {"g5": "2099-01-01T14:00:00Z", "gw": "2099-01-07T07:00:00Z", "c5": "", "cw": ""}
        rows = [
            {"ts": base_ts + 0.0, "iso": "2026-11-25T22:20:00+08:00", "ok": True, "idleSec": 400.0, "localActive": 0, "g5": 0.0, "gw": 5.00, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
            # Idle pre-reservation spike before local active turn
            {"ts": base_ts + 60.0, "iso": "2026-11-25T22:21:00+08:00", "ok": True, "idleSec": 460.0, "localActive": 0, "g5": 1.0, "gw": 6.00, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
            # Local active turn starts while raw_gw still elevated, later settles at 5.20
            {"ts": base_ts + 120.0, "iso": "2026-11-25T22:22:00+08:00", "ok": True, "idleSec": 5.0, "localActive": 1, "g5": 1.8, "gw": 6.20, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
            {"ts": base_ts + 180.0, "iso": "2026-11-25T22:23:00+08:00", "ok": True, "idleSec": 10.0, "localActive": 1, "g5": 0.8, "gw": 5.20, "c5": 0.0, "cw": 0.0, "events": ["rollback:gw(-1.0000%)"], "resets": resets_ok},
        ]
        tl = self.agy_monitor.clean_monitor_timeline(rows, five_h_to_weekly=0.25)
        self.assertAlmostEqual(tl[1]["dgw"], 0.0, places=5)
        self.assertAlmostEqual(tl[2]["dgw"], 0.20, places=5)

    def test_empty_resets_at_stale_replica_and_week_start_detection(self):
        base_ts = 1795700000.0
        rows = [
            {"ts": base_ts, "iso": "2026-11-25T00:34:00+08:00", "ok": True, "idleSec": 500.0, "localActive": 0, "g5": 0.0, "gw": 40.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": {"g5": "", "gw": "2026-11-25T00:35:00Z", "c5": "", "cw": ""}},
            # Genuine reset where backend temporarily returns empty resetsAt
            {"ts": base_ts + 60.0, "iso": "2026-11-25T00:35:00+08:00", "ok": True, "idleSec": 560.0, "localActive": 0, "g5": 0.0, "gw": 0.0, "c5": 0.0, "cw": 0.0, "events": ["reset:gw"], "resets": {"g5": "", "gw": "", "c5": "", "cw": ""}},
            # Stale replica flaps back with old value and old resetsAt within 15m
            {"ts": base_ts + 120.0, "iso": "2026-11-25T00:36:00+08:00", "ok": True, "idleSec": 620.0, "localActive": 0, "g5": 0.0, "gw": 40.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": {"g5": "", "gw": "2026-11-25T00:35:00Z", "c5": "", "cw": ""}},
            # Settled new cycle
            {"ts": base_ts + 240.0, "iso": "2026-11-25T00:38:00+08:00", "ok": True, "idleSec": 5.0, "localActive": 1, "g5": 0.8, "gw": 0.2, "c5": 0.0, "cw": 0.0, "events": [], "resets": {"g5": "", "gw": "2026-12-02T00:38:00Z", "c5": "", "cw": ""}},
        ]
        s = self.agy_monitor.summarize_monitor_rows(rows)
        self.assertAlmostEqual(s["pool_up"]["gw"], 0.2, places=4)
        wk_start = self.agy_usage.detect_quota_week_start([], datetime(2026, 11, 20), monitor_rows=rows, pool_key="gemini_weekly")
        # 2026-12-02T00:38:00Z minus 7 days -> local naive November 25 UTC equivalent
        self.assertEqual(wk_start.day, 25)

    def test_local_token_correction_rule_a_and_multi_stacked_rule_b(self):
        base_ts = 1795800000.0
        resets_ok = {"g5": "2099-01-01T14:00:00Z", "gw": "2099-01-07T07:00:00Z", "c5": "", "cw": ""}
        rows = [
            {"ts": base_ts + 0.0, "iso": datetime.fromtimestamp(base_ts).astimezone().isoformat(timespec="seconds"), "ok": True, "idleSec": 5.0, "localActive": 1, "g5": 0.0, "gw": 0.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
            # Two stacked +1.0% pre-reservations interleaved with -0.25 g5-only offsets, plus 0.15% real local turn
            {"ts": base_ts + 60.0, "iso": datetime.fromtimestamp(base_ts + 60.0).astimezone().isoformat(timespec="seconds"), "ok": True, "idleSec": 5.0, "localActive": 1, "g5": 1.0, "gw": 1.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
            {"ts": base_ts + 120.0, "iso": datetime.fromtimestamp(base_ts + 120.0).astimezone().isoformat(timespec="seconds"), "ok": True, "idleSec": 5.0, "localActive": 1, "g5": 1.4, "gw": 1.15, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
            {"ts": base_ts + 180.0, "iso": datetime.fromtimestamp(base_ts + 180.0).astimezone().isoformat(timespec="seconds"), "ok": True, "idleSec": 5.0, "localActive": 1, "g5": 2.4, "gw": 2.15, "c5": 0.0, "cw": 0.0, "events": [], "resets": resets_ok},
        ]
        # Ultra 5x preset gives 0.25%/1M EqIn for hydrogen; 600k uncached input -> 0.15% theoretical local
        ledger = [
            {
                "ts": base_ts + 125.0,
                "startTs": base_ts + 65.0,
                "startIso": datetime.fromtimestamp(base_ts + 65.0).astimezone().isoformat(timespec="seconds"),
                "endIso": datetime.fromtimestamp(base_ts + 125.0).astimezone().isoformat(timespec="seconds"),
                "model": "gemini-4-hydrogen-high",
                "status": "ok",
                "invocations": 1,
                "tokens": {"input": 600000, "cacheRead": 0, "output": 0, "billedSteps": 1},
                "pools": {
                    "gemini_5h": {"start": 1.0, "end": 1.4, "delta": 0.4, "reset": False, "resetsAt": resets_ok["g5"]},
                    "gemini_weekly": {"start": 1.0, "end": 1.15, "delta": 0.15, "reset": False, "resetsAt": resets_ok["gw"]},
                },
            }
        ]
        self.agy_usage.annotate_pool_anomalies(ledger)
        rec = self.agy_usage.reconcile_shared_pools(
            ledger,
            rows,
            {},
            datetime.fromtimestamp(base_ts - 60.0),
            five_h_to_weekly=0.25,
            rate_preset="ultra_5x",
        )
        gem = rec["gemini"]
        self.assertAlmostEqual(gem["localEst"], 0.15, places=3)
        self.assertAlmostEqual(gem["poolTotal"], 0.15, places=3)
        self.assertAlmostEqual(gem["externalTotal"], 0.0, places=3)
        self.assertGreater(gem["pendingPreReservation"], 1.9)
        self.assertAlmostEqual(
            gem["externalTotal"],
            gem["monIdleOnline"] + gem["monOffline"] + gem["externalConcurrent"],
            places=3,
        )

    def test_hook_placeholder_step_and_transcript_auto_sync(self):
        brain_tmp = os.path.join(self.tmp.name, "brain_sync")
        conv_uuid = "sync1234-aaaa-bbbb-cccc-ddddeeeeffff"
        conv_dir = os.path.join(brain_tmp, conv_uuid, ".system_generated", "logs")
        os.makedirs(conv_dir, exist_ok=True)
        tp = os.path.join(conv_dir, "transcript.jsonl")
        now_ep = time.time() - 300.0
        lines = [
            # Placeholder zero-token step must be ignored by get_transcript_max_step and seen_steps
            {"step_index": 0, "type": "USER_INPUT", "created_at": datetime.fromtimestamp(now_ep - 20).astimezone().isoformat(timespec="seconds")},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": datetime.fromtimestamp(now_ep - 10).astimezone().isoformat(timespec="seconds"), "model": "gemini-4-hydrogen-high", "input_tokens": 0, "cache_read_tokens": 0, "output_tokens": 0},
        ]
        with open(tp, "w", encoding="utf-8") as f:
            for item in lines:
                f.write(json.dumps(item) + "\n")

        hook_mod = sys.modules["hook"]
        self.assertEqual(hook_mod.get_transcript_max_step(tp), -1)

        # Append billed update to step 1 plus step 2 (untracked turn)
        with open(tp, "a", encoding="utf-8") as f:
            f.write(json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": datetime.fromtimestamp(now_ep - 8).astimezone().isoformat(timespec="seconds"), "model": "gemini-4-hydrogen-high", "input_tokens": 50000, "cache_read_tokens": 0, "output_tokens": 1000}) + "\n")
            f.write(json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "created_at": datetime.fromtimestamp(now_ep).astimezone().isoformat(timespec="seconds"), "model": "gemini-4-neon-high", "input_tokens": 20000, "cache_read_tokens": 0, "output_tokens": 500}) + "\n")

        summary, steps = hook_mod.collect_turn_tokens(tp, start_step_index=-1)
        self.assertEqual(summary["billedSteps"], 2)
        self.assertEqual([s["step"] for s in steps], [1, 2])

        # Verify compute_pool_delta handles empty e_reset reset
        rst = hook_mod.compute_pool_delta(
            {"usedPercent": 42.0, "resetsAt": "2026-11-25T00:00:00Z"},
            {"usedPercent": 0.0, "resetsAt": ""},
        )
        self.assertTrue(rst["reset"])
        self.assertEqual(rst["delta"], 0.0)

        # Verify sync_untracked_transcripts adds transcript_only turn and dedups on second run
        old_mtime = time.time() - 180.0
        os.utime(tp, (old_mtime, old_mtime))
        res1 = self.agy_usage.sync_untracked_transcripts(
            ledger_path=self.paths.LEDGER_PATH,
            brain_dir=brain_tmp,
            active_dir=self.paths.ACTIVE_DIR,
            min_age_sec=90.0,
        )
        self.assertEqual(res1["addedTurns"], 1)
        self.assertEqual(res1["addedSteps"], 2)
        rows = self.agy_usage.load_entries(self.paths.LEDGER_PATH)
        self.assertEqual(rows[0]["status"], "transcript_only")
        res2 = self.agy_usage.sync_untracked_transcripts(
            ledger_path=self.paths.LEDGER_PATH,
            brain_dir=brain_tmp,
            active_dir=self.paths.ACTIVE_DIR,
            min_age_sec=90.0,
        )
        self.assertEqual(res2["addedTurns"], 0)

    def test_windows_cp1252_safe_print_backfill(self):
        import io

        buf = io.BytesIO()
        cp1252_stream = io.TextIOWrapper(buf, encoding="cp1252", errors="strict")
        old_stdout = sys.stdout
        sys.stdout = cp1252_stream
        try:
            self.agy_usage.run_backfill()
            cp1252_stream.flush()
        finally:
            sys.stdout = old_stdout
        self.assertTrue(len(buf.getvalue()) > 0)

    def test_paths_infer_agy_data_root_prefers_app_dir_with_brain(self):
        app_root = os.path.join(self.tmp.name, "agy_app_root")
        os.makedirs(os.path.join(app_root, "brain"), exist_ok=True)
        sidecar_exec_dir = os.path.join(self.tmp.name, "sidecar_data", "usage_monitor_daemon", "data")
        os.makedirs(sidecar_exec_dir, exist_ok=True)

        with mock.patch.dict(
            os.environ,
            {
                "ANTIGRAVITY_EXECUTABLE_DATA_DIR": sidecar_exec_dir,
                "ANTIGRAVITY_APP_DATA_DIR": app_root,
            },
            clear=False,
        ):
            self.assertEqual(self.paths._infer_agy_data_root(), app_root)

        env_no_app = {
            "ANTIGRAVITY_EXECUTABLE_DATA_DIR": sidecar_exec_dir,
            "ANTIGRAVITY_APP_DATA_DIR": "",
        }
        with mock.patch.dict(os.environ, env_no_app, clear=False):
            inferred = self.paths._infer_agy_data_root()
            self.assertNotEqual(inferred, sidecar_exec_dir)
            self.assertEqual(inferred, os.path.expanduser("~/.gemini/antigravity"))

    def test_dashboard_payload_deduplicates_and_caches_clean_timeline(self):
        self._seed_sample_logs()
        self.dashboard_data._clear_caches()

        with mock.patch.object(
            self.agy_monitor,
            "clean_monitor_timeline",
            wraps=self.agy_monitor.clean_monitor_timeline,
        ) as spy_clean:
            p1 = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)
            self.assertEqual(spy_clean.call_count, 1)
            p2 = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)
            self.assertEqual(spy_clean.call_count, 1)

        self.assertEqual(p1["reconciliation"], p2["reconciliation"])
        self.assertEqual(p1["diagnostics"], p2["diagnostics"])

    def test_regime_shift_auto_calibration_and_piecewise_history(self):
        # 5 quiet turns of carbon-high at 1.0%/1M, 2 later turns (1 ok + 1 isolated transcript_only) at 2.0%/1M,
        # plus 4 stable turns of neon-high at 0.5%/1M to verify non-shifted models remain constant.
        now_ts = time.time()
        t0 = now_ts - 6 * 3600.0
        resets_ok = {"g5": "2099-01-01T18:00:00Z", "gw": "2099-01-07T07:00:00Z", "c5": "", "cw": ""}

        mon_rows = []
        g5 = 0.0
        gw = 0.0

        def emit_tick(ts_val, local_active=0):
            mon_rows.append(
                {
                    "ts": ts_val,
                    "iso": datetime.fromtimestamp(ts_val).astimezone().isoformat(timespec="seconds"),
                    "ok": True,
                    "idleSec": 5.0 if local_active else 900.0,
                    "localActive": local_active,
                    "g5": round(g5, 6),
                    "gw": round(gw, 6),
                    "c5": 0.0,
                    "cw": 0.0,
                    "events": [],
                    "resets": dict(resets_ok),
                }
            )

        ledger = []
        cur_t = t0

        def add_quiet_turn(model, dw, status="ok"):
            nonlocal cur_t, g5, gw
            emit_tick(cur_t - 120.0)
            emit_tick(cur_t - 60.0)
            s_ep = cur_t - 20.0
            e_ep = cur_t + 20.0
            pre_5, pre_w = g5, gw
            emit_tick(cur_t, local_active=1)
            g5 += dw * 4.0
            gw += dw
            emit_tick(cur_t + 60.0)
            emit_tick(cur_t + 120.0)
            emit_tick(cur_t + 180.0)
            ledger.append(
                {
                    "ts": e_ep,
                    "startTs": s_ep,
                    "startIso": datetime.fromtimestamp(s_ep).astimezone().isoformat(timespec="seconds"),
                    "endIso": datetime.fromtimestamp(e_ep).astimezone().isoformat(timespec="seconds"),
                    "conversationId": f"conv-{len(ledger)}",
                    "workspace": "RegimeWS",
                    "model": model,
                    "invocations": 1,
                    "status": status,
                    "tokens": {"input": 1_000_000, "cacheRead": 0, "output": 0, "billedSteps": 1},
                    "tokenSteps": [{"step": len(ledger) + 1, "model": model, "input": 1_000_000, "cacheRead": 0, "output": 0}],
                    "pools": (
                        {}
                        if status == "transcript_only"
                        else {
                            "gemini_5h": {"start": round(pre_5, 6), "end": round(g5, 6), "delta": round(dw * 4.0, 6), "reset": False, "resetsAt": resets_ok["g5"]},
                            "gemini_weekly": {"start": round(pre_w, 6), "end": round(gw, 6), "delta": round(dw, 6), "reset": False, "resetsAt": resets_ok["gw"]},
                        }
                    ),
                }
            )
            cur_t += 600.0

        # Old regime: 5 carbon @ 1.0 + 4 neon @ 0.5
        for _ in range(5):
            add_quiet_turn("gemini-4-carbon-high", 1.0, status="ok")
        for _ in range(4):
            add_quiet_turn("gemini-4-neon-high", 0.5, status="ok")
        old_phase_end = cur_t

        # New regime: 2 carbon @ 2.0 (1 normal + 1 isolated transcript_only)
        cur_t += 1200.0
        add_quiet_turn("gemini-4-carbon-high", 2.0, status="ok")
        new_phase_first = ledger[-1]["ts"]
        add_quiet_turn("gemini-4-carbon-high", 2.0, status="transcript_only")

        with open(self.paths.MONITOR_LOG, "w", encoding="utf-8") as f:
            for r in mon_rows:
                f.write(json.dumps(r) + "\n")
        with open(self.paths.LEDGER_PATH, "w", encoding="utf-8") as f:
            for r in ledger:
                f.write(json.dumps(r) + "\n")

        self.agy_usage.annotate_pool_anomalies(ledger)
        overlapping, clusters = self.agy_usage.build_overlap_clusters(ledger)
        clean_rows = self.agy_monitor.clean_monitor_timeline(mon_rows, five_h_to_weekly=0.25)
        rates, _samples, schedules = self.agy_usage.calibrate_weekly_model_rates(
            ledger, overlapping, clusters, monitor_rows=mon_rows, clean_rows=clean_rows, gem_ratio=4.0, return_schedules=True
        )
        self.assertIn("gemini-4-carbon-high", schedules)
        self.assertNotIn("gemini-4-neon-high", schedules)
        self.assertAlmostEqual(schedules["gemini-4-carbon-high"]["prevRate"], 1.0, places=3)
        self.assertAlmostEqual(schedules["gemini-4-carbon-high"]["newRate"], 2.0, places=3)
        self.assertAlmostEqual(rates["gemini-4-carbon-high"], 2.0, places=3)
        self.assertAlmostEqual(rates["gemini-4-neon-high"], 0.5, places=3)

        # Piecewise resolution
        self.assertAlmostEqual(
            self.agy_usage.resolve_model_rate("gemini-4-carbon-high", rates, at_ts=old_phase_end - 10.0, rate_schedules=schedules)[0],
            1.0,
            places=3,
        )
        self.assertAlmostEqual(
            self.agy_usage.resolve_model_rate("gemini-4-carbon-high", rates, at_ts=new_phase_first + 5.0, rate_schedules=schedules)[0],
            2.0,
            places=3,
        )

        # Piecewise summary & dashboard model rows: 5*1.0 + 2*2.0 + 4*0.5 = 11.0% (NOT 7*2.0 + 2.0 = 16.0%)
        s = self.agy_usage.summarize_period(
            ledger, datetime.fromtimestamp(t0 - 60.0), rates, five_h_to_weekly=0.25, rate_schedules=schedules
        )
        self.assertAlmostEqual(s["local_est_gw"], 11.0, places=3)

        payload = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)
        c_row = next(m for m in payload["models"] if m["model"] == "gemini-4-carbon-high")
        n_row = next(m for m in payload["models"] if m["model"] == "gemini-4-neon-high")
        self.assertTrue(c_row["rateShifted"])
        self.assertAlmostEqual(c_row["prevRateWeekly"], 1.0, places=3)
        self.assertAlmostEqual(c_row["rateWeekly"], 2.0, places=3)
        self.assertAlmostEqual(c_row["estGw"], 9.0, places=3)
        self.assertFalse(n_row["rateShifted"])

    def test_phantom_reset_and_unconfirmed_tail_guard(self):
        base_ts = 1795900000.0
        old_res = {"g5": "2026-12-05T10:00:00Z", "gw": "2026-12-10T07:00:00Z", "c5": "", "cw": ""}
        new_res = {"g5": "2026-12-05T15:00:00Z", "gw": "2026-12-17T07:00:00Z", "c5": "", "cw": ""}

        # Case A: Single-tick forward phantom reset reverting immediately back to old_res
        rows_phantom = [
            {"ts": base_ts + 0.0, "iso": "2026-12-05T12:00:00+08:00", "ok": True, "idleSec": 100.0, "localActive": 0, "g5": 0.0, "gw": 10.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": old_res},
            {"ts": base_ts + 60.0, "iso": "2026-12-05T12:01:00+08:00", "ok": True, "idleSec": 160.0, "localActive": 0, "g5": 0.0, "gw": 10.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": old_res},
            {"ts": base_ts + 120.0, "iso": "2026-12-05T12:02:00+08:00", "ok": True, "idleSec": 220.0, "localActive": 0, "g5": 0.0, "gw": 0.0, "c5": 0.0, "cw": 0.0, "events": ["reset:gw"], "resets": new_res},
            {"ts": base_ts + 180.0, "iso": "2026-12-05T12:03:00+08:00", "ok": True, "idleSec": 280.0, "localActive": 0, "g5": 0.0, "gw": 10.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": old_res},
            {"ts": base_ts + 240.0, "iso": "2026-12-05T12:04:00+08:00", "ok": True, "idleSec": 340.0, "localActive": 0, "g5": 0.0, "gw": 10.5, "c5": 0.0, "cw": 0.0, "events": [], "resets": old_res},
        ]
        clean_p = self.agy_monitor.clean_monitor_timeline(rows_phantom)
        self.assertEqual(len(clean_p), 5)
        self.assertAlmostEqual(clean_p[2]["gw"], 10.0, places=4)
        self.assertAlmostEqual(clean_p[-1]["gw"], 10.5, places=4)
        self.assertFalse(any(c["window_resets"]["gw"] for c in clean_p))

        # Case B: Unconfirmed 1-tick tail reset should NOT force-overwrite live_snap; 2-tick confirmed window SHOULD
        rows_tail = [
            {"ts": base_ts + 0.0, "iso": "2026-12-05T12:00:00+08:00", "ok": True, "idleSec": 100.0, "localActive": 0, "g5": 0.0, "gw": 10.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": old_res},
            {"ts": base_ts + 60.0, "iso": "2026-12-05T12:01:00+08:00", "ok": True, "idleSec": 160.0, "localActive": 0, "g5": 0.0, "gw": 0.0, "c5": 0.0, "cw": 0.0, "events": ["reset:gw"], "resets": new_res},
        ]
        clean_unconf = self.agy_monitor.clean_monitor_timeline(rows_tail)
        self.assertFalse(clean_unconf[-1]["window_confirmed"]["gw"])
        stale_live = {
            "source": "ls_rpc",
            "pools": {
                "gemini_weekly": {"usedPercent": 10.0, "resetsAt": old_res["gw"]},
            },
        }
        res_unconf = self.dashboard_data._sanitize_live_snap_against_clean(stale_live, clean_unconf)
        self.assertFalse(res_unconf["pools"]["gemini_weekly"].get("staleReplicaFiltered", False))
        self.assertAlmostEqual(res_unconf["pools"]["gemini_weekly"]["usedPercent"], 10.0, places=4)

        rows_tail.append(
            {"ts": base_ts + 120.0, "iso": "2026-12-05T12:02:00+08:00", "ok": True, "idleSec": 220.0, "localActive": 0, "g5": 0.0, "gw": 0.0, "c5": 0.0, "cw": 0.0, "events": [], "resets": new_res}
        )
        clean_conf = self.agy_monitor.clean_monitor_timeline(rows_tail)
        self.assertTrue(clean_conf[-1]["window_confirmed"]["gw"])
        res_conf = self.dashboard_data._sanitize_live_snap_against_clean(stale_live, clean_conf)
        self.assertTrue(res_conf["pools"]["gemini_weekly"].get("staleReplicaFiltered", False))
        self.assertAlmostEqual(res_conf["pools"]["gemini_weekly"]["usedPercent"], 0.0, places=4)

    def test_stale_active_lock_recovery_and_backfill_exclude_steps(self):
        brain_tmp = os.path.join(self.tmp.name, "brain_stale")
        conv_stale = "stale111-aaaa-bbbb-cccc-ddddeeeeffff"
        conv_live = "live2222-aaaa-bbbb-cccc-ddddeeeeffff"
        for cuuid in (conv_stale, conv_live):
            os.makedirs(os.path.join(brain_tmp, cuuid, ".system_generated", "logs"), exist_ok=True)

        now_ts = time.time()
        old_ep = now_ts - 4200.0
        tp_stale = os.path.join(brain_tmp, conv_stale, ".system_generated", "logs", "transcript.jsonl")
        tp_live = os.path.join(brain_tmp, conv_live, ".system_generated", "logs", "transcript.jsonl")
        with open(tp_stale, "w", encoding="utf-8") as f:
            f.write(json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": datetime.fromtimestamp(old_ep).astimezone().isoformat(timespec="seconds"), "model": "gemini-4-hydrogen-high", "input_tokens": 30000, "cache_read_tokens": 0, "output_tokens": 500}) + "\n")
            f.write(json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "created_at": datetime.fromtimestamp(old_ep + 10.0).astimezone().isoformat(timespec="seconds"), "model": "gemini-4-hydrogen-high", "input_tokens": 40000, "cache_read_tokens": 0, "output_tokens": 800}) + "\n")
        os.utime(tp_stale, (old_ep, old_ep))

        live_ep = now_ts - 150.0
        with open(tp_live, "w", encoding="utf-8") as f:
            f.write(json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": datetime.fromtimestamp(live_ep).astimezone().isoformat(timespec="seconds"), "model": "gemini-4-hydrogen-high", "input_tokens": 10000, "cache_read_tokens": 0, "output_tokens": 100}) + "\n")
        os.utime(tp_live, (live_ep, live_ep))

        # Test extract_tokens_by_window exclude_steps
        summary_excl, steps_excl = self.agy_usage.extract_tokens_by_window(
            tp_stale, old_ep - 5.0, old_ep + 20.0, exclude_steps={1}
        )
        self.assertEqual(summary_excl["input"], 40000)
        self.assertEqual([s["step"] for s in steps_excl], [2])

        # Stale lock (> 3600s) vs fresh lock (150s)
        os.makedirs(self.paths.ACTIVE_DIR, exist_ok=True)
        stale_lock = os.path.join(self.paths.ACTIVE_DIR, f"{conv_stale}.json")
        live_lock = os.path.join(self.paths.ACTIVE_DIR, f"{conv_live}.json")
        with open(stale_lock, "w", encoding="utf-8") as f:
            json.dump({"conversationId": conv_stale, "workspace": "RecoveredWS", "startTs": old_ep - 30.0}, f)
        os.utime(stale_lock, (old_ep, old_ep))
        with open(live_lock, "w", encoding="utf-8") as f:
            json.dump({"conversationId": conv_live, "workspace": "LiveWS", "startTs": live_ep - 10.0}, f)
        os.utime(live_lock, (live_ep, live_ep))

        res = self.agy_usage.sync_untracked_transcripts(
            ledger_path=self.paths.LEDGER_PATH,
            brain_dir=brain_tmp,
            active_dir=self.paths.ACTIVE_DIR,
            min_age_sec=90.0,
            stale_active_sec=3600.0,
        )
        self.assertEqual(res["addedTurns"], 1)
        self.assertEqual(res["addedSteps"], 2)
        self.assertFalse(os.path.exists(stale_lock))
        self.assertTrue(os.path.exists(live_lock))
        rows = self.agy_usage.load_entries(self.paths.LEDGER_PATH)
        self.assertEqual(rows[0]["workspace"], "RecoveredWS")
        self.assertEqual(rows[0]["status"], "transcript_only")

    def test_model_sort_toggle_and_claude_bars_in_dashboard(self):
        self._seed_sample_logs()
        with open(self.paths.LEDGER_PATH, "a", encoding="utf-8") as f:
            now_ep = time.time() - 900.0
            f.write(
                json.dumps(
                    {
                        "ts": now_ep,
                        "startTs": now_ep - 25.0,
                        "startIso": datetime.fromtimestamp(now_ep - 25.0).astimezone().isoformat(timespec="seconds"),
                        "endIso": datetime.fromtimestamp(now_ep).astimezone().isoformat(timespec="seconds"),
                        "conversationId": "convclaude",
                        "workspace": "ProjClaude",
                        "model": "claude-opus-5-5-high",
                        "appVersion": "0.0.1-old",
                        "invocations": 1,
                        "status": "ok",
                        "tokens": {"input": 10000, "cacheRead": 90000, "output": 2000, "billedSteps": 1},
                        "pools": {
                            "gemini_5h": {"start": 0.0, "end": 0.0, "delta": 0.0, "reset": False, "resetsAt": ""},
                            "gemini_weekly": {"start": 0.0, "end": 0.0, "delta": 0.0, "reset": False, "resetsAt": ""},
                            "claude_gpt_5h": {"start": 0.0, "end": 1.0, "delta": 1.0, "reset": False, "resetsAt": ""},
                            "claude_gpt_weekly": {"start": 1.0, "end": 1.25, "delta": 0.25, "reset": False, "resetsAt": ""},
                        },
                    }
                )
                + "\n"
            )

        fake_app_ver = {"version": "9.9.9-test", "sinceIso": "2026-12-05T10:00:00", "sinceTs": time.time() - 3600.0}
        with mock.patch.object(self.dashboard_data, "detect_antigravity_app_version", return_value=fake_app_ver):
            payload = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)
            summary_txt = self.dashboard_data._render_in_memory_summary(lang="en")

        self.assertEqual(payload["diagnostics"]["version"], "0.3.1")
        self.assertEqual(payload["cacheFilterVersion"], "9.9.9-test")
        c_row = next(m for m in payload["models"] if m["model"] == "claude-opus-5-5-high")
        self.assertEqual(c_row["pool"], "claude_gpt")
        self.assertEqual(c_row["totalTok"], 102000)
        self.assertIsNone(c_row["hitPct"])
        self.assertIn("tokSharePct", c_row)
        self.assertIn("rateShifted", c_row)
        self.assertIn("hit=-", summary_txt)

        html = self.dashboard_ui.DASHBOARD_HTML
        for token in ("modelSortGroup", "btnModelSortQuota", "btnModelSortToken", "claude-bar-0", "modelsMetaSub", "ratePrev"):
            self.assertIn(token, html)

    def test_overview_external_bursts_7d_returns_beyond_24h_cap(self):
        now_ts = time.time()
        resets_ok = {"g5": "2099-01-01T18:00:00Z", "gw": "2099-01-07T07:00:00Z", "c5": "", "cw": ""}
        mon_rows = []
        gw = 0.0
        g5 = 0.0

        # Seed 3 idle external bursts 2-5 days ago and 7 idle external bursts within the last 24h,
        # spaced well over 20 minutes apart so each forms its own distinct burst event.
        burst_offsets_sec = [
            4 * 86400.0,
            3 * 86400.0,
            2 * 86400.0,
            20 * 3600.0,
            17 * 3600.0,
            14 * 3600.0,
            11 * 3600.0,
            8 * 3600.0,
            5 * 3600.0,
            2 * 3600.0,
        ]
        # Start baseline just before oldest burst
        base_ts = now_ts - burst_offsets_sec[0] - 120.0
        mon_rows.append(
            {
                "ts": base_ts,
                "iso": datetime.fromtimestamp(base_ts).astimezone().isoformat(timespec="seconds"),
                "ok": True,
                "idleSec": 1000.0,
                "localActive": 0,
                "g5": 0.0,
                "gw": 0.0,
                "c5": 0.0,
                "cw": 0.0,
                "events": [],
                "resets": dict(resets_ok),
            }
        )
        for off_sec in burst_offsets_sec:
            t_pre = now_ts - off_sec - 60.0
            t_cur = now_ts - off_sec
            mon_rows.append(
                {
                    "ts": t_pre,
                    "iso": datetime.fromtimestamp(t_pre).astimezone().isoformat(timespec="seconds"),
                    "ok": True,
                    "idleSec": 1000.0,
                    "localActive": 0,
                    "g5": round(g5, 6),
                    "gw": round(gw, 6),
                    "c5": 0.0,
                    "cw": 0.0,
                    "events": [],
                    "resets": dict(resets_ok),
                }
            )
            g5 += 1.0
            gw += 0.25
            mon_rows.append(
                {
                    "ts": t_cur,
                    "iso": datetime.fromtimestamp(t_cur).astimezone().isoformat(timespec="seconds"),
                    "ok": True,
                    "idleSec": 1060.0,
                    "localActive": 0,
                    "g5": round(g5, 6),
                    "gw": round(gw, 6),
                    "c5": 0.0,
                    "cw": 0.0,
                    "events": [],
                    "resets": dict(resets_ok),
                }
            )
            # Keep 5h window from crossing next 3h/day burst without spurious g5 noise
            t_post = t_cur + 60.0
            mon_rows.append(
                {
                    "ts": t_post,
                    "iso": datetime.fromtimestamp(t_post).astimezone().isoformat(timespec="seconds"),
                    "ok": True,
                    "idleSec": 1120.0,
                    "localActive": 0,
                    "g5": round(g5, 6),
                    "gw": round(gw, 6),
                    "c5": 0.0,
                    "cw": 0.0,
                    "events": [],
                    "resets": dict(resets_ok),
                }
            )

        with open(self.paths.MONITOR_LOG, "w", encoding="utf-8") as f:
            for r in mon_rows:
                f.write(json.dumps(r) + "\n")

        self.dashboard_data._clear_caches()
        payload = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)
        mon = payload["monitor"]
        self.assertEqual(len(mon["externalBursts24h"]), 7)
        self.assertEqual(len(mon["externalBursts7d"]), 10)

        html = self.dashboard_ui.DASHBOARD_HTML
        self.assertIn("burstsMetaSub", html)
        self.assertIn(".burst-list.scrollable", html)
        self.assertNotIn("bursts.slice(0, 6)", html)

    def test_downsample_clean_series_preserves_true_offline_gap_without_stride_inflation(self):
        t0 = 1796000000.0
        clean_rows = []
        ts = t0
        for i in range(1200):
            is_off = i == 600
            gap = 7200.0 if is_off else (0.0 if i == 0 else 60.0)
            if i > 0:
                ts += gap
            clean_rows.append(
                {
                    "ts": ts,
                    "iso": datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds"),
                    "g5": 0.0,
                    "gw": 0.0,
                    "c5": 0.0,
                    "cw": 0.0,
                    "raw_g5": 0.0,
                    "raw_gw": 0.0,
                    "raw_cw": 0.0,
                    "dg5": 0.0,
                    "dgw": 0.0,
                    "dc5": 0.0,
                    "dcw": 0.0,
                    "idle": False,
                    "gap_sec": gap,
                    "offline_gap": is_off,
                    "window_resets": {"g5": False, "gw": False, "c5": False, "cw": False},
                    "reset_flags": {"g5": False, "gw": False, "c5": False, "cw": False},
                    "events": [],
                }
            )

        pts = self.dashboard_data._downsample_clean_series(clean_rows, max_points=100)
        off_indices = [idx for idx, p in enumerate(pts) if p["offlineGap"]]
        self.assertEqual(len(off_indices), 1)
        off_idx = off_indices[0]
        self.assertEqual(pts[off_idx]["gapBeforeSec"], 7200.0)
        self.assertGreater(off_idx, 0)
        self.assertAlmostEqual(pts[off_idx]["ts"] - pts[off_idx - 1]["ts"], 7200.0, places=3)
        for idx, p in enumerate(pts):
            if idx != off_idx:
                self.assertLessEqual(p["gapBeforeSec"], 60.0)

        html = self.dashboard_ui.DASHBOARD_HTML
        self.assertIn("p.offlineGap", html)
        self.assertNotIn("p.gapBeforeSec > 300", html)

    def test_step_index_rollback_hook_offset_backfill_and_transcript_sync(self):
        brain_tmp = os.path.join(self.tmp.name, "brain_rollback")
        conv_uuid = "roll1234-aaaa-bbbb-cccc-ddddeeeeffff"
        conv_dir = os.path.join(brain_tmp, conv_uuid, ".system_generated", "logs")
        os.makedirs(conv_dir, exist_ok=True)
        tp = os.path.join(conv_dir, "transcript.jsonl")

        now_ep = time.time() - 600.0
        old_iso_33 = datetime.fromtimestamp(now_ep - 300.0).astimezone().isoformat(timespec="seconds")
        old_iso_37 = datetime.fromtimestamp(now_ep - 290.0).astimezone().isoformat(timespec="seconds")
        old_iso_98 = datetime.fromtimestamp(now_ep - 250.0).astimezone().isoformat(timespec="seconds")
        new_iso_33 = datetime.fromtimestamp(now_ep - 100.0).astimezone().isoformat(timespec="seconds")
        new_iso_37 = datetime.fromtimestamp(now_ep - 95.0).astimezone().isoformat(timespec="seconds")
        new_iso_50 = datetime.fromtimestamp(now_ep - 30.0).astimezone().isoformat(timespec="seconds")

        with open(tp, "w", encoding="utf-8") as f:
            for st, at_s, in_t in ((33, old_iso_33, 10000), (37, old_iso_37, 12000), (98, old_iso_98, 15000)):
                f.write(json.dumps({
                    "step_index": st, "type": "PLANNER_RESPONSE", "created_at": at_s,
                    "model": "gemini-4-neon-high", "input_tokens": in_t, "cache_read_tokens": 0, "output_tokens": 500,
                }) + "\n")

        hook_mod = sys.modules["hook"]
        offset_before_rollback = hook_mod.get_transcript_byte_offset(tp)
        max_step_before = hook_mod.get_transcript_max_step(tp)
        self.assertEqual(max_step_before, 98)

        # Append rolled-back steps (33, 37) and a later untracked rolled-back turn (50)
        with open(tp, "a", encoding="utf-8") as f:
            f.write(json.dumps({"step_index": 32, "type": "USER_INPUT", "created_at": new_iso_33}) + "\n")
            f.write(json.dumps({
                "step_index": 33, "type": "PLANNER_RESPONSE", "created_at": new_iso_33,
                "model": "gemini-4-neon-high", "input_tokens": 21000, "cache_read_tokens": 0, "output_tokens": 300,
            }) + "\n")
            f.write(json.dumps({
                "step_index": 37, "type": "PLANNER_RESPONSE", "created_at": new_iso_37,
                "model": "gemini-4-neon-high", "input_tokens": 22000, "cache_read_tokens": 0, "output_tokens": 400,
            }) + "\n")

        # 1. Hook collect_turn_tokens with start_offset captures rolled-back steps
        sum_off, steps_off = hook_mod.collect_turn_tokens(
            tp, start_step_index=max_step_before, start_ts=now_ep - 105.0, end_ts=now_ep - 90.0, start_offset=offset_before_rollback
        )
        self.assertEqual(sum_off["billedSteps"], 2)
        self.assertEqual(sum_off["input"], 43000)
        self.assertEqual([s["step"] for s in steps_off], [33, 37])

        # 2. Legacy lock fallback without start_offset also recovers rolled-back steps via time window
        sum_fb, steps_fb = hook_mod.collect_turn_tokens(
            tp, start_step_index=max_step_before, start_ts=now_ep - 105.0, end_ts=now_ep - 90.0, start_offset=None
        )
        self.assertEqual(sum_fb["billedSteps"], 2)
        self.assertEqual([s["step"] for s in steps_fb], [33, 37])

        # 3. Backfill recovers a 0-token turn whose rolled-back steps collide on step_index with earlier recorded steps
        ledger_rows = [
            {
                "ts": now_ep - 245.0,
                "startTs": now_ep - 305.0,
                "startIso": old_iso_33,
                "endIso": old_iso_98,
                "conversationId": conv_uuid[:8],
                "conversationUuid": conv_uuid,
                "workspace": "RollbackWS",
                "model": "gemini-4-neon-high",
                "invocations": 3,
                "status": "ok",
                "tokens": {"input": 37000, "cacheRead": 0, "output": 1500, "billedSteps": 3, "stepStart": 33, "stepEnd": 98, "models": ["gemini-4-neon-high"], "searchWebCalls": 0, "errorSteps": 0, "subagentCalls": 0},
                "tokenSteps": [
                    {"step": 33, "at": old_iso_33, "type": "PLANNER_RESPONSE", "in": 10000, "cache": 0, "out": 500, "model": "gemini-4-neon-high"},
                    {"step": 37, "at": old_iso_37, "type": "PLANNER_RESPONSE", "in": 12000, "cache": 0, "out": 500, "model": "gemini-4-neon-high"},
                    {"step": 98, "at": old_iso_98, "type": "PLANNER_RESPONSE", "in": 15000, "cache": 0, "out": 500, "model": "gemini-4-neon-high"},
                ],
                "pools": {},
            },
            {
                "ts": now_ep - 90.0,
                "startTs": now_ep - 105.0,
                "startIso": new_iso_33,
                "endIso": new_iso_37,
                "conversationId": conv_uuid[:8],
                "conversationUuid": conv_uuid,
                "workspace": "RollbackWS",
                "model": "gemini-4-neon-high",
                "invocations": 2,
                "status": "ok",
                "tokens": {"input": 0, "cacheRead": 0, "output": 0, "billedSteps": 0},
                "tokenSteps": [],
                "pools": {},
            },
        ]
        with open(self.paths.LEDGER_PATH, "w", encoding="utf-8") as f:
            for r in ledger_rows:
                f.write(json.dumps(r) + "\n")

        # Also add an untracked rolled-back turn (step 50 < 98) in the transcript
        with open(tp, "a", encoding="utf-8") as f:
            f.write(json.dumps({"step_index": 49, "type": "USER_INPUT", "created_at": new_iso_50}) + "\n")
            f.write(json.dumps({
                "step_index": 50, "type": "PLANNER_RESPONSE", "created_at": new_iso_50,
                "model": "gemini-4-neon-high", "input_tokens": 5000, "cache_read_tokens": 0, "output_tokens": 200,
            }) + "\n")
        old_mtime = time.time() - 180.0
        os.utime(tp, (old_mtime, old_mtime))

        with mock.patch.object(self.agy_usage, "BRAIN_DIR", brain_tmp):
            self.agy_usage.run_backfill()

        updated_rows = self.agy_usage.load_entries(self.paths.LEDGER_PATH)
        self.assertEqual(len(updated_rows), 3)
        self.assertEqual(updated_rows[0]["tokens"]["billedSteps"], 3)
        self.assertEqual(updated_rows[1]["tokens"]["billedSteps"], 2)
        self.assertEqual(updated_rows[1]["tokens"]["input"], 43000)
        self.assertEqual(updated_rows[2]["status"], "transcript_only")
        self.assertEqual(updated_rows[2]["tokens"]["billedSteps"], 1)
        self.assertEqual(updated_rows[2]["tokens"]["input"], 5000)

        # Idempotent on re-run
        res_again = self.agy_usage.sync_untracked_transcripts(
            ledger_path=self.paths.LEDGER_PATH, brain_dir=brain_tmp, active_dir=self.paths.ACTIVE_DIR, min_age_sec=90.0
        )
        self.assertEqual(res_again["addedTurns"], 0)

    def test_file_lock_cross_thread_exclusion(self):
        lock_path = os.path.join(self.data_dir, "concurrent.lock")
        target_path = os.path.join(self.data_dir, "concurrent.jsonl")
        errors = []

        def worker(tid):
            try:
                for step in range(25):
                    with self.common.file_lock(lock_path, timeout_sec=5.0):
                        with open(target_path, "a", encoding="utf-8") as f:
                            f.write(json.dumps({"tid": tid, "step": step}) + "\n")
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        self.assertEqual(errors, [])
        with open(target_path, "r", encoding="utf-8") as f:
            rows = [json.loads(ln) for ln in f if ln.strip()]
        self.assertEqual(len(rows), 150)

    def test_atomic_write_retries_transient_permission_error_and_unique_tmp(self):
        target = os.path.join(self.data_dir, "atomic.json")
        if os.name == "nt":
            orig_replace = os.replace
            calls = {"n": 0}

            def flaky_replace(src, dst):
                calls["n"] += 1
                if calls["n"] <= 2:
                    raise PermissionError("transient Win32 lock")
                return orig_replace(src, dst)

            with mock.patch("os.replace", side_effect=flaky_replace):
                self.common.atomic_write_text(target, '{"ok": true}\n')

            self.assertEqual(calls["n"], 3)
            with open(target, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), '{"ok": true}\n')

        errors = []

        def writer(tid):
            try:
                for i in range(10):
                    self.common.atomic_write_text(target, json.dumps({"tid": tid, "i": i}))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(t,)) for t in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        self.assertEqual(errors, [])
        leftover = [n for n in os.listdir(self.data_dir) if ".tmp." in n]
        self.assertEqual(leftover, [])

    def test_detect_windows_registry_app_version_fallback(self):
        self.common._APP_VER_CACHE["ts"] = 0.0
        self.common._APP_VER_CACHE["info"] = None
        if os.name == "nt":
            with mock.patch.object(self.common, "_antigravity_main_log_candidates", return_value=[]):
                with mock.patch.object(self.common, "_detect_windows_registry_app_version", return_value="2.38.0"):
                    info = self.common.detect_antigravity_app_version()
            self.assertEqual(info["version"], "2.38.0")
        else:
            self.assertEqual(self.common._detect_windows_registry_app_version(), "")

    def test_print_model_table_preserves_long_tiered_model_names(self):
        now_ts = time.time()
        rows = [
            {
                "ts": now_ts,
                "startTs": now_ts - 10.0,
                "status": "ok",
                "model": "gemini-4-hydrogen-tiered-high",
                "tokens": {"input": 1000, "cacheRead": 5000, "output": 200},
                "tokenSteps": [
                    {"step": 1, "model": "gemini-4-hydrogen-tiered-high", "in": 1000, "cache": 5000, "out": 200}
                ],
            },
            {
                "ts": now_ts + 5.0,
                "startTs": now_ts,
                "status": "ok",
                "model": "gemini-4-hydrogen-tiered-xhigh",
                "tokens": {"input": 2000, "cacheRead": 8000, "output": 400},
                "tokenSteps": [
                    {"step": 2, "model": "gemini-4-hydrogen-tiered-xhigh", "in": 2000, "cache": 8000, "out": 400}
                ],
            },
        ]
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.agy_usage.print_model_table(rows, {}, {})
        out = buf.getvalue()
        self.assertIn("gemini-4-hydrogen-tiered-high", out)
        self.assertIn("gemini-4-hydrogen-tiered-xhigh", out)

    def test_repair_mojibake_and_hook_utf8_stdin(self):
        self.assertEqual(self.common.repair_mojibake_text("鎴戠殑椤圭洰"), "我的项目")
        self.assertEqual(self.common.repair_mojibake_text("绀轰緥宸ョ▼"), "示例工程")
        self.assertEqual(self.common.repair_mojibake_text("c:\\Users\\Admin\\Desktop\\鎴戠殑椤圭洰"), "c:\\Users\\Admin\\Desktop\\我的项目")
        self.assertEqual(self.common.repair_mojibake_text("我的项目"), "我的项目")
        self.assertEqual(self.common.repair_mojibake_text("normal-proj"), "normal-proj")

        hook_mod = sys.modules["hook"]
        pre_payload = {
            "hookEventName": "PreInvocation",
            "conversationId": "utf8conv-1234",
            "workspacePaths": [os.path.join(self.tmp.name, "我的项目")],
            "modelName": "gemini-4-hydrogen-high",
        }
        raw_bytes = json.dumps(pre_payload, ensure_ascii=False).encode("utf-8")
        fake_in = io.TextIOWrapper(io.BytesIO(raw_bytes), encoding="gbk", errors="replace")
        fake_out = io.StringIO()
        with mock.patch.object(sys, "stdin", fake_in), mock.patch.object(sys, "stdout", fake_out):
            with mock.patch.object(hook_mod, "fetch_quota_best", return_value=({"source": "ls_rpc", "pools": {}}, 1)):
                hook_mod.main()

        active_path = os.path.join(self.paths.ACTIVE_DIR, "utf8conv-1234.json")
        self.assertTrue(os.path.isfile(active_path))
        with open(active_path, "r", encoding="utf-8") as f:
            rec = json.load(f)
        self.assertEqual(rec["workspace"], "我的项目")

    def test_cli_repair_mojibake(self):
        self._seed_sample_logs()
        bad_row = {
            "ts": time.time(),
            "startTs": time.time() - 5,
            "startIso": datetime.now().astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.now().astimezone().isoformat(timespec="seconds"),
            "conversationId": "mojibake1",
            "workspace": "鎴戠殑椤圭洰",
            "workspacePath": "c:\\Users\\Admin\\Desktop\\鎴戠殑椤圭洰",
            "model": "gemini-4-hydrogen-high",
            "status": "ok",
            "tokens": {"input": 100, "cacheRead": 0, "output": 10, "total": 110, "billedSteps": 1},
            "pools": {},
        }
        with open(self.paths.LEDGER_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(bad_row, ensure_ascii=False) + "\n")

        with mock.patch.object(sys, "argv", ["agy-usage", "--repair-mojibake"]):
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.agy_usage.main()
            rep_out = buf.getvalue()
        self.assertIn("鎴戠殑椤圭洰 -> 我的项目", rep_out)
        baks = [n for n in os.listdir(self.data_dir) if n.startswith("ledger.jsonl.bak.")]
        self.assertEqual(len(baks), 1)

        with mock.patch.object(sys, "argv", ["agy-usage", "--repair-mojibake"]):
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                self.agy_usage.main()
            self.assertIn("未检测到", buf2.getvalue())

    def test_live_unrecorded_overlay_and_partial_monitor_coverage(self):
        now_dt = datetime.now()
        base_dt = now_dt.replace(minute=0, second=10, microsecond=0)
        if (now_dt - base_dt).total_seconds() < 300.0:
            base_dt = base_dt - timedelta(hours=1)
        base_ts = base_dt.timestamp()
        t_early = base_ts - 7200.0
        gw_reset_iso = (now_dt + timedelta(days=5)).astimezone().isoformat(timespec="seconds")
        g5_reset_iso = (now_dt + timedelta(hours=3)).astimezone().isoformat(timespec="seconds")

        mon_rows = [
            {
                "ts": base_ts,
                "iso": datetime.fromtimestamp(base_ts).astimezone().isoformat(timespec="seconds"),
                "ok": True,
                "idleSec": 1.0,
                "localActive": 1,
                "changed": False,
                "g5": 4.0, "gw": 10.0, "c5": 0.0, "cw": 0.0,
                "events": [],
                "resets": {"g5": g5_reset_iso, "gw": gw_reset_iso, "c5": "", "cw": ""},
            },
            {
                "ts": base_ts + 120.0,
                "iso": datetime.fromtimestamp(base_ts + 120.0).astimezone().isoformat(timespec="seconds"),
                "ok": True,
                "idleSec": 0.0,
                "localActive": 3,
                "changed": True,
                "g5": 6.0, "gw": 10.5, "c5": 0.0, "cw": 0.0,
                "dg5": 2.0, "dgw": 0.5, "dc5": 0.0, "dcw": 0.0,
                "events": [],
                "resets": {"g5": g5_reset_iso, "gw": gw_reset_iso, "c5": "", "cw": ""},
            },
        ]
        with open(self.paths.MONITOR_LOG, "w", encoding="utf-8") as f:
            for mr in mon_rows:
                f.write(json.dumps(mr) + "\n")

        pre_turn = {
            "ts": t_early + 20.0,
            "startTs": t_early,
            "startIso": datetime.fromtimestamp(t_early).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(t_early + 20.0).astimezone().isoformat(timespec="seconds"),
            "conversationId": "pre00001",
            "workspace": "TestProj",
            "model": "gemini-4-neon-xhigh",
            "status": "ok",
            "invocations": 1,
            "tokens": {"input": 400000, "cacheRead": 0, "output": 0, "total": 400000, "billedSteps": 1},
            "tokenSteps": [{"step": 0, "model": "gemini-4-neon-xhigh", "in": 400000, "cache": 0, "out": 0}],
            "pools": {
                "gemini_5h": {"start": 0.0, "end": 0.8, "delta": 0.8, "reset": False, "resetsAt": g5_reset_iso},
                "gemini_weekly": {"start": 1.0, "end": 1.2, "delta": 0.2, "reset": False, "resetsAt": gw_reset_iso},
            },
        }
        with open(self.paths.LEDGER_PATH, "w", encoding="utf-8") as f:
            f.write(json.dumps(pre_turn) + "\n")

        live_cid = "live9999-aaaa-4bbb-8ccc-ddddeeeeffff"
        brain_tmp = os.path.join(self.tmp.name, "brain")
        live_dir = os.path.join(brain_tmp, live_cid, ".system_generated", "logs")
        os.makedirs(live_dir, exist_ok=True)
        tp = os.path.join(live_dir, "transcript.jsonl")
        live_step_ts = base_ts + 90.0
        step_at = datetime.fromtimestamp(live_step_ts).astimezone().isoformat(timespec="seconds")
        with open(tp, "w", encoding="utf-8") as f:
            f.write(json.dumps({
                "step_index": 5,
                "type": "PLANNER_RESPONSE",
                "created_at": step_at,
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 1000000,
                "cache_read_tokens": 0,
                "output_tokens": 0,
            }) + "\n")

        with open(self.paths.LEDGER_PATH, "rb") as f:
            ledger_before = f.read()
        with mock.patch.object(self.agy_usage, "BRAIN_DIR", brain_tmp):
            self.dashboard_data._clear_caches()
            payload = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)

        with open(self.paths.LEDGER_PATH, "rb") as f:
            self.assertEqual(f.read(), ledger_before)
        neon_m = next(m for m in payload["models"] if m["model"] == "gemini-4-neon-xhigh")
        self.assertAlmostEqual(neon_m["rateWeekly"], 0.5, places=4)

        rec_wk = payload["reconciliation"]["week"]
        self.assertTrue(rec_wk["coveragePartial"])
        gem_wk = rec_wk["gemini"]
        self.assertAlmostEqual(gem_wk["poolTotal"], 0.5, places=4)
        self.assertAlmostEqual(gem_wk["localEst"], 0.5, places=4)
        self.assertAlmostEqual(gem_wk["externalTotal"], 0.0, places=4)

        hr_key = datetime.fromtimestamp(live_step_ts).strftime("%Y-%m-%d %H")
        b_match = next(b for b in payload["monitor"]["buckets"] if b["key"] == hr_key)
        self.assertAlmostEqual(b_match["gwLocal"], 0.5, places=4)
        self.assertAlmostEqual(b_match["gwExtOnline"], 0.0, places=4)
        self.assertEqual(payload["liveOverlay"]["steps"], 1)
        self.assertAlmostEqual(payload["liveOverlay"]["estGw"], 0.5, places=4)

        # Rollback scenario: same step_index=5 with distinct created_at must still show separately,
        # and settling step 5 with matching (step, at) must produce zero double-counting.
        settled_turn = {
            "ts": live_step_ts + 5.0,
            "startTs": live_step_ts - 5.0,
            "startIso": datetime.fromtimestamp(live_step_ts - 5.0).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(live_step_ts + 5.0).astimezone().isoformat(timespec="seconds"),
            "conversationId": live_cid[:8],
            "conversationUuid": live_cid,
            "workspace": "TestProj",
            "model": "gemini-4-neon-xhigh",
            "status": "ok",
            "invocations": 1,
            "tokens": {"input": 1000000, "cacheRead": 0, "output": 0, "total": 1000000, "billedSteps": 1},
            "tokenSteps": [{"step": 5, "at": step_at, "model": "gemini-4-neon-xhigh", "in": 1000000, "cache": 0, "out": 0}],
            "pools": {
                "gemini_5h": {"start": 4.0, "end": 6.0, "delta": 2.0, "reset": False, "resetsAt": g5_reset_iso},
                "gemini_weekly": {"start": 10.0, "end": 10.5, "delta": 0.5, "reset": False, "resetsAt": gw_reset_iso},
            },
        }
        with open(self.paths.LEDGER_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(settled_turn) + "\n")

        with mock.patch.object(self.agy_usage, "BRAIN_DIR", brain_tmp):
            self.dashboard_data._clear_caches()
            payload2 = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)
        self.assertEqual(payload2["liveOverlay"]["steps"], 0)
        self.assertAlmostEqual(payload2["reconciliation"]["week"]["gemini"]["localEst"], 0.5, places=4)
        self.assertAlmostEqual(payload2["reconciliation"]["week"]["gemini"]["externalTotal"], 0.0, places=4)
        self.assertIn("recWk.coveragePartial", self.dashboard_ui.DASHBOARD_HTML)
        self.assertIn("useMonSpan", self.dashboard_ui.DASHBOARD_HTML)

    def test_prereservation_continuity_across_5h_reset_and_offline_guard(self):
        base_ts = 1795850000.0
        r5_old = "2099-01-01T10:00:00Z"
        r5_new = "2099-01-01T15:00:00Z"
        rw = "2099-01-07T07:00:00Z"

        def _iso(ts_val):
            return datetime.fromtimestamp(ts_val).astimezone().isoformat(timespec="seconds")

        def _row(dt_sec, g5, gw, r5, ev=None, act=1, idle=5.0):
            return {
                "ts": base_ts + dt_sec,
                "iso": _iso(base_ts + dt_sec),
                "ok": True,
                "idleSec": idle,
                "localActive": act,
                "g5": g5,
                "gw": gw,
                "c5": 0.0,
                "cw": 0.0,
                "events": list(ev or []),
                "resets": {"g5": r5, "gw": rw, "c5": "", "cw": ""},
            }

        since_dt = datetime.fromtimestamp(base_ts - 60.0)

        # 1. Unsettled pre-reservation + partial rollback crossing an online reset:g5 must NOT leak to external
        rows_pending = [
            _row(0.0, 2.0, 10.00, r5_old),
            _row(60.0, 3.0, 11.00, r5_old),
            _row(120.0, 3.0, 10.75, r5_old, ev=["rollback:gw(-0.2500%)"]),
            _row(180.0, 0.0, 10.75, r5_new, ev=["reset:g5"]),
            _row(240.0, 0.0, 10.75, r5_new),
        ]
        rec_p = self.agy_usage.reconcile_shared_pools(
            [], rows_pending, {}, since_dt, five_h_to_weekly=0.25, rate_preset="ultra_5x"
        )["gemini"]
        self.assertGreater(rec_p["pendingPreReservation"], 0.7)
        self.assertAlmostEqual(rec_p["externalTotal"], 0.0, places=3)

        # 2. Genuine external 4:1 spend after online reset:g5 alongside pending pre-reservation is preserved
        rows_with_ext = [
            _row(0.0, 2.0, 10.00, r5_old),
            _row(60.0, 3.0, 11.00, r5_old),
            _row(120.0, 0.0, 11.00, r5_new, ev=["reset:g5"]),
            _row(180.0, 2.0, 11.50, r5_new, act=0, idle=300.0),
            _row(240.0, 2.0, 11.50, r5_new, act=0, idle=360.0),
        ]
        rec_e = self.agy_usage.reconcile_shared_pools(
            [], rows_with_ext, {}, since_dt, five_h_to_weekly=0.25, rate_preset="ultra_5x"
        )["gemini"]
        self.assertAlmostEqual(rec_e["pendingPreReservation"], 1.0, places=3)
        self.assertAlmostEqual(rec_e["externalTotal"], 0.50, delta=0.05)

        # 3. Offline sleep gap (>300s) across reset:g5 must break continuity and keep external spend intact
        rows_offline = [
            _row(0.0, 2.0, 10.00, r5_old, act=0, idle=200.0),
            _row(60.0, 2.0, 10.00, r5_old, act=0, idle=260.0),
            _row(1860.0, 0.0, 11.20, r5_new, ev=["reset:g5"], act=0, idle=1800.0),
            _row(1920.0, 0.0, 11.20, r5_new, act=0, idle=1860.0),
        ]
        rec_off = self.agy_usage.reconcile_shared_pools(
            [], rows_offline, {}, since_dt, five_h_to_weekly=0.25, rate_preset="ultra_5x"
        )["gemini"]
        self.assertAlmostEqual(rec_off["pendingPreReservation"], 0.0, places=4)
        self.assertAlmostEqual(rec_off["externalTotal"], 1.20, places=3)

        # 4. Pass 1.5 pairs +1.0% open before online reset:g5 with exact -1.0% TTL refund after reset:g5
        rows_pair = [
            _row(0.0, 0.0, 10.00, r5_old),
            _row(60.0, 1.80, 11.20, r5_old),
            _row(120.0, 0.0, 11.20, r5_new, ev=["reset:g5"]),
            _row(180.0, 0.40, 11.30, r5_new),
            _row(240.0, 0.40, 10.30, r5_new, ev=["rollback:gw(-1.0000%)"]),
        ]
        tl = self.agy_monitor.clean_monitor_timeline(rows_pair, five_h_to_weekly=0.25)
        self.assertTrue(tl[1]["preres_paired"])
        self.assertAlmostEqual(tl[1]["dgw"], 0.20, places=4)
        self.assertAlmostEqual(tl[1]["g5"], 1.80, places=4)
        self.assertAlmostEqual(tl[3]["dgw"], 0.10, places=4)
        self.assertAlmostEqual(tl[4]["gw"], 10.30, places=4)
        self.assertAlmostEqual(tl[4]["dgw"], 0.0, places=4)

    def _seed_session_telemetry_fixture(self):
        self._seed_sample_logs()
        now_ts = time.time()
        iso_recent = datetime.fromtimestamp(now_ts - 600).astimezone().isoformat(timespec="seconds")
        iso_recent2 = datetime.fromtimestamp(now_ts - 500).astimezone().isoformat(timespec="seconds")
        iso_old = datetime.fromtimestamp(now_ts - 15 * 86400).astimezone().isoformat(timespec="seconds")

        os.makedirs(self.projects_dir, exist_ok=True)
        os.makedirs(self.annotations_dir, exist_ok=True)

        proj_demo_id = "ae3ba346-d261-4c06-a06c-f9a68a5ad8a9"
        with open(os.path.join(self.projects_dir, f"{proj_demo_id}.json"), "w", encoding="utf-8") as f:
            json.dump(
                {
                    "id": proj_demo_id,
                    "name": "我的项目",
                    "projectResources": {
                        "resources": [
                            {
                                "gitFolder": {
                                    "folderUri": "file:///c%3A/Users/Demo/Projects/%E6%88%91%E7%9A%84%E9%A1%B9%E7%9B%AE",
                                    "defaultBranch": "master",
                                }
                            }
                        ]
                    },
                },
                f,
                ensure_ascii=False,
            )

        root_id = "11111111-1111-4111-8111-111111111111"
        sub_db_id = "22222222-2222-4222-8222-222222222222"
        sub_chain_id = "33333333-3333-4333-8333-333333333333"
        sub_l2_id = "44444444-4444-4444-8444-444444444444"
        bg_orphan_id = "55555555-5555-4555-8555-555555555555"

        with open(os.path.join(self.annotations_dir, f"{root_id}.pbtxt"), "w", encoding="utf-8") as f:
            f.write('title:"示例核心任务"  pinned:true\n')

        conn = sqlite3.connect(self.conv_db_path)
        conn.execute(
            """CREATE TABLE conversation_summaries (
                conversation_id text PRIMARY KEY,
                title text NOT NULL DEFAULT "",
                preview text NOT NULL DEFAULT "",
                step_count integer NOT NULL DEFAULT 0,
                last_modified_time datetime NOT NULL,
                workspace_uris text NOT NULL,
                status text NOT NULL DEFAULT "",
                project_id text NOT NULL DEFAULT "",
                agent_name text NOT NULL DEFAULT "",
                parent_conversation_id text NOT NULL DEFAULT "",
                nesting_depth integer NOT NULL DEFAULT 0,
                last_user_input_time datetime NOT NULL
            )"""
        )
        conn.execute(
            "CREATE TABLE conversation_parents (conversation_id TEXT PRIMARY KEY, parent_id TEXT NOT NULL) WITHOUT ROWID"
        )
        rows_db = [
            (root_id, "示例旧标题", "", 5, iso_recent, "", "", proj_demo_id, "", "", 0, iso_recent),
            (sub_db_id, "Sub Research", "", 3, iso_recent2, "", "", proj_demo_id, "research", root_id, 1, iso_recent2),
            (sub_chain_id, "", "", 2, iso_recent2, "", "", proj_demo_id, "browser", "", 0, iso_recent2),
            (sub_l2_id, "Depth2 Worker", "", 1, iso_recent2, "", "", proj_demo_id, "translator", "", 2, iso_recent2),
            (bg_orphan_id, "", "", 2, iso_recent, "", "", proj_demo_id, "self", "", 0, iso_recent),
        ]
        conn.executemany("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows_db)
        conn.execute("INSERT INTO conversation_parents VALUES (?,?)", (sub_l2_id, sub_db_id))
        conn.commit()
        conn.close()

        def _write_tr(cid, steps_list):
            tdir = os.path.join(self.brain_dir, cid, ".system_generated", "logs")
            os.makedirs(tdir, exist_ok=True)
            tp = os.path.join(tdir, "transcript.jsonl")
            with open(tp, "w", encoding="utf-8") as f:
                for st in steps_list:
                    f.write(json.dumps(st, ensure_ascii=False) + "\n")
            return tp

        _write_tr(
            root_id,
            [
                {"step_index": 0, "type": "USER_INPUT", "created_at": iso_old, "content": "<USER_REQUEST>\n老对话\n</USER_REQUEST>"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": iso_old, "model": "gemini-4-hydrogen-high", "input_tokens": 90000, "cache_read_tokens": 0, "output_tokens": 1000},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "created_at": iso_recent, "model": "gemini-4-hydrogen-high", "input_tokens": 100000, "cache_read_tokens": 200000, "output_tokens": 2000, "tool_calls": [{"name": "read_file"}, {"name": "call_mcp_tool", "args": {"ServerName": '"local-html-opener"', "ToolName": '"open_local_html"'}}]},
                {"step_index": 3, "type": "CHECKPOINT", "created_at": iso_recent2, "input_tokens": 5000, "cache_read_tokens": 50000, "output_tokens": 500},
                {"step_index": 4, "type": "GENERIC", "created_at": iso_recent2, "content": f'Created the following subagent:\n{{"conversationId": "{sub_chain_id}"}}'},
            ],
        )
        _write_tr(
            sub_db_id,
            [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "created_at": iso_recent2, "model": "gemini-4-hydrogen-high", "input_tokens": 80000, "cache_read_tokens": 100000, "output_tokens": 3000, "tool_calls": [{"name": "run_command"}, {"name": "search_web"}]},
                {"step_index": 1, "type": "ERROR_MESSAGE", "created_at": iso_recent2, "error": "EOF"},
            ],
        )
        _write_tr(
            sub_chain_id,
            [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "created_at": iso_recent2, "model": "gemini-4-neon-xhigh", "input_tokens": 50000, "cache_read_tokens": 40000, "output_tokens": 1000, "tool_calls": [{"name": "read_file"}]},
            ],
        )
        _write_tr(
            sub_l2_id,
            [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "created_at": iso_recent2, "model": "gemini-4-hydrogen-high", "input_tokens": 20000, "cache_read_tokens": 0, "output_tokens": 500, "tool_calls": [{"name": "write_file"}]},
            ],
        )
        tr_bg = _write_tr(
            bg_orphan_id,
            [
                {"step_index": 0, "type": "USER_INPUT", "created_at": iso_recent, "content": "<USER_REQUEST>\n执行后台切片任务\n</USER_REQUEST>"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": iso_recent, "model": "gemini-4-hydrogen-high", "input_tokens": 30000, "cache_read_tokens": 10000, "output_tokens": 500, "tool_calls": [{"name": "run_command"}]},
            ],
        )
        return {
            "root_id": root_id,
            "sub_db_id": sub_db_id,
            "sub_chain_id": sub_chain_id,
            "sub_l2_id": sub_l2_id,
            "bg_orphan_id": bg_orphan_id,
            "tr_bg": tr_bg,
            "iso_recent": iso_recent,
        }

    def test_session_telemetry_tree_cache_and_non_interference(self):
        ids = self._seed_session_telemetry_fixture()
        self.dashboard_data._clear_caches()

        def _sha(p):
            with open(p, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()

        mon_hash_before = _sha(self.paths.MONITOR_LOG)
        led_hash_before = _sha(self.paths.LEDGER_PATH)
        dash_before = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)

        ov1 = self.session_telemetry.build_sessions_overview(window="7d", group_orphans=True)
        self.assertEqual(ov1["cacheStats"]["reparsed"], 5)
        self.assertTrue(os.path.isfile(self.paths.SESSION_CACHE_PATH))

        # Second call hits cache with zero reparsing
        ov2 = self.session_telemetry.build_sessions_overview(window="7d", group_orphans=True)
        self.assertEqual(ov2["cacheStats"]["reparsed"], 0)
        self.assertEqual(ov2["summary"]["rootSessions"], 1)
        self.assertEqual(ov2["summary"]["subagentNodes"], 4)

        root_item = next(s for s in ov2["sessions"] if s["id"] == ids["root_id"])
        self.assertEqual(root_item["projectName"], "我的项目")
        self.assertEqual(root_item["title"], "示例旧标题")
        # 7d window excludes step 0/1 (`iso_old`); root has steps 2+3=2, sub_db=2(step0+error), sub_chain=1, sub_l2=1 -> tree steps=6
        self.assertEqual(root_item["tree"]["steps"], 6)
        self.assertGreater(root_item["tree"]["subagentSharePct"], 0.0)
        child_ids = {c["id"]: c for c in root_item["children"]}
        self.assertIn(ids["sub_db_id"], child_ids)
        self.assertIn(ids["sub_chain_id"], child_ids)
        self.assertEqual(child_ids[ids["sub_chain_id"]]["linkSource"], "transcript")
        l2_children = [c["id"] for c in child_ids[ids["sub_db_id"]]["children"]]
        self.assertIn(ids["sub_l2_id"], l2_children)

        # Synthetic background group holds unparented self agent
        bg_groups = [s for s in ov2["sessions"] if s["isSyntheticGroup"]]
        self.assertEqual(len(bg_groups), 1)
        self.assertEqual(bg_groups[0]["children"][0]["id"], ids["bg_orphan_id"])

        # Read-only session_telemetry calls must not alter dashboard payloads
        dash_before_tr_append = self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)
        self.assertEqual(dash_before["periods"], dash_before_tr_append["periods"])
        self.assertEqual(dash_before["reconciliation"], dash_before_tr_append["reconciliation"])
        self.assertEqual(dash_before["models"], dash_before_tr_append["models"])

        # Cache invalidation when transcript file changes
        time.sleep(0.02)
        with open(ids["tr_bg"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "created_at": ids["iso_recent"], "model": "gemini-4-hydrogen-high", "input_tokens": 5000, "cache_read_tokens": 0, "output_tokens": 200}) + "\n")
        ov3 = self.session_telemetry.build_sessions_overview(window="7d", group_orphans=True)
        self.assertEqual(ov3["cacheStats"]["reparsed"], 1)

        # Detail view validates model breakdown, context health, MCP tool extraction & expensive steps
        det = self.session_telemetry.build_session_detail(ids["root_id"][:8], window="7d", top_steps=5, top_tools=10)
        self.assertTrue(det["ok"])
        self.assertEqual(det["contextHealth"]["compactions"], 1)
        self.assertEqual(det["contextHealth"]["errorSteps"], 1)
        tool_names = {t["tool"] for t in det["tools"]}
        self.assertIn("mcp:local-html-opener.open_local_html", tool_names)
        self.assertIn("read_file", tool_names)
        self.assertEqual(det["models"][0]["model"], "gemini-4-hydrogen-high")

        # Strict non-interference checks on disk files
        self.assertEqual(_sha(self.paths.MONITOR_LOG), mon_hash_before)
        self.assertEqual(_sha(self.paths.LEDGER_PATH), led_hash_before)

    def test_sidecar_sessions_endpoints_and_action_fallback(self):
        ids = self._seed_session_telemetry_fixture()
        self.sidecar_daemon.STATE.ui_token = "test-ui-tok-123"
        server = self.sidecar_daemon.ReusableThreadingHTTPServer(("127.0.0.1", 0), self.sidecar_daemon.SidecarRequestHandler)
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        th.start()
        try:
            def _post(path, body, tok="test-ui-tok-123"):
                headers = {"Content-Type": "application/json"}
                if tok:
                    headers["x-sidecar-token"] = tok
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(body).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5.0) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))

            with self.assertRaises(urllib.error.HTTPError) as ctx:
                _post("/api/sessions", {"window": "7d"}, tok="wrong")
            self.assertEqual(ctx.exception.code, 401)
            ctx.exception.close()

            code, ov = _post("/api/sessions", {"window": "7d"})
            self.assertEqual(code, 200)
            self.assertTrue(ov["ok"])
            self.assertGreaterEqual(len(ov["sessions"]), 1)

            code_d, det = _post("/api/session_detail", {"id": ids["root_id"], "window": "all"})
            self.assertEqual(code_d, 200)
            self.assertTrue(det["ok"])

            # Hot-reload action fallback routes
            code_a, ov_a = _post("/api/action", {"action": "sessions_overview", "window": "7d"})
            self.assertEqual(code_a, 200)
            self.assertTrue(ov_a["ok"])
        finally:
            server.shutdown()
            server.server_close()
            self.sidecar_daemon.STATE.ui_token = ""

    def test_cli_sessions(self):
        ids = self._seed_session_telemetry_fixture()
        with mock.patch.object(sys, "argv", ["agy-usage", "--sessions", "--days", "7"]):
            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                self.agy_usage.main()
            s_out = buf3.getvalue()
        self.assertIn("精细透视", s_out)
        self.assertIn("我的项目", s_out)

        with mock.patch.object(sys, "argv", ["agy-usage", "--session", ids["root_id"][:8]]):
            buf4 = io.StringIO()
            with redirect_stdout(buf4):
                self.agy_usage.main()
            d_out = buf4.getvalue()
        self.assertIn("会话精细剖析", d_out)
        self.assertIn("Sub Research", d_out)

    def test_coverage_partial_ignores_overnight_sleep_with_prior_baseline(self):
        now_dt = datetime.now()
        today_dt = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        if (now_dt - today_dt).total_seconds() < 900.0:
            # Skip sleep-boundary check right at midnight; test using a synthetic since_dt
            since_dt = now_dt - timedelta(hours=2)
        else:
            since_dt = today_dt

        since_ts = since_dt.timestamp()
        t_prior = since_ts - 3600.0
        t_wake = since_ts + 600.0
        gw_reset_iso = (now_dt + timedelta(days=5)).astimezone().isoformat(timespec="seconds")
        g5_reset_iso = (now_dt + timedelta(hours=3)).astimezone().isoformat(timespec="seconds")

        mon_rows = [
            {
                "ts": t_prior,
                "iso": datetime.fromtimestamp(t_prior).astimezone().isoformat(timespec="seconds"),
                "ok": True, "idleSec": 10.0, "localActive": 0, "changed": False,
                "g5": 0.0, "gw": 10.0, "c5": 0.0, "cw": 0.0, "events": [],
                "resets": {"g5": g5_reset_iso, "gw": gw_reset_iso, "c5": "", "cw": ""},
            },
            {
                "ts": t_wake,
                "iso": datetime.fromtimestamp(t_wake).astimezone().isoformat(timespec="seconds"),
                "ok": True, "idleSec": 0.0, "localActive": 1, "changed": True,
                "g5": 2.0, "gw": 10.5, "c5": 0.0, "cw": 0.0, "events": [],
                "resets": {"g5": g5_reset_iso, "gw": gw_reset_iso, "c5": "", "cw": ""},
            },
        ]
        # Turn finished after since_dt but BEFORE t_wake
        turn_ts = since_ts + 300.0
        ledger_rows = [
            {
                "ts": turn_ts,
                "startTs": turn_ts - 20.0,
                "startIso": datetime.fromtimestamp(turn_ts - 20.0).astimezone().isoformat(timespec="seconds"),
                "endIso": datetime.fromtimestamp(turn_ts).astimezone().isoformat(timespec="seconds"),
                "conversationId": "wake0001",
                "workspace": "ProjSleep",
                "model": "gemini-4-neon-xhigh",
                "status": "ok",
                "invocations": 1,
                "tokens": {"input": 1000000, "cacheRead": 0, "output": 0, "total": 1000000, "billedSteps": 1},
                "tokenSteps": [{"step": 0, "model": "gemini-4-neon-xhigh", "in": 1000000, "cache": 0, "out": 0}],
                "pools": {
                    "gemini_5h": {"start": 0.0, "end": 2.0, "delta": 2.0, "reset": False, "resetsAt": g5_reset_iso},
                    "gemini_weekly": {"start": 10.0, "end": 10.5, "delta": 0.5, "reset": False, "resetsAt": gw_reset_iso},
                },
            }
        ]
        rec = self.agy_usage.reconcile_shared_pools(
            ledger_rows, mon_rows, {"gemini-4-neon-xhigh": 0.5}, since_dt, five_h_to_weekly=0.25
        )
        self.assertFalse(rec["coveragePartial"])
        self.assertAlmostEqual(rec["gemini"]["poolTotal"], 0.5, places=4)
        self.assertAlmostEqual(rec["gemini"]["localEst"], 0.5, places=4)
        self.assertAlmostEqual(rec["gemini"]["externalTotal"], 0.0, places=4)

    def test_session_telemetry_step_index_rollback_and_corrupt_cache_rebuild(self):
        self._seed_sample_logs()
        now_ts = time.time()
        at1 = datetime.fromtimestamp(now_ts - 120).astimezone().isoformat(timespec="seconds")
        at2 = datetime.fromtimestamp(now_ts - 60).astimezone().isoformat(timespec="seconds")

        root_cid = "aaaa1111-1111-4111-8111-111111111111"
        child_cid = "bbbb2222-2222-4222-8222-222222222222"
        for cid, steps in (
            (
                root_cid,
                [
                    {"step_index": 0, "type": "USER_INPUT", "created_at": at1, "content": "<USER_REQUEST>\nRollback root\n</USER_REQUEST>"},
                    {"step_index": 1, "type": "GENERIC", "created_at": at1, "content": f'Created the following subagent:\n{{"conversationId": "{child_cid}"}}'},
                ],
            ),
            (
                child_cid,
                [
                    {"step_index": 5, "type": "PLANNER_RESPONSE", "created_at": at1, "model": "gemini-4-carbon-high", "input_tokens": 100000, "cache_read_tokens": 0, "output_tokens": 0},
                    {"step_index": 5, "type": "PLANNER_RESPONSE", "created_at": at2, "model": "gemini-4-carbon-high", "input_tokens": 200000, "cache_read_tokens": 0, "output_tokens": 0},
                ],
            ),
        ):
            tdir = os.path.join(self.brain_dir, cid, ".system_generated", "logs")
            os.makedirs(tdir, exist_ok=True)
            with open(os.path.join(tdir, "transcript.jsonl"), "w", encoding="utf-8") as f:
                for st in steps:
                    f.write(json.dumps(st) + "\n")

        # Write a corrupted cache missing "" at models[0]
        with open(self.paths.SESSION_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump({"version": self.session_telemetry.CACHE_VERSION, "models": ["wrong-model"], "tools": [], "entries": {}}, f)

        self.agy_usage.set_rate_preset("ultra_5x")
        self.dashboard_data._clear_caches()
        ov = self.session_telemetry.build_sessions_overview(window="7d", group_orphans=True)
        root_item = next(s for s in ov["sessions"] if s["id"] == root_cid)
        # Child had two rolled-back step_index=5 entries (100k + 200k = 300k), not overwritten
        self.assertEqual(root_item["tree"]["steps"], 2)
        self.assertEqual(root_item["tree"]["totTok"], 300000)
        self.assertEqual(root_item["mainModel"], "gemini-4-carbon-high")
        # Root has 0 self steps; child uses preset -> tree rateQuality must be 'preset'
        self.assertEqual(root_item["tree"]["rateQuality"], "preset")

    def test_shared_l1_calibration_cache_reuse_between_dashboard_and_sessions(self):
        self._seed_session_telemetry_fixture()
        self.dashboard_data._clear_caches()

        orig_clean = self.agy_monitor.clean_monitor_timeline
        orig_cal = self.agy_usage.calibrate_weekly_model_rates
        with mock.patch.object(self.agy_monitor, "clean_monitor_timeline", wraps=orig_clean) as spy_clean, \
             mock.patch.object(self.agy_usage, "calibrate_weekly_model_rates", wraps=orig_cal) as spy_cal:
            self.dashboard_data.build_dashboard_payload(window="24h", recent_n=10, live=False)
            self.session_telemetry.build_sessions_overview(window="week")
            self.session_telemetry.build_session_detail("11111111", window="all")
            self.assertEqual(spy_clean.call_count, 1)
            self.assertEqual(spy_cal.call_count, 1)

            # Explicit cache clear invalidates shared L1 cache
            self.dashboard_data._clear_caches()
            self.session_telemetry.build_sessions_overview(window="week")
            self.assertEqual(spy_clean.call_count, 2)
            self.assertEqual(spy_cal.call_count, 2)

    def test_dashboard_ui_sessions_i18n_and_opt_proj_all_safety(self):
        import re
        import dashboard_ui

        html = dashboard_ui.DASHBOARD_HTML
        m_i18n = re.search(
            r"'zh-CN':\s*\{(.*?)\n      \},\s*\n      'en':\s*\{(.*?)\n      \},",
            html,
            re.S,
        )
        self.assertIsNotNone(m_i18n)
        zh_block, en_block = m_i18n.group(1), m_i18n.group(2)
        zh_keys = set(re.findall(r"^\s+([a-zA-Z0-9_]+):", zh_block, re.M))
        en_keys = set(re.findall(r"^\s+([a-zA-Z0-9_]+):", en_block, re.M))
        self.assertEqual(zh_keys, en_keys)
        self.assertIn("sessBgGroupTitle", en_keys)
        self.assertFalse(re.search(r"[\u4e00-\u9fff]", en_block))

        self.assertIn('id="optProjAll"', html)
        self.assertIn('<option value="" id="optProjAll">${esc(t.optProjAll)}', html)
        self.assertIn("const optProjAll = document.getElementById('optProjAll');", html)
        self.assertIn("if (optProjAll) optProjAll.textContent = t.optProjAll;", html)
        self.assertIn("s.isSyntheticGroup ? t.sessBgGroupTitle(fmtProjName(s.projectName)) : s.title", html)

        html_ids = set(re.findall(r"""id=["']([^"']+)["']""", html))
        m_apply = re.search(r"function applyStaticI18n\(\)\s*\{(.*?)\n    \}", html, re.S)
        self.assertIsNotNone(m_apply)
        called_ids = re.findall(r"""getElementById\(["']([^"']+)["']\)""", m_apply.group(1))
        self.assertTrue(len(called_ids) > 0)
        for cid in called_ids:
            self.assertIn(cid, html_ids)

    def test_mixed_plan_execute_turn_splits_pools_and_3p_weights(self):
        # Verify per-pool token weights: Gemini 1:0.05:5 vs 3P (Claude/GPT) 1:0.04:4
        self.assertEqual(self.agy_usage.model_token_weights("gemini-4-neon-xhigh"), (1.0, 0.05, 5.0))
        self.assertEqual(self.agy_usage.model_token_weights("claude-opus-5-5-high"), (1.0, 0.04, 4.0))
        self.assertAlmostEqual(
            self.agy_usage.eq_input_1m({"input": 100_000, "cacheRead": 100_000, "output": 1_000}, "claude-opus-5-5-high"),
            0.108,
            places=6,
        )
        self.assertAlmostEqual(
            self.agy_usage.eq_input_1m({"input": 200_000, "cacheRead": 100_000, "output": 2_000}, "gemini-4-neon-xhigh"),
            0.215,
            places=6,
        )

        # Mixed turn: Claude planning step + Gemini execution step + uncalibrated Gemini sibling
        now_dt = datetime.now().replace(microsecond=0)
        t0 = now_dt - timedelta(minutes=2)
        t1 = now_dt - timedelta(minutes=1)
        mixed_row = {
            "ts": t1.timestamp(),
            "startTs": t0.timestamp(),
            "startIso": t0.astimezone().isoformat(timespec="seconds"),
            "endIso": t1.astimezone().isoformat(timespec="seconds"),
            "status": "ok",
            "workspace": "alpha-proj",
            "model": "claude-opus-5-5-high",
            "invocations": 2,
            "tokens": {
                "input": 300_000,
                "cacheRead": 200_000,
                "output": 3_000,
                "total": 503_000,
                "billedSteps": 2,
                "models": ["claude-opus-5-5-high", "gemini-4-neon-xhigh"],
            },
            "tokenSteps": [
                {
                    "step": 1,
                    "at": t0.astimezone().isoformat(timespec="seconds"),
                    "type": "PLANNER_RESPONSE",
                    "in": 100_000,
                    "cache": 100_000,
                    "out": 1_000,
                    "model": "claude-opus-5-5-high",
                },
                {
                    "step": 2,
                    "at": t1.astimezone().isoformat(timespec="seconds"),
                    "type": "PLANNER_RESPONSE",
                    "in": 200_000,
                    "cache": 100_000,
                    "out": 2_000,
                    "model": "gemini-4-neon-xhigh",
                },
            ],
            "pools": {
                "gemini_5h": {"start": 1.0, "end": 1.086, "delta": 0.086, "reset": False, "resetsAt": "2026-12-20T00:00:00Z"},
                "gemini_weekly": {"start": 5.0, "end": 5.0215, "delta": 0.0215, "reset": False, "resetsAt": "2026-12-25T00:00:00Z"},
                "claude_gpt_weekly": {"start": 10.0, "end": 11.08, "delta": 1.08, "reset": False, "resetsAt": "2026-12-25T00:00:00Z"},
            },
        }
        rates = {"claude-opus-5-5-high": 10.0, "gemini-4-neon-xhigh": 0.10}
        self.assertTrue(self.agy_usage.row_touches_pool(mixed_row, "gemini"))
        self.assertTrue(self.agy_usage.row_touches_pool(mixed_row, "claude_gpt"))
        self.assertAlmostEqual(
            self.agy_usage.row_pool_theoretical_weekly(mixed_row, rates, "claude_gpt"),
            1.08,
            places=6,
        )
        self.assertAlmostEqual(
            self.agy_usage.row_pool_theoretical_weekly(mixed_row, rates, "gemini"),
            0.0215,
            places=6,
        )

        # Partial calibration in same pool keeps calibrated portion instead of returning None
        partial_row = dict(mixed_row)
        partial_row["tokenSteps"] = list(mixed_row["tokenSteps"]) + [
            {
                "step": 3,
                "at": t1.astimezone().isoformat(timespec="seconds"),
                "type": "PLANNER_RESPONSE",
                "in": 50_000,
                "cache": 0,
                "out": 0,
                "model": "gemini-unknown-experimental",
            }
        ]
        self.assertAlmostEqual(
            self.agy_usage.row_pool_theoretical_weekly(partial_row, rates, "gemini"),
            0.0215,
            places=6,
        )

        self.agy_usage.annotate_pool_anomalies([mixed_row])
        s = self.agy_usage.summarize_period([mixed_row], now_dt - timedelta(hours=1), rates)
        self.assertAlmostEqual(s["local_est_cw"], 1.08, places=6)
        self.assertAlmostEqual(s["local_est_gw"], 0.0215, places=6)
        self.assertEqual(s["cg_steps"], 1)
        self.assertEqual(s["gem_steps"], 1)
        self.assertEqual(s["cg_in_tok"], 100_000)
        self.assertEqual(s["gem_in_tok"], 200_000)
        self.assertAlmostEqual(s["active_cw"], 1.08, places=6)
        self.assertAlmostEqual(s["active_gw"], 0.0215, places=6)

        # Dashboard attribution buckets split mixed turn cleanly across both pools
        buckets = self.dashboard_data._build_attribution_buckets(
            "24h", now_dt, now_dt - timedelta(hours=2), [mixed_row], [], rates
        )
        self.assertAlmostEqual(sum(b["cwLocal"] for b in buckets), 1.08, places=4)
        self.assertAlmostEqual(sum(b["gwLocal"] for b in buckets), 0.0215, places=4)

        # Dashboard model rows use 3P weights for Claude (1.08%) and Gemini weights for Gemini (0.0215%)
        m_rows = {r["model"]: r for r in self.dashboard_data._build_model_rows([mixed_row], rates, {})}
        self.assertAlmostEqual(m_rows["claude-opus-5-5-high"]["estGw"], 1.08, places=4)
        self.assertAlmostEqual(m_rows["gemini-4-neon-xhigh"]["estGw"], 0.0215, places=4)

        # Rule A uses ONLY Gemini portion (0.0215%), NOT Claude's 1.08%
        clean_rows = [
            {
                "ts": t0.timestamp() - 60.0,
                "iso": (t0 - timedelta(seconds=60)).astimezone().isoformat(timespec="seconds"),
                "gw": 5.0, "raw_gw": 5.0, "g5": 1.0, "raw_g5": 1.0, "dgw": 0.0, "dg5": 0.0,
                "cw": 10.0, "raw_cw": 10.0, "c5": 0.0, "raw_c5": 0.0, "dcw": 0.0, "dc5": 0.0,
                "idle": True, "pool_gaps": {"gw": 60.0, "cw": 60.0},
                "window_resets": {"g5": False, "gw": False, "c5": False, "cw": False},
                "reset_flags": {"g5": False, "gw": False, "c5": False, "cw": False},
            },
            {
                "ts": t0.timestamp() - 10.0,
                "iso": (t0 - timedelta(seconds=10)).astimezone().isoformat(timespec="seconds"),
                "gw": 5.5, "raw_gw": 5.5, "g5": 3.0, "raw_g5": 3.0, "dgw": 0.5, "dg5": 2.0,
                "cw": 10.0, "raw_cw": 10.0, "c5": 0.0, "raw_c5": 0.0, "dcw": 0.0, "dc5": 0.0,
                "idle": True, "pool_gaps": {"gw": 50.0, "cw": 50.0},
                "window_resets": {"g5": False, "gw": False, "c5": False, "cw": False},
                "reset_flags": {"g5": False, "gw": False, "c5": False, "cw": False},
            },
        ]
        corrected, meta = self.agy_usage.apply_local_token_correction(clean_rows, [mixed_row], rates)
        self.assertAlmostEqual(meta["tokenCorrectedGw"], 0.0215, places=4)
        self.assertAlmostEqual(corrected[1]["dgw_active"], 0.0215, places=4)

    def test_same_pool_overlap_calibration_and_in_flight_swarm_isolation(self):
        base_ts = 1796000000.0

        def _row(s_off, e_off, model, in_tok, gw_s, gw_e, cw_s=0.0, cw_e=0.0, steps=None):
            s_ep, e_ep = base_ts + s_off, base_ts + e_off
            r = {
                "ts": e_ep,
                "startTs": s_ep,
                "startIso": datetime.fromtimestamp(s_ep).astimezone().isoformat(timespec="seconds"),
                "endIso": datetime.fromtimestamp(e_ep).astimezone().isoformat(timespec="seconds"),
                "status": "ok",
                "model": model,
                "tokens": {"input": in_tok, "cacheRead": 0, "output": 0, "total": in_tok, "billedSteps": 1},
                "pools": {
                    "gemini_5h": {"start": gw_s * 4.0, "end": gw_e * 4.0, "delta": (gw_e - gw_s) * 4.0, "reset": False, "resetsAt": "2026-12-20T00:00:00Z"},
                    "gemini_weekly": {"start": gw_s, "end": gw_e, "delta": gw_e - gw_s, "reset": False, "resetsAt": "2026-12-25T00:00:00Z"},
                    "claude_gpt_weekly": {"start": cw_s, "end": cw_e, "delta": cw_e - cw_s, "reset": False, "resetsAt": "2026-12-25T00:00:00Z"},
                },
            }
            if steps is not None:
                r["tokenSteps"] = steps
                r["tokens"]["billedSteps"] = len(steps)
            return r

        # Cross-pool concurrent overlap: Claude and Gemini run simultaneously [0..60] & [10..50]
        r_cg = _row(0, 60, "claude-opus-5-5-high", 100_000, 1.0, 1.0, cw_s=0.0, cw_e=1.0)  # true 10.0%/1M
        r_gem = _row(10, 50, "gemini-4-neon-xhigh", 1_000_000, 1.0, 1.125, cw_s=0.0, cw_e=1.0)  # true 0.125%/1M

        # Poisoned Gemini turn overlapped by an in-flight swarm row (`extra_overlap_rows`) at [200..260]
        r_gem_poison = _row(200, 260, "gemini-4-carbon-high", 100_000, 2.0, 5.0)  # bogus 30%/1M due to swarm!
        r_gem_clean = _row(400, 440, "gemini-4-carbon-high", 200_000, 5.0, 5.10)  # true 0.50%/1M
        in_flight_swarm = {
            "ts": base_ts + 250,
            "startTs": base_ts + 210,
            "status": "transcript_only",
            "model": "gemini-4-carbon-high",
            "tokens": {"input": 500_000, "cacheRead": 0, "output": 0, "billedSteps": 1},
        }

        # Pass-2 mixed cross-pool turn: known Claude (10%/1M) + unknown Gemini (`gemini-4-hydrogen-xhigh`, true 0.0625%/1M)
        r_mix_cross = _row(
            600,
            660,
            "claude-opus-5-5-high",
            1_100_000,
            6.0,
            6.0625,
            cw_s=2.0,
            cw_e=3.0,
            steps=[
                {"step": 1, "at": "", "type": "PLANNER_RESPONSE", "in": 100_000, "cache": 0, "out": 0, "model": "claude-opus-5-5-high"},
                {"step": 2, "at": "", "type": "PLANNER_RESPONSE", "in": 1_000_000, "cache": 0, "out": 0, "model": "gemini-4-hydrogen-xhigh"},
            ],
        )

        rows = [r_cg, r_gem, r_gem_poison, r_gem_clean, r_mix_cross]
        self.agy_usage.annotate_pool_anomalies(rows)
        ov, cl = self.agy_usage.build_overlap_clusters(rows)
        # Global overlap includes both cross-pool turns
        self.assertIn(0, ov)
        self.assertIn(1, ov)

        rates, _ = self.agy_usage.calibrate_weekly_model_rates(
            rows, ov, cl, gem_ratio=4.0, extra_overlap_rows=[in_flight_swarm]
        )
        self.assertAlmostEqual(rates["claude-opus-5-5-high"], 10.0, places=4)
        self.assertAlmostEqual(rates["gemini-4-neon-xhigh"], 0.125, places=4)
        # In-flight swarm excluded r_gem_poison so carbon calibrated strictly from r_gem_clean
        self.assertAlmostEqual(rates["gemini-4-carbon-high"], 0.50, places=4)
        # Pass-2 solved unknown Gemini model without subtracting Claude's known_est
        self.assertAlmostEqual(rates["gemini-4-hydrogen-xhigh"], 0.0625, places=4)

    def test_detect_quota_week_start_preserves_first_spend_with_server_clock_lead(self):
        # Reset at 19:06:42 -> first turn runs 20:08:56..20:10:07 -> monitor tick 20:10:11 reports cw=2.7026%
        # with resetsAt quantized +14s ahead (20:10:25 + 7d). Week start must pull back so 2.7026% is NOT dropped.
        reset_dt = datetime(2026, 12, 8, 19, 6, 42)
        t_pre0 = datetime(2026, 12, 8, 20, 9, 10)
        t_turn_s = datetime(2026, 12, 8, 20, 8, 56)
        t_turn_e = datetime(2026, 12, 8, 20, 10, 7)
        t_first_mon = datetime(2026, 12, 8, 20, 10, 11)
        t_last_mon = datetime(2026, 12, 10, 21, 0, 0)
        resets_at_dt = datetime(2026, 12, 15, 20, 10, 25)
        resets_at_iso = resets_at_dt.astimezone().isoformat(timespec="seconds")

        gem_res_iso = (datetime(2026, 12, 13, 8, 0, 0)).astimezone().isoformat(timespec="seconds")

        def _mon(dt, cw, res_cw="", idle_s=10):
            return {
                "ts": dt.timestamp(),
                "iso": dt.astimezone().isoformat(timespec="seconds"),
                "ok": True,
                "g5": 0.0, "gw": 10.0, "c5": 0.0, "cw": cw,
                "dg5": 0.0, "dgw": 0.0, "dc5": 0.0, "dcw": 0.0,
                "idleSec": idle_s, "localActive": 1, "events": [],
                "resets": {"g5": "", "gw": gem_res_iso, "c5": "", "cw": res_cw},
            }

        mon_rows = [
            _mon(reset_dt - timedelta(minutes=1), 90.0, reset_dt.astimezone().isoformat(timespec="seconds")),
            _mon(reset_dt, 0.0, ""),
            _mon(t_pre0, 0.0, ""),
            _mon(t_first_mon, 2.7026, resets_at_iso),
            _mon(t_last_mon, 99.8234, resets_at_iso),
        ]
        led_rows = [
            {
                "ts": t_turn_e.timestamp(),
                "startTs": t_turn_s.timestamp(),
                "startIso": t_turn_s.astimezone().isoformat(timespec="seconds"),
                "endIso": t_turn_e.astimezone().isoformat(timespec="seconds"),
                "status": "ok",
                "model": "claude-opus-5-5-high",
                "tokens": {"input": 270_260, "cacheRead": 0, "output": 0, "total": 270_260, "billedSteps": 1},
                "pools": {
                    "claude_gpt_weekly": {"start": 0.0, "end": 2.7026, "delta": 2.7026, "reset": False, "resetsAt": resets_at_iso},
                },
            }
        ]
        clean = self.agy_monitor.clean_monitor_timeline(mon_rows)
        cg_wk = self.agy_usage.detect_quota_week_start(
            led_rows, datetime(2026, 12, 1), monitor_rows=mon_rows, pool_key="claude_gpt_weekly", clean_rows=clean
        )
        self.assertGreaterEqual(cg_wk, reset_dt)
        self.assertLessEqual(cg_wk, t_turn_s)

        rec = self.agy_usage.reconcile_shared_pools(
            led_rows, mon_rows, {"claude-opus-5-5-high": 10.0}, cg_wk
        )
        self.assertAlmostEqual(rec["claude_gpt"]["poolTotal"], 99.8234, places=4)
        self.assertAlmostEqual(rec["claude_gpt"]["startClean"], 0.0, places=4)

        # Also verify offline/between-ticks reset where first tick of new week already has cw=2.7026
        mon_gap_reset = [
            _mon(reset_dt - timedelta(minutes=1), 90.0, reset_dt.astimezone().isoformat(timespec="seconds")),
            _mon(t_first_mon, 2.7026, resets_at_iso),
            _mon(t_last_mon, 99.8234, resets_at_iso),
        ]
        cg_wk_gap = self.agy_usage.detect_quota_week_start(
            led_rows, datetime(2026, 12, 1), monitor_rows=mon_gap_reset, pool_key="claude_gpt_weekly"
        )
        self.assertLessEqual(cg_wk_gap, t_turn_s)
        self.assertGreater(cg_wk_gap, reset_dt - timedelta(minutes=1))
        rec_gap = self.agy_usage.reconcile_shared_pools(
            led_rows, mon_gap_reset, {"claude-opus-5-5-high": 10.0}, cg_wk_gap
        )
        self.assertAlmostEqual(rec_gap["claude_gpt"]["poolTotal"], 99.8234, places=4)

        # Lead > 300s (e.g. 2 hours) must NOT pull back
        far_resets_iso = (datetime(2026, 12, 15, 22, 30, 0)).astimezone().isoformat(timespec="seconds")
        mon_far = [
            _mon(reset_dt, 0.0, ""),
            _mon(t_first_mon, 1.0, far_resets_iso),
        ]
        wk_far = self.agy_usage.detect_quota_week_start([], datetime(2026, 12, 1), monitor_rows=mon_far, pool_key="claude_gpt_weekly")
        self.assertEqual(wk_far, datetime(2026, 12, 8, 22, 30, 0))

    def test_unlabeled_checkpoint_never_billed_to_third_party_pool(self):
        self.assertGreaterEqual(self.session_telemetry.CACHE_VERSION, 3)

        # (a) Pure Claude turn with unlabeled CHECKPOINT -> CHECKPOINT must go to "auto", NOT Claude
        pure_cg_row = {
            "model": "claude-opus-5-5-high",
            "tokenSteps": [
                {"step": 1, "type": "PLANNER_RESPONSE", "in": 100_000, "cache": 0, "out": 1_000, "model": "claude-opus-5-5-high"},
                {"step": 2, "type": "CHECKPOINT", "in": 500_000, "cache": 0, "out": 5_000},
                {"step": 3, "type": "PLANNER_RESPONSE", "in": 50_000, "cache": 0, "out": 500, "model": "claude-opus-5-5-high"},
            ],
        }
        by_m_cg = self.agy_usage.split_turn_steps_by_model(pure_cg_row)
        self.assertEqual(by_m_cg["claude-opus-5-5-high"]["input"], 150_000)
        self.assertEqual(by_m_cg["auto"]["input"], 500_000)

        # (b) Mixed Claude -> unlabeled CHECKPOINT -> Gemini turn -> CHECKPOINT attaches to Gemini, NOT Claude
        mixed_row = {
            "model": "claude-opus-5-5-high",
            "tokenSteps": [
                {"step": 1, "type": "PLANNER_RESPONSE", "in": 100_000, "cache": 0, "out": 0, "model": "claude-opus-5-5-high"},
                {"step": 2, "type": "CHECKPOINT", "in": 400_000, "cache": 0, "out": 0},
                {"step": 3, "type": "PLANNER_RESPONSE", "in": 80_000, "cache": 0, "out": 0, "model": "gemini-4-neon-xhigh"},
            ],
        }
        by_m_mix = self.agy_usage.split_turn_steps_by_model(mixed_row)
        self.assertEqual(by_m_mix["claude-opus-5-5-high"]["input"], 100_000)
        self.assertEqual(by_m_mix["gemini-4-neon-xhigh"]["input"], 480_000)
        self.assertNotIn("auto", by_m_mix)

        # (c) Live transcript parser & session_telemetry parser both keep unlabeled CHECKPOINT out of Claude
        cid = "aaaaaaaa-1111-2222-3333-444444444444"
        tdir = os.path.join(self.brain_dir, cid, ".system_generated", "logs")
        os.makedirs(tdir, exist_ok=True)
        now_dt = datetime.now().replace(microsecond=0)
        t_iso = (now_dt - timedelta(minutes=2)).astimezone().isoformat(timespec="seconds")
        tp = os.path.join(tdir, "transcript.jsonl")
        with open(tp, "w", encoding="utf-8") as f:
            f.write(json.dumps({
                "step_index": 1, "type": "PLANNER_RESPONSE", "created_at": t_iso,
                "model": "claude-opus-5-5-high", "input_tokens": 100_000, "cache_read_tokens": 0, "output_tokens": 0,
            }) + "\n")
            f.write(json.dumps({
                "step_index": 2, "type": "CHECKPOINT", "created_at": t_iso,
                "input_tokens": 900_000, "cache_read_tokens": 0, "output_tokens": 0,
            }) + "\n")

        self.agy_usage.clear_live_transcript_cache()
        tp_st = os.stat(tp)
        live_steps = self.agy_usage._read_transcript_billed_steps_cached(tp, tp_st.st_mtime_ns, tp_st.st_size)
        self.assertEqual(live_steps[0][3], "claude-opus-5-5-high")
        self.assertEqual(live_steps[1][3], "auto")

        # Seed a single calibrated Claude ledger turn so session_telemetry has exact 10%/1M rate
        led_t0 = (now_dt - timedelta(minutes=10)).timestamp()
        led_t1 = (now_dt - timedelta(minutes=9)).timestamp()
        cal_row = {
            "ts": led_t1,
            "startTs": led_t0,
            "startIso": datetime.fromtimestamp(led_t0).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(led_t1).astimezone().isoformat(timespec="seconds"),
            "status": "ok",
            "model": "claude-opus-5-5-high",
            "conversationId": "other001",
            "tokens": {"input": 100_000, "cacheRead": 0, "output": 0, "total": 100_000, "billedSteps": 1},
            "pools": {
                "claude_gpt_weekly": {"start": 0.0, "end": 1.0, "delta": 1.0, "reset": False, "resetsAt": (now_dt + timedelta(days=5)).astimezone().isoformat(timespec="seconds")},
            },
        }
        with open(self.paths.LEDGER_PATH, "w", encoding="utf-8") as f:
            f.write(json.dumps(cal_row) + "\n")

        self.dashboard_data._clear_caches()
        ov = self.session_telemetry.build_sessions_overview(window="7d")
        # Only 100k Claude tokens billed (1.0%), NOT 1.0M (10.0%)!
        self.assertAlmostEqual(ov["summary"]["cgWeeklyPct"], 1.0, places=4)
        self.assertEqual(ov["summary"]["uncalibratedTok"], 900_000)

    def test_step_model_mismatch_turn_measured_delta_and_cli_split_tables(self):
        # Reproduce hook_m=claude with actual Gemini steps (e.g. mid-session model switch)
        base_ts = 1796100000.0
        mismatch_row = {
            "ts": base_ts + 20,
            "startTs": base_ts,
            "startIso": datetime.fromtimestamp(base_ts).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 20).astimezone().isoformat(timespec="seconds"),
            "status": "ok",
            "workspace": "beta-proj",
            "model": "claude-opus-5-5-high",
            "invocations": 1,
            "tokens": {"input": 150_000, "cacheRead": 0, "output": 800, "total": 150_800, "billedSteps": 1},
            "tokenSteps": [
                {"step": 1, "at": "", "type": "PLANNER_RESPONSE", "in": 150_000, "cache": 0, "out": 800, "model": "gemini-4-hydrogen-xhigh"}
            ],
            "pools": {
                "gemini_5h": {"start": 10.0, "end": 10.03854, "delta": 0.03854, "reset": False, "resetsAt": "2026-12-20T00:00:00Z"},
                "gemini_weekly": {"start": 20.0, "end": 20.009635, "delta": 0.009635, "reset": False, "resetsAt": "2026-12-25T00:00:00Z"},
                "claude_gpt_weekly": {"start": 50.0, "end": 50.0, "delta": 0.0, "reset": False, "resetsAt": "2026-12-25T00:00:00Z"},
            },
        }
        self.agy_usage.annotate_pool_anomalies([mismatch_row])
        obs_v, obs_kind = self.agy_usage.turn_measured_weekly_delta(mismatch_row, five_h_to_weekly=0.25)
        self.assertEqual(obs_kind, "ok")
        self.assertAlmostEqual(obs_v, 0.009635, places=6)

        items = self.agy_usage.build_recent_display_items([mismatch_row], expand_subagents=False)
        met = self.agy_usage.compute_display_item_metrics(
            items[0], set(), {"gemini-4-hydrogen-xhigh": 0.0625, "claude-opus-5-5-high": 10.0}
        )
        self.assertIn("hydrogen-xhigh", met["m_disp"])
        self.assertIn("0.0096%", met["obs_str"])

        # print_model_table must display both Gemini and Claude/GPT pool totals when Claude/GPT is present
        cg_row = {
            "ts": base_ts + 100,
            "startTs": base_ts + 80,
            "startIso": datetime.fromtimestamp(base_ts + 80).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 100).astimezone().isoformat(timespec="seconds"),
            "status": "ok",
            "model": "claude-opus-5-5-high",
            "invocations": 1,
            "tokens": {"input": 100_000, "cacheRead": 0, "output": 0, "total": 100_000, "billedSteps": 1},
            "pools": {},
        }
        import contextlib

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.agy_usage.print_model_table(
                [mismatch_row, cg_row],
                {"gemini-4-hydrogen-xhigh": 0.0625, "claude-opus-5-5-high": 10.0},
                {"gemini-4-hydrogen-xhigh": [0.0625], "claude-opus-5-5-high": [10.0]},
            )
        out = buf.getvalue()
        self.assertIn("3P 1:0.04:4", out)
        self.assertIn("Claude/GPT 池理论合计", out)
        self.assertIn("1.0000%", out)

    def test_exhausted_ceiling_clamp_and_cluster_between_reset_excluded_from_calibration(self):
        base_ts = 1796200000.0
        r1 = "2026-12-15T12:00:00Z"
        r2 = "2026-12-22T12:00:00Z"

        # Clean Claude sample: 10.0%/1M
        clean_cg = {
            "ts": base_ts + 20, "startTs": base_ts,
            "startIso": datetime.fromtimestamp(base_ts).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 20).astimezone().isoformat(timespec="seconds"),
            "status": "ok", "model": "claude-opus-5-5-high",
            "tokens": {"input": 200_000, "cacheRead": 0, "output": 0, "total": 200_000, "billedSteps": 1},
            "pools": {"claude_gpt_weekly": {"start": 80.0, "end": 82.0, "delta": 2.0, "reset": False, "resetsAt": r1}},
        }
        # Ceiling-clamped exhaustion turn: 99.823 -> 100.0 (clipped delta 0.177% on 0.2M = 0.885%/1M!)
        clamped_cg = {
            "ts": base_ts + 120, "startTs": base_ts + 100,
            "startIso": datetime.fromtimestamp(base_ts + 100).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 120).astimezone().isoformat(timespec="seconds"),
            "status": "ok", "model": "claude-opus-5-5-high",
            "tokens": {"input": 200_000, "cacheRead": 0, "output": 0, "total": 200_000, "billedSteps": 1},
            "pools": {"claude_gpt_weekly": {"start": 99.823, "end": 100.0, "delta": 0.177, "reset": False, "resetsAt": r1}},
        }
        # Already exhausted 100 -> 100 turn (delta 0.0)
        exhausted_cg = {
            "ts": base_ts + 220, "startTs": base_ts + 200,
            "startIso": datetime.fromtimestamp(base_ts + 200).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 220).astimezone().isoformat(timespec="seconds"),
            "status": "ok", "model": "claude-opus-5-5-high",
            "tokens": {"input": 200_000, "cacheRead": 0, "output": 0, "total": 200_000, "billedSteps": 1},
            "pools": {"claude_gpt_weekly": {"start": 100.0, "end": 100.0, "delta": 0.0, "reset": False, "resetsAt": r1}},
        }

        # Overlapping 2-turn Gemini cluster crossing weekly reset boundary (r1 -> r2):
        # min(80, 0)=0, max(85, 2)=85 would produce bogus 85%/0.2M = 425%/1M if not excluded!
        c_before = {
            "ts": base_ts + 420, "startTs": base_ts + 400,
            "startIso": datetime.fromtimestamp(base_ts + 400).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 420).astimezone().isoformat(timespec="seconds"),
            "status": "ok", "model": "gemini-4-neon-xhigh",
            "tokens": {"input": 100_000, "cacheRead": 0, "output": 0, "total": 100_000, "billedSteps": 1},
            "pools": {
                "gemini_5h": {"start": 20.0, "end": 20.05, "delta": 0.05, "reset": False, "resetsAt": r1},
                "gemini_weekly": {"start": 80.0, "end": 80.0125, "delta": 0.0125, "reset": False, "resetsAt": r1},
            },
        }
        c_after = {
            "ts": base_ts + 435, "startTs": base_ts + 410,
            "startIso": datetime.fromtimestamp(base_ts + 410).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 435).astimezone().isoformat(timespec="seconds"),
            "status": "ok", "model": "gemini-4-neon-xhigh",
            "tokens": {"input": 100_000, "cacheRead": 0, "output": 0, "total": 100_000, "billedSteps": 1},
            "pools": {
                "gemini_5h": {"start": 0.0, "end": 0.05, "delta": 0.05, "reset": False, "resetsAt": r2},
                "gemini_weekly": {"start": 0.0, "end": 0.0125, "delta": 0.0125, "reset": False, "resetsAt": r2},
            },
        }

        rows = [clean_cg, clamped_cg, exhausted_cg, c_before, c_after]
        self.agy_usage.annotate_pool_anomalies(rows)
        ov, cl = self.agy_usage.build_overlap_clusters(rows)
        rates, samples = self.agy_usage.calibrate_weekly_model_rates(rows, ov, cl, gem_ratio=4.0)

        self.assertAlmostEqual(rates["claude-opus-5-5-high"], 10.0, places=4)
        self.assertEqual(len(samples["claude-opus-5-5-high"]), 1)
        self.assertNotIn("gemini-4-neon-xhigh", rates)

    def test_external_bursts_mixed_turn_uncalibrated_gemini_no_claude_leakage(self):
        base_ts = 1796300000.0
        # Mixed turn: Claude (calibrated, delta cw = 8.0%) + Gemini (UNCALIBRATED, delta gw = 0.05%)
        mixed_uncal_gem = {
            "ts": base_ts + 120,
            "startTs": base_ts + 60,
            "startIso": datetime.fromtimestamp(base_ts + 60).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 120).astimezone().isoformat(timespec="seconds"),
            "status": "ok",
            "model": "claude-opus-5-5-high",
            "tokens": {"input": 800_000, "cacheRead": 0, "output": 0, "total": 800_000, "billedSteps": 2},
            "tokenSteps": [
                {"step": 1, "at": "", "type": "PLANNER_RESPONSE", "in": 700_000, "cache": 0, "out": 0, "model": "claude-opus-5-5-high"},
                {"step": 2, "at": "", "type": "PLANNER_RESPONSE", "in": 100_000, "cache": 0, "out": 0, "model": "gemini-uncalibrated-preview"},
            ],
            "pools": {
                "gemini_5h": {"start": 10.0, "end": 10.20, "delta": 0.20, "reset": False, "resetsAt": "2026-12-20T00:00:00Z"},
                "gemini_weekly": {"start": 20.0, "end": 20.05, "delta": 0.05, "reset": False, "resetsAt": "2026-12-25T00:00:00Z"},
                "claude_gpt_weekly": {"start": 10.0, "end": 18.0, "delta": 8.0, "reset": False, "resetsAt": "2026-12-25T00:00:00Z"},
            },
        }
        self.agy_usage.annotate_pool_anomalies([mixed_uncal_gem])

        # Active Gemini monitor burst of +1.50% during the turn -> ~1.45% is external concurrent!
        clean_rows = [
            {
                "ts": base_ts + 60,
                "iso": datetime.fromtimestamp(base_ts + 60).astimezone().isoformat(timespec="seconds"),
                "gw": 20.0, "raw_gw": 20.0, "g5": 10.0, "raw_g5": 10.0, "dgw": 0.0, "dg5": 0.0,
                "cw": 10.0, "raw_cw": 10.0, "c5": 0.0, "raw_c5": 0.0, "dcw": 0.0, "dc5": 0.0,
                "idle": False, "pool_gaps": {"gw": 60.0, "cw": 60.0},
                "window_resets": {"g5": False, "gw": False, "c5": False, "cw": False},
                "reset_flags": {"g5": False, "gw": False, "c5": False, "cw": False},
            },
            {
                "ts": base_ts + 120,
                "iso": datetime.fromtimestamp(base_ts + 120).astimezone().isoformat(timespec="seconds"),
                "gw": 21.50, "raw_gw": 21.50, "g5": 16.0, "raw_g5": 16.0, "dgw": 1.50, "dg5": 6.0,
                "cw": 18.0, "raw_cw": 18.0, "c5": 0.0, "raw_c5": 0.0, "dcw": 8.0, "dc5": 0.0,
                "idle": False, "pool_gaps": {"gw": 60.0, "cw": 60.0},
                "window_resets": {"g5": False, "gw": False, "c5": False, "cw": False},
                "reset_flags": {"g5": False, "gw": False, "c5": False, "cw": False},
            },
        ]
        bursts = self.dashboard_data._build_external_bursts(
            clean_rows,
            [mixed_uncal_gem],
            weekly_rates={"claude-opus-5-5-high": 10.0},
            five_h_ratio=4.0,
        )
        self.assertEqual(len(bursts), 1)
        self.assertTrue(bursts[0]["hasConcurrent"])
        # External concurrent Gemini must be ~1.45%, NOT masked to 0 by Claude's 8.0%!
        self.assertAlmostEqual(bursts[0]["concurrentGwDelta"], 1.45, places=2)

    def test_backfill_error_zero_step_lock_safe_merge_malformed_ledger_and_atomic_hook(self):
        # 1. is_missing_tokens_row skips 0-step ERROR rows with bound empty tokens dict
        err_row = {
            "status": "ok",
            "terminationReason": "ERROR",
            "tokens": {"input": 0, "cacheRead": 0, "output": 0, "total": 0, "billedSteps": 0},
        }
        legacy_missing = {"status": "ok", "terminationReason": "END_TURN"}
        ok_row = {"status": "ok", "tokens": {"billedSteps": 1}}
        self.assertFalse(self.agy_usage.is_missing_tokens_row(err_row))
        self.assertTrue(self.agy_usage.is_missing_tokens_row(legacy_missing))
        self.assertFalse(self.agy_usage.is_missing_tokens_row(ok_row))

        # 2. load_entries handles malformed UTF-8 bytes and non-dict JSON lines safely
        mal_path = os.path.join(self.tmp.name, "malformed_ledger.jsonl")
        with open(mal_path, "wb") as bf:
            bf.write(b"\xff\xfe bad utf8\n")
            bf.write(b"[1, 2, 3]\n")
            bf.write(b'"just a string"\n')
            bf.write((json.dumps({"ts": 1.0, "model": "gemini-4-neon-xhigh"}) + "\n").encode("utf-8"))
        loaded = self.agy_usage.load_entries(mal_path)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["model"], "gemini-4-neon-xhigh")

        # 3. run_backfill preserves a concurrent hook append that arrives during transcript scanning
        conv_uuid = "bbbbbbbb-2222-3333-4444-555555555555"
        tdir = os.path.join(self.brain_dir, conv_uuid, ".system_generated", "logs")
        os.makedirs(tdir, exist_ok=True)
        base_ts = 1796400000.0
        t_iso = datetime.fromtimestamp(base_ts + 5).astimezone().isoformat(timespec="seconds")
        with open(os.path.join(tdir, "transcript.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({
                "step_index": 1, "type": "PLANNER_RESPONSE", "created_at": t_iso,
                "model": "gemini-4-neon-xhigh", "input_tokens": 50_000, "cache_read_tokens": 0, "output_tokens": 500,
            }) + "\n")

        old_row = {
            "ts": base_ts + 10,
            "startTs": base_ts,
            "startIso": datetime.fromtimestamp(base_ts).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 10).astimezone().isoformat(timespec="seconds"),
            "conversationId": conv_uuid[:8],
            "model": "gemini-4-neon-xhigh",
            "status": "ok",
        }
        err_ledger_row = dict(err_row)
        err_ledger_row.update({
            "ts": base_ts + 20, "startTs": base_ts + 15,
            "startIso": datetime.fromtimestamp(base_ts + 15).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 20).astimezone().isoformat(timespec="seconds"),
            "conversationId": "cccccccc", "model": "gemini-4-neon-xhigh",
        })
        with open(self.paths.LEDGER_PATH, "w", encoding="utf-8") as f:
            f.write(json.dumps(old_row) + "\n")
            f.write(json.dumps(err_ledger_row) + "\n")

        concurrent_row = {
            "ts": base_ts + 50,
            "startTs": base_ts + 40,
            "startIso": datetime.fromtimestamp(base_ts + 40).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 50).astimezone().isoformat(timespec="seconds"),
            "conversationId": "dddddddd",
            "model": "gemini-4-neon-xhigh",
            "status": "ok",
            "tokens": {"input": 10_000, "cacheRead": 0, "output": 100, "total": 10_100, "billedSteps": 1},
        }
        orig_extract = self.agy_usage.extract_tokens_by_window

        def _extract_with_concurrent_append(*args, **kwargs):
            res = orig_extract(*args, **kwargs)
            with open(self.paths.LEDGER_PATH, "a", encoding="utf-8") as af:
                af.write(json.dumps(concurrent_row) + "\n")
            return res

        import contextlib

        buf = io.StringIO()
        with mock.patch.object(self.agy_usage, "extract_tokens_by_window", side_effect=_extract_with_concurrent_append):
            with contextlib.redirect_stdout(buf):
                self.agy_usage.run_backfill()

        final_rows = self.agy_usage.load_entries(self.paths.LEDGER_PATH)
        self.assertEqual(len(final_rows), 3)
        by_cid = {r["conversationId"]: r for r in final_rows}
        self.assertEqual(by_cid[conv_uuid[:8]]["tokens"]["billedSteps"], 1)
        self.assertIn("dddddddd", by_cid)
        self.assertIn("未匹配 0 条", buf.getvalue())

        # 4. hook.handle_pre_invocation writes active_file atomically on create and increment
        hook_mod = sys.modules["hook"]
        with mock.patch.object(hook_mod, "fetch_antigravity_quota", return_value={"source": "ls", "pools": {}}), \
             mock.patch.object(hook_mod, "atomic_write_text", wraps=hook_mod.atomic_write_text) as spy_aw:
            payload = {"conversationId": "hook-atomic-1", "modelName": "gemini-4-neon-xhigh", "cwd": self.tmp.name}
            hook_mod.handle_pre_invocation(payload)
            hook_mod.handle_pre_invocation(payload)
            self.assertEqual(spy_aw.call_count, 2)
        active_fp = os.path.join(self.paths.ACTIVE_DIR, "hook-atomic-1.json")
        with open(active_fp, "r", encoding="utf-8") as f:
            st_obj = json.load(f)
        self.assertEqual(st_obj["invocations"], 2)

    def test_build_overlap_clusters_sort_sweep_equivalence_and_speed(self):
        import random

        rng = random.Random(42)
        # Edge-case intervals: zero-length, <=2.0s, exact 2.0s boundary, 2.01s overlap, nested, reversed, unsorted
        raw_pairs = [
            (100.0, 100.0),
            (100.0, 102.0),
            (100.0, 102.01),
            (100.0, 102.01),
            (110.0, 115.0),
            (113.0, 120.0),  # overlap exactly 2.0s -> NOT overlapping
            (112.99, 120.0),  # overlap 2.01s -> overlapping with (110, 115) and (113, 120)
            (150.0, 140.0),  # reversed timestamps
            (200.0, 300.0),  # long outer interval
            (210.0, 211.5),  # nested short <=2.0s -> NOT overlapping
            (220.0, 222.5),  # nested >2.0s -> overlapping with (200, 300)
            (221.0, 223.5),  # overlapping with both outer and (220, 222.5)
        ]
        for _ in range(180):
            s = round(rng.uniform(0.0, 500.0), 3)
            dur = round(rng.choice([0.0, 1.0, 2.0, 2.05, 5.0, 25.0, 80.0]), 3)
            raw_pairs.append((s, s + dur))
        rng.shuffle(raw_pairs)

        rows = [{"startTs": s, "ts": e} for s, e in raw_pairs]
        ov, clusters = self.agy_usage.build_overlap_clusters(rows)

        # Reference O(N^2) brute force
        ref_ov = set()
        for i in range(len(raw_pairs)):
            s1, e1 = raw_pairs[i]
            for j in range(i + 1, len(raw_pairs)):
                s2, e2 = raw_pairs[j]
                if min(e1, e2) - max(s1, s2) > 2.0:
                    ref_ov.add(i)
                    ref_ov.add(j)
        self.assertEqual(ov, ref_ov)
        self.assertEqual(sum(len(c[2]) for c in clusters), len(rows))

        # Performance regression guard on 2,500 intervals (must stay well under 0.5s)
        big_rows = [{"startTs": float(i * 3), "ts": float(i * 3 + 4 + (i % 6))} for i in range(2500)]
        t0 = time.perf_counter()
        big_ov, big_cl = self.agy_usage.build_overlap_clusters(big_rows)
        elapsed = time.perf_counter() - t0
        self.assertGreater(len(big_ov), 0)
        self.assertGreater(len(big_cl), 0)
        self.assertLess(elapsed, 0.5)

    def test_auto_checkpoint_never_calibrates_or_breaks_display_and_cluster_5h_clamp_dropped(self):
        base_ts = 1796500000.0
        r1 = "2026-12-25T12:00:00Z"

        # 1. Pure Claude turn with unlabeled CHECKPOINT + concurrent Gemini movement:
        #    - MUST NOT calibrate rates_weekly["auto"] in Pass 1 / clusters / Pass 2
        #    - MUST still render Claude est_str, single Claude m_disp, and cw-only obs_str
        cg_with_cp = {
            "ts": base_ts + 30,
            "startTs": base_ts,
            "startIso": datetime.fromtimestamp(base_ts).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 30).astimezone().isoformat(timespec="seconds"),
            "status": "ok",
            "workspace": "alpha-proj",
            "model": "claude-opus-5-5-high",
            "invocations": 2,
            "tokens": {
                "input": 600_000,
                "cacheRead": 0,
                "output": 0,
                "total": 600_000,
                "billedSteps": 2,
                "compactions": 1,
            },
            "tokenSteps": [
                {"step": 1, "at": "", "type": "PLANNER_RESPONSE", "in": 100_000, "cache": 0, "out": 0, "model": "claude-opus-5-5-high"},
                {"step": 2, "at": "", "type": "CHECKPOINT", "in": 500_000, "cache": 0, "out": 0},
            ],
            "pools": {
                "gemini_5h": {"start": 10.0, "end": 10.40, "delta": 0.40, "reset": False, "resetsAt": r1},
                "gemini_weekly": {"start": 20.0, "end": 20.10, "delta": 0.10, "reset": False, "resetsAt": r1},
                "claude_gpt_weekly": {"start": 10.0, "end": 11.00, "delta": 1.00, "reset": False, "resetsAt": r1},
            },
        }
        # Pure "auto" turn in Pass 1 must also never enter rates_weekly
        auto_only = {
            "ts": base_ts + 130,
            "startTs": base_ts + 100,
            "startIso": datetime.fromtimestamp(base_ts + 100).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 130).astimezone().isoformat(timespec="seconds"),
            "status": "ok",
            "model": "auto",
            "tokens": {"input": 200_000, "cacheRead": 0, "output": 0, "total": 200_000, "billedSteps": 1},
            "pools": {
                "gemini_5h": {"start": 10.40, "end": 10.80, "delta": 0.40, "reset": False, "resetsAt": r1},
                "gemini_weekly": {"start": 20.10, "end": 20.20, "delta": 0.10, "reset": False, "resetsAt": r1},
            },
        }

        # 2. Overlapping Gemini dual-pool cluster where gemini_5h hits 100% ceiling (99 -> 100):
        #    MUST be dropped instead of falling back to weekly_only!
        cl_a = {
            "ts": base_ts + 330,
            "startTs": base_ts + 300,
            "startIso": datetime.fromtimestamp(base_ts + 300).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 330).astimezone().isoformat(timespec="seconds"),
            "status": "ok",
            "model": "gemini-4-carbon-high",
            "tokens": {"input": 500_000, "cacheRead": 0, "output": 0, "total": 500_000, "billedSteps": 1},
            "pools": {
                "gemini_5h": {"start": 99.0, "end": 100.0, "delta": 1.0, "reset": False, "resetsAt": r1},
                "gemini_weekly": {"start": 20.0, "end": 22.5, "delta": 2.5, "reset": False, "resetsAt": r1},
            },
        }
        cl_b = {
            "ts": base_ts + 340,
            "startTs": base_ts + 310,
            "startIso": datetime.fromtimestamp(base_ts + 310).astimezone().isoformat(timespec="seconds"),
            "endIso": datetime.fromtimestamp(base_ts + 340).astimezone().isoformat(timespec="seconds"),
            "status": "ok",
            "model": "gemini-4-carbon-high",
            "tokens": {"input": 500_000, "cacheRead": 0, "output": 0, "total": 500_000, "billedSteps": 1},
            "pools": {
                "gemini_5h": {"start": 99.5, "end": 100.0, "delta": 0.5, "reset": False, "resetsAt": r1},
                "gemini_weekly": {"start": 22.5, "end": 25.0, "delta": 2.5, "reset": False, "resetsAt": r1},
            },
        }

        rows = [cg_with_cp, auto_only, cl_a, cl_b]
        self.agy_usage.annotate_pool_anomalies(rows)
        ov, cl = self.agy_usage.build_overlap_clusters(rows)
        rates, _ = self.agy_usage.calibrate_weekly_model_rates(rows, ov, cl, gem_ratio=4.0)

        self.assertNotIn("auto", rates)
        self.assertNotIn("gemini-4-carbon-high", rates)
        # Pure Claude + unlabeled CHECKPOINT solves Claude cleanly from non-checkpoint tokens (1.0 / 0.1M = 10.0)
        self.assertAlmostEqual(rates["claude-opus-5-5-high"], 10.0, places=4)

        # Row touches only claude_gpt (not gemini), displays single Claude model & valid est_str & cw-only obs_str
        self.assertTrue(self.agy_usage.row_touches_pool(cg_with_cp, "claude_gpt"))
        self.assertFalse(self.agy_usage.row_touches_pool(cg_with_cp, "gemini"))
        est_v, _, _ = self.agy_usage.row_theoretical_weekly_info(cg_with_cp, rates)
        self.assertAlmostEqual(est_v, 1.0, places=4)
        obs_v, obs_kind = self.agy_usage.turn_measured_weekly_delta(cg_with_cp)
        self.assertEqual(obs_kind, "ok")
        self.assertAlmostEqual(obs_v, 1.0, places=4)

        items = self.agy_usage.build_recent_display_items([cg_with_cp], expand_subagents=False)
        met = self.agy_usage.compute_display_item_metrics(items[0], set(), rates)
        self.assertNotIn("auto", met["m_disp"])
        self.assertNotIn("混合", met["st_label"])
        self.assertIn("含压缩", met["st_label"])
        self.assertIn("1.0000%", met["est_str"])
        self.assertIn("1.0000%", met["obs_str"])


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression & contract tests for Dashboard accuracy, performance, and UI polish (PR #6)."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

SRC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import agy_monitor
import agy_usage
import dashboard_data
import dashboard_ui
import paths as agy_paths
import session_telemetry


def _mk_clean_row(
    ts,
    gw=10.0,
    g5=5.0,
    cw=10.0,
    c5=0.0,
    dgw=0.0,
    dg5=0.0,
    dcw=0.0,
    dc5=0.0,
    idle=False,
    offline_gap=False,
    gap_sec=60.0,
    local_active=0,
    reset_gw=False,
    reset_g5=False,
    reset_cw=False,
    reset_c5=False,
    excursion=False,
    excursion_recovery=False,
    rpc_gap=False,
    idle_sec=0.0,
):
    iso = datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")
    gap_val = gap_sec if offline_gap else 60.0
    return {
        "ts": ts,
        "iso": iso,
        "gw": gw,
        "g5": g5,
        "cw": cw,
        "c5": c5,
        "raw_gw": gw,
        "raw_g5": g5,
        "raw_cw": cw,
        "raw_c5": c5,
        "dgw": dgw,
        "dg5": dg5,
        "dcw": dcw,
        "dc5": dc5,
        "idle": idle,
        "offline_gap": offline_gap,
        "gap_sec": gap_sec,
        "pool_gaps": {"g5": gap_val, "gw": gap_val, "c5": gap_val, "cw": gap_val},
        "window_resets": {"g5": reset_g5, "gw": reset_gw, "c5": reset_c5, "cw": reset_cw},
        "reset_flags": {"g5": reset_g5, "gw": reset_gw, "c5": reset_c5, "cw": reset_cw},
        "rollback_flags": {"g5": False, "gw": False, "c5": False, "cw": False},
        "localActive": local_active,
        "idleSec": idle_sec,
        "reset_gw": reset_gw,
        "reset_g5": reset_g5,
        "reset_cw": reset_cw,
        "reset_c5": reset_c5,
        "excursion": excursion,
        "excursionRecovery": excursion_recovery,
        "rpcGap": rpc_gap,
        "events": [],
        "orig_row": {"localActive": local_active, "idleSec": idle_sec},
    }


def _find_node_exe():
    exe = shutil.which("node")
    if exe:
        return exe
    for cand in (
        r"C:\Program Files\nodejs\node.exe",
        r"C:\Program Files (x86)\nodejs\node.exe",
    ):
        if os.path.isfile(cand):
            return cand
    return None


class DashboardPolishTests(unittest.TestCase):
    def test_excursion_and_rpc_gap_isolated_across_series_bursts_and_buckets(self):
        base = datetime(2026, 6, 10, 10, 0, 0).timestamp()
        rows = [
            _mk_clean_row(base, gw=20.0, cw=30.0, idle=False, local_active=1),
            _mk_clean_row(base + 60, gw=20.5, cw=30.0, dgw=0.5, idle=False, local_active=1),
            # Account-switch / outage excursion span (should be isolated, not sleep/external burst)
            _mk_clean_row(base + 120, gw=0.0, cw=0.0, idle=True, excursion=True),
            _mk_clean_row(base + 36000, gw=0.0, cw=0.0, idle=True, excursion=True),
            # Excursion recovery tick (explicit or inferred from prev_c excursion)
            _mk_clean_row(
                base + 36060,
                gw=25.0,
                cw=35.0,
                dgw=4.5,
                dcw=5.0,
                idle=True,
                offline_gap=True,
                gap_sec=36000.0,
                excursion_recovery=True,
            ),
            # Active-period API stall (rpcGap=True) — must NOT become sleep/offline
            _mk_clean_row(
                base + 36660,
                gw=26.0,
                cw=35.0,
                dgw=1.0,
                idle=False,
                offline_gap=True,
                gap_sec=600.0,
                local_active=3,
                rpc_gap=True,
            ),
            # Genuine sleep gap (idle=True, localActive=0) — MUST remain offlineGap=True & burst
            _mk_clean_row(
                base + 40260,
                gw=28.0,
                cw=35.0,
                dgw=2.0,
                idle=True,
                offline_gap=True,
                gap_sec=3600.0,
                local_active=0,
            ),
        ]

        series = dashboard_data._downsample_clean_series(rows, max_points=640)
        exc_pts = [p for p in series if p["excursion"]]
        rec_pts = [p for p in series if p["excursionRecovery"]]
        rpc_pts = [p for p in series if p["rpcGap"]]
        off_pts = [p for p in series if p["offlineGap"]]
        self.assertEqual(len(exc_pts), 2)
        self.assertEqual(len(rec_pts), 1)
        self.assertFalse(rec_pts[0]["offlineGap"])
        self.assertEqual(len(rpc_pts), 1)
        self.assertFalse(rpc_pts[0]["offlineGap"])
        self.assertEqual(len(off_pts), 1)
        self.assertEqual(off_pts[0]["ts"], round(base + 40260, 1))

        segs, ticks = dashboard_data._count_excursion_segments(rows)
        self.assertEqual(segs, 1)
        self.assertEqual(ticks, 2)

        local_turns = [
            {
                "startIso": datetime.fromtimestamp(base + 30).astimezone().isoformat(timespec="seconds"),
                "endIso": datetime.fromtimestamp(base + 55).astimezone().isoformat(timespec="seconds"),
                "model": "gemini-3-pro",
                "invocations": 1,
                "tokens": {"input": 500_000, "cacheRead": 0, "output": 0},
            },
            {
                "startIso": datetime.fromtimestamp(base + 36600).astimezone().isoformat(timespec="seconds"),
                "endIso": datetime.fromtimestamp(base + 36655).astimezone().isoformat(timespec="seconds"),
                "model": "gemini-3-pro",
                "invocations": 1,
                "tokens": {"input": 1_000_000, "cacheRead": 0, "output": 0},
            },
        ]
        rates = {"gemini-3-pro": 1.0}
        bursts = dashboard_data._build_external_bursts(rows, local_turns, rates)
        # Only the genuine sleep gap (+2.0% gw) should appear as an external burst
        self.assertEqual(len(bursts), 1)
        self.assertEqual(bursts[0]["kind"], "offline")
        self.assertAlmostEqual(bursts[0]["gwDelta"], 2.0, places=3)
        self.assertAlmostEqual(bursts[0]["cwDelta"], 0.0, places=3)

        win_start_dt = datetime.fromtimestamp(base)
        now_dt = datetime.fromtimestamp(base + 40260 + 60)
        buckets = dashboard_data._build_attribution_buckets(
            "24h", now_dt, win_start_dt, local_turns, rows, rates, rate_preset="none"
        )
        tot_gw_off = sum(b["gwExtOffline"] for b in buckets)
        tot_cw_off = sum(b["cwExtOffline"] for b in buckets)
        self.assertAlmostEqual(tot_gw_off, 2.0, places=3)
        self.assertAlmostEqual(tot_cw_off, 0.0, places=3)

    def test_inferred_excursion_recovery_and_fallback_rpc_gap_detection(self):
        base = datetime(2026, 6, 10, 12, 0, 0).timestamp()
        prev_exc = _mk_clean_row(base, gw=0.0, excursion=True)
        # No explicit excursionRecovery flag: inferred from prev_c["excursion"]
        rec_inferred = _mk_clean_row(base + 600, gw=15.0, dgw=3.0, offline_gap=True, gap_sec=600.0)
        rec_inferred.pop("excursionRecovery", None)
        # No explicit rpcGap flag (standalone baseline): inferred from offline_gap + not idle + localActive > 0
        rpc_inferred = _mk_clean_row(
            base + 1200, gw=16.0, dgw=1.0, idle=False, offline_gap=True, gap_sec=600.0, local_active=2
        )
        rpc_inferred.pop("rpcGap", None)
        # Explicit rpcGap=False (from PR #5: sleep wake with immediate prompt) must NOT be overridden
        explicit_sleep_wake = _mk_clean_row(
            base + 1500,
            gw=16.5,
            dgw=0.5,
            idle=False,
            offline_gap=True,
            gap_sec=1800.0,
            local_active=2,
            rpc_gap=False,
        )
        # Genuine sleep (idle=False, localActive=0, no rpcGap key) must NOT be misclassified as rpcGap
        sleep_row = _mk_clean_row(
            base + 1800, gw=17.0, dgw=1.0, idle=False, offline_gap=True, gap_sec=600.0, local_active=0
        )
        sleep_row.pop("rpcGap", None)
        self.assertTrue(dashboard_data._is_excursion_recovery_row(rec_inferred, prev_exc))
        self.assertTrue(dashboard_data._is_rpc_gap_row(rpc_inferred))
        self.assertFalse(dashboard_data._is_rpc_gap_row(explicit_sleep_wake))
        self.assertFalse(dashboard_data._is_rpc_gap_row(sleep_row))

        series = dashboard_data._downsample_clean_series(
            [_mk_clean_row(base + 1440, gw=16.0), explicit_sleep_wake], max_points=320
        )
        self.assertTrue(series[-1]["offlineGap"])
        self.assertFalse(series[-1]["rpcGap"])

    def test_ledger_excursion_rows_excluded_from_models_buckets_and_bursts(self):
        base = datetime(2026, 6, 10, 14, 0, 0).timestamp()
        t_ok = base + 60
        t_exc = base + 120
        ledger = [
            {
                "startIso": datetime.fromtimestamp(t_ok - 10).astimezone().isoformat(timespec="seconds"),
                "endIso": datetime.fromtimestamp(t_ok).astimezone().isoformat(timespec="seconds"),
                "model": "gemini-3-pro",
                "invocations": 1,
                "tokens": {"input": 1_000_000, "cacheRead": 0, "output": 0},
            },
            {
                "startIso": datetime.fromtimestamp(t_exc - 10).astimezone().isoformat(timespec="seconds"),
                "endIso": datetime.fromtimestamp(t_exc).astimezone().isoformat(timespec="seconds"),
                "model": "gemini-3-pro",
                "invocations": 1,
                "tokens": {"input": 5_000_000, "cacheRead": 0, "output": 0},
                "_is_excursion": True,
            },
        ]
        rates = {"gemini-3-pro": 1.0}
        mrows = dashboard_data._build_model_rows(ledger, rates, {})
        self.assertEqual(len(mrows), 1)
        self.assertEqual(mrows[0]["turns"], 1)
        self.assertAlmostEqual(mrows[0]["estGw"], 1.0, places=3)

        mon_rows = [
            _mk_clean_row(t_ok - 30, gw=10.0, idle=False, local_active=1),
            _mk_clean_row(t_ok + 10, gw=13.0, dgw=3.0, idle=False, local_active=1),
        ]
        buckets = dashboard_data._build_attribution_buckets(
            "24h",
            datetime.fromtimestamp(base + 600),
            datetime.fromtimestamp(base),
            ledger,
            mon_rows,
            rates,
            rate_preset="none",
        )
        self.assertAlmostEqual(sum(b["gwLocal"] for b in buckets), 1.0, places=3)
        # External burst excess must be 3.0 - 1.0 = 2.0 (not absorbed by the 5.0% _is_excursion row)
        bursts = dashboard_data._build_external_bursts(mon_rows, ledger, rates)
        self.assertEqual(len(bursts), 1)
        self.assertAlmostEqual(bursts[0]["gwDelta"], 2.0, places=3)

    def test_model_rows_share_pct_normalized_per_pool(self):
        rows = [
            {
                "end": "2026-06-10T10:00:00+08:00",
                "model": "gemini-3-pro",
                "invocations": 2,
                "tokens": {"input": 1_000_000, "cacheRead": 0, "output": 0},
            },
            {
                "end": "2026-06-10T10:05:00+08:00",
                "model": "gemini-3-flash",
                "invocations": 2,
                "tokens": {"input": 1_000_000, "cacheRead": 0, "output": 0},
            },
            {
                "end": "2026-06-10T10:10:00+08:00",
                "model": "claude-opus-4-6-thinking",
                "invocations": 1,
                "tokens": {"input": 1_000_000, "cacheRead": 0, "output": 0},
            },
        ]
        weekly_rates = {
            "gemini-3-pro": 3.0,
            "gemini-3-flash": 1.0,
            "claude-opus-4-6-thinking": 2.0,
        }
        model_rows = dashboard_data._build_model_rows(rows, weekly_rates, {})
        by_name = {m["model"]: m for m in model_rows}
        self.assertEqual(by_name["gemini-3-pro"]["pool"], "gemini")
        self.assertEqual(by_name["gemini-3-flash"]["pool"], "gemini")
        self.assertEqual(by_name["claude-opus-4-6-thinking"]["pool"], "claude_gpt")
        self.assertAlmostEqual(
            by_name["gemini-3-pro"]["sharePct"] + by_name["gemini-3-flash"]["sharePct"],
            100.0,
            places=1,
        )
        self.assertAlmostEqual(by_name["gemini-3-pro"]["sharePct"], 75.0, places=1)
        self.assertAlmostEqual(by_name["gemini-3-flash"]["sharePct"], 25.0, places=1)
        # Claude/GPT pool normalized independently to 100%, not 2 / (3+1+2) = 33.3%
        self.assertAlmostEqual(by_name["claude-opus-4-6-thinking"]["sharePct"], 100.0, places=1)

    def test_hour_boundary_attribution_carryover_for_active_turn_only(self):
        t_22_59_42 = datetime(2026, 6, 10, 22, 59, 42).timestamp()
        t_23_00_04 = datetime(2026, 6, 10, 23, 0, 4).timestamp()
        t_23_59_40 = datetime(2026, 6, 10, 23, 59, 40).timestamp()
        t_00_00_04 = datetime(2026, 6, 11, 0, 0, 4).timestamp()

        ledger = [
            {
                "startIso": datetime.fromtimestamp(t_22_59_42 - 20).astimezone().isoformat(timespec="seconds"),
                "endIso": datetime.fromtimestamp(t_22_59_42).astimezone().isoformat(timespec="seconds"),
                "model": "claude-opus-4-6-thinking",
                "invocations": 1,
                "tokens": {"input": 1_000_000, "cacheRead": 0, "output": 0},
            }
        ]
        weekly_rates = {"claude-opus-4-6-thinking": 1.0}
        mon_rows = [
            _mk_clean_row(t_22_59_42 - 30, cw=10.0, idle=False, local_active=1),
            # Poll arrives 4s into hour 23 while active -> belongs to hour 22 local turn
            _mk_clean_row(t_23_00_04, cw=11.0, dcw=1.0, idle=False, local_active=1),
            # Quiet baseline before midnight
            _mk_clean_row(t_23_59_40, cw=11.0, dcw=0.0, idle=True, local_active=0),
            # Genuine IDLE external spike at 00:00:04 -> must NOT be carried back
            _mk_clean_row(t_00_00_04, cw=12.5, dcw=1.5, idle=True, local_active=0),
        ]

        win_start_dt = datetime(2026, 6, 10, 22, 0, 0)
        now_dt = datetime(2026, 6, 11, 0, 15, 0)
        buckets = dashboard_data._build_attribution_buckets(
            "24h", now_dt, win_start_dt, ledger, mon_rows, weekly_rates, rate_preset="none"
        )
        by_key = {b["key"]: b for b in buckets}
        self.assertAlmostEqual(by_key["2026-06-10 22"]["cwLocal"], 1.0, places=3)
        self.assertAlmostEqual(by_key["2026-06-10 22"]["cwExtOnline"], 0.0, places=3)
        self.assertAlmostEqual(by_key["2026-06-10 23"]["cwExtOnline"], 0.0, places=3)
        self.assertAlmostEqual(by_key["2026-06-11 00"]["cwExtOnline"], 1.5, places=3)

    def test_downsample_caps_large_active_series_without_stride_floor_bug(self):
        base = datetime(2026, 6, 10, 0, 0, 0).timestamp()
        # 1,270 active change ticks + 31 mandatory offline_gap ticks must stay strictly <= 640
        rows = []
        for i in range(1270):
            is_gap = (i > 0) and (i % 40 == 0)
            rows.append(
                _mk_clean_row(
                    base + i * 60,
                    gw=10.0 + i * 0.01,
                    dgw=0.01,
                    idle=is_gap,
                    offline_gap=is_gap,
                    gap_sec=600.0 if is_gap else 60.0,
                    local_active=0 if is_gap else 1,
                )
            )
        series = dashboard_data._downsample_clean_series(rows, max_points=320)
        self.assertLessEqual(len(series), 640)
        self.assertGreater(len(series), 100)
        self.assertEqual(sum(1 for p in series if p["offlineGap"]), 31)
        self.assertEqual(series[0]["ts"], round(base, 1))
        self.assertEqual(series[-1]["ts"], round(base + 1269 * 60, 1))

    def test_recent_changes_preserves_older_external_and_reset_events(self):
        base = datetime(2026, 6, 10, 0, 0, 0).timestamp()
        mon_rows = []
        # 2 early resets + 3 early idle external deductions
        for i in range(2):
            mon_rows.append(
                _mk_clean_row(base + i * 120, gw=0.0, reset_gw=True, idle=True, local_active=0)
            )
        for i in range(3):
            mon_rows.append(
                _mk_clean_row(base + 1000 + i * 120, gw=2.0 + i, dgw=1.0, idle=True, local_active=0)
            )
        # Followed by 75 newer active ticks (exceeding the last-50 cap)
        for i in range(75):
            mon_rows.append(
                _mk_clean_row(base + 5000 + i * 60, gw=10.0 + i * 0.1, dgw=0.1, idle=False, local_active=1)
            )

        with tempfile.TemporaryDirectory() as td:
            mon_path = os.path.join(td, "monitor.jsonl")
            led_path = os.path.join(td, "ledger.jsonl")
            with open(mon_path, "w", encoding="utf-8") as f:
                f.write("")
            with open(led_path, "w", encoding="utf-8") as f:
                f.write("")

            now_ts = base + 5000 + 75 * 60 + 60
            with mock.patch.object(dashboard_data, "MONITOR_LOG", mon_path), \
                 mock.patch.object(dashboard_data, "LEDGER_PATH", led_path), \
                 mock.patch.object(dashboard_data, "_load_monitor_rows_cached", return_value=[]), \
                 mock.patch.object(dashboard_data, "_clean_monitor_timeline_cached", return_value=mon_rows), \
                 mock.patch.object(dashboard_data, "_apply_token_corr_cached", return_value=(mon_rows, {})), \
                 mock.patch.object(dashboard_data, "fetch_quota_best", return_value=(None, 0)), \
                 mock.patch.object(agy_usage, "load_annotated_ledger_cached", return_value=[]), \
                 mock.patch.object(dashboard_data, "datetime") as mock_dt:
                mock_dt.now.return_value = datetime.fromtimestamp(now_ts)
                mock_dt.fromtimestamp.side_effect = datetime.fromtimestamp
                with mock.patch.object(
                    dashboard_data, "_build_external_bursts", wraps=dashboard_data._build_external_bursts
                ) as burst_spy:
                    payload = dashboard_data.build_dashboard_payload(window="24h", recent_n=10)
                    # P1 #7: 24h window reuses bursts_24h instead of calling _build_external_bursts 3 times
                    self.assertEqual(burst_spy.call_count, 2)

            chgs = payload["monitor"]["recentChanges"]
            kinds = {c["kind"] for c in chgs}
            self.assertIn("active", kinds)
            self.assertIn("idle", kinds)
            self.assertIn("reset", kinds)
            self.assertGreaterEqual(sum(1 for c in chgs if c["kind"] == "idle"), 3)
            self.assertGreaterEqual(sum(1 for c in chgs if c["kind"] == "reset"), 2)

    def test_recent_rows_mixed_pool_and_summary_includes_cg_today(self):
        mixed_row = {
            "endIso": "2026-06-10T11:00:00+08:00",
            "workspace": "demo-app",
            "model": "claude-opus-4-6-thinking",
            "invocations": 2,
            "tokens": {"input": 2_000_000, "cacheRead": 0, "output": 0},
            "tokenSteps": [
                {"model": "claude-opus-4-6-thinking", "in": 1_000_000, "cache": 0, "out": 0},
                {"model": "gemini-3-pro", "in": 1_000_000, "cache": 0, "out": 0},
            ],
            "delta": {"gemini_weekly": 0.5, "claude_gpt_weekly": 1.2},
            "status": "ok",
        }
        rates = {"claude-opus-4-6-thinking": 1.2, "gemini-3-pro": 0.5}
        recent = dashboard_data._build_recent_rows([mixed_row], set(), rates, recent_n=5)
        self.assertEqual(len(recent), 1)
        r0 = recent[0]
        self.assertTrue(r0["isMixedPool"])
        self.assertEqual(
            set(r0["modelsFull"]),
            {"claude-opus-4-6-thinking (1)", "gemini-3-pro (1)"},
        )
        self.assertIsNotNone(r0["poolSplit"])
        self.assertAlmostEqual(r0["poolSplit"]["gemini"], 0.5, places=3)
        self.assertAlmostEqual(r0["poolSplit"]["claude_gpt"], 1.2, places=3)

        fake_payload = {
            "generatedAt": "2026-06-10T12:00:00+08:00",
            "hookEnabled": True,
            "live": {"source": "ls", "pools": {}, "poolOrder": []},
            "periods": {
                "today": {"turns": 1, "steps": 3, "inTok": 2_000_000, "crTok": 0, "outTok": 0, "localEst": 0.5, "localEstCg": 1.2, "span": 0.5},
                "week": {"turns": 1, "steps": 3, "inTok": 2_000_000, "crTok": 0, "outTok": 0, "localEst": 0.5, "localEstCg": 1.2, "span": 0.5},
            },
            "reconciliation": {
                "today": {
                    "gemini": {"localEst": 0.5, "externalTotal": 0.0, "poolTotal": 0.5},
                    "claude_gpt": {"localEst": 1.2, "externalTotal": 0.0, "poolTotal": 1.2},
                },
                "week": {
                    "gemini": {"localEst": 0.5, "externalTotal": 0.0, "poolTotal": 0.5, "monOffline": 0.0},
                    "claude_gpt": {"localEst": 1.2, "externalTotal": 0.0, "poolTotal": 1.2, "monOffline": 0.0},
                },
            },
            "monitor": {"externalBursts": []},
            "models": [],
            "diagnostics": {
                "version": "0.3.1",
                "billingMode": "subscription",
                "plan": "Ultra",
                "geminiRatio": {"ratio": 4.0},
            },
        }
        with mock.patch.object(dashboard_data, "build_dashboard_payload", return_value=fake_payload):
            en_txt = dashboard_data._render_in_memory_summary(lang="en")
            zh_txt = dashboard_data._render_in_memory_summary(lang="zh-CN")
        self.assertIn("C/G Est: -1.2000%", en_txt)
        self.assertIn("C/G理论: -1.2000%", zh_txt)

    def test_perform_action_bilingual_messages(self):
        with mock.patch.object(agy_usage, "set_rate_preset", side_effect=lambda p: p) as mock_set:
            res_en = dashboard_data.perform_action("set_preset", {"preset": "ultra_5x", "lang": "en"})
            res_zh = dashboard_data.perform_action("set_preset", {"preset": "none", "lang": "zh-CN"})
            self.assertTrue(res_en["ok"])
            self.assertIn("Rate preset updated", res_en["message"])
            self.assertTrue(res_zh["ok"])
            self.assertIn("已切换单价预设", res_zh["message"])
            self.assertEqual(mock_set.call_count, 2)

    def test_session_telemetry_forest_cache_hit_invalidation_and_diff_cw(self):
        with tempfile.TemporaryDirectory() as td:
            brain_dir = os.path.join(td, "brain")
            cid = "11111111-2222-3333-4444-555555555555"
            log_dir = os.path.join(brain_dir, cid, ".system_generated", "logs")
            os.makedirs(log_dir, exist_ok=True)
            tp = os.path.join(log_dir, "transcript.jsonl")
            now_dt = datetime.now()
            now_iso = now_dt.astimezone().isoformat(timespec="seconds")
            step1 = {
                "type": "PLANNER_RESPONSE",
                "created_at": now_iso,
                "step_index": 1,
                "model": "claude-opus-4-6-thinking",
                "input_tokens": 500_000,
                "cache_read_tokens": 0,
                "output_tokens": 0,
            }
            step2 = {
                "type": "PLANNER_RESPONSE",
                "created_at": (now_dt + timedelta(seconds=1)).astimezone().isoformat(timespec="seconds"),
                "step_index": 2,
                "model": "claude-opus-4-6-thinking",
                "input_tokens": 500_000,
                "cache_read_tokens": 0,
                "output_tokens": 0,
            }
            with open(tp, "w", encoding="utf-8") as f:
                f.write(json.dumps(step1) + "\n")

            cache_path = os.path.join(td, "sess_cache.json")
            ledger_path = os.path.join(td, "ledger.jsonl")
            mon_path = os.path.join(td, "monitor.jsonl")
            ledger_row = {
                "startIso": now_iso,
                "endIso": now_iso,
                "conversationUuid": cid,
                "model": "claude-opus-4-6-thinking",
                "invocations": 1,
                "tokens": {"input": 500_000, "cacheRead": 0, "output": 0},
            }
            with open(ledger_path, "w", encoding="utf-8") as f:
                f.write(json.dumps(ledger_row) + "\n")
            with open(mon_path, "w", encoding="utf-8") as f:
                f.write("")

            fake_cal = {
                "now": now_dt,
                "todayStart": now_dt.replace(hour=0, minute=0, second=0, microsecond=0),
                "rows": [ledger_row],
                "weeklyRates": {"claude-opus-4-6-thinking": 2.0},
                "rateSchedules": {},
                "modelSamples": {"claude-opus-4-6-thinking": 5},
                "ratePreset": "none",
                "gemRatio": 4.0,
                "gemCalibrated": True,
                "gemSamples": 5,
                "cgRatio": 4.0,
                "cgCalibrated": True,
                "cgSamples": 5,
                "quotaWkStart": now_dt - timedelta(days=1),
            }

            with mock.patch.object(agy_paths, "BRAIN_DIR", brain_dir), \
                 mock.patch.object(agy_paths, "SESSION_CACHE_PATH", cache_path), \
                 mock.patch.object(agy_paths, "CONV_DB_PATH", os.path.join(td, "none.db")), \
                 mock.patch.object(agy_paths, "ANNOTATIONS_DIR", os.path.join(td, "ann")), \
                 mock.patch.object(agy_paths, "PROJECTS_DIR", os.path.join(td, "proj")), \
                 mock.patch.object(agy_paths, "LEDGER_PATH", ledger_path), \
                 mock.patch.object(agy_paths, "MONITOR_LOG", mon_path), \
                 mock.patch.object(session_telemetry, "_get_calibration_context", return_value=fake_cal):
                session_telemetry.clear_caches()
                with mock.patch.object(
                    session_telemetry,
                    "_evaluate_node_steps",
                    wraps=session_telemetry._evaluate_node_steps,
                ) as eval_spy:
                    ov1 = session_telemetry.build_sessions_overview(window="week", limit=20)
                    self.assertTrue(ov1["ok"])
                    self.assertIn("diffCw", ov1["reconciliation"])
                    self.assertAlmostEqual(ov1["reconciliation"]["diffCw"], 0.0, places=3)
                    c1 = eval_spy.call_count
                    self.assertGreater(c1, 0)

                    # Warm overview & warm detail must hit _FOREST_CACHE and NOT re-run _evaluate_node_steps
                    ov2 = session_telemetry.build_sessions_overview(window="week", limit=20)
                    det = session_telemetry.build_session_detail(conv_id=cid, window="week")
                    self.assertTrue(ov2["ok"])
                    self.assertTrue(det["ok"])
                    self.assertEqual(eval_spy.call_count, c1)

                    # Appending a step to transcript invalidates via reparsed == 1
                    time.sleep(0.02)
                    with open(tp, "a", encoding="utf-8") as f:
                        f.write(json.dumps(step2) + "\n")
                    ov3 = session_telemetry.build_sessions_overview(window="week", limit=20)
                    self.assertEqual(ov3["cacheStats"]["reparsed"], 1)
                    self.assertGreater(eval_spy.call_count, c1)
                    self.assertAlmostEqual(ov3["reconciliation"]["sessionsCgWeeklyPct"], 2.0, places=3)
                    self.assertAlmostEqual(ov3["reconciliation"]["diffCw"], 1.0, places=3)

                    # Changing rateSchedules invalidates forest cache
                    c2 = eval_spy.call_count
                    fake_cal["rateSchedules"] = {
                        "claude-opus-4-6-thinking": {
                            "shiftTs": now_dt.timestamp() - 60.0,
                            "prevRate": 1.0,
                            "newRate": 2.0,
                        }
                    }
                    ov4 = session_telemetry.build_sessions_overview(window="week", limit=20)
                    self.assertTrue(ov4["ok"])
                    self.assertGreater(eval_spy.call_count, c2)

                    # Midnight rollover on window="today" invalidates forest cache via win_start_sig
                    ov_td1 = session_telemetry.build_sessions_overview(window="today", limit=20)
                    self.assertTrue(ov_td1["ok"])
                    c3 = eval_spy.call_count
                    fake_cal["todayStart"] = fake_cal["todayStart"] + timedelta(days=1)
                    ov_td2 = session_telemetry.build_sessions_overview(window="today", limit=20)
                    self.assertTrue(ov_td2["ok"])
                    self.assertGreater(eval_spy.call_count, c3)

                    # Deleting projects/annotations dirs clears cached keys and invalidates forest cache
                    session_telemetry._FOREST_CACHE.clear()
                    proj_dir = os.path.join(td, "proj")
                    ann_dir = os.path.join(td, "ann")
                    os.makedirs(proj_dir, exist_ok=True)
                    os.makedirs(ann_dir, exist_ok=True)
                    with open(os.path.join(proj_dir, "p1.json"), "w", encoding="utf-8") as f:
                        json.dump({"id": "p1", "name": "DemoProj"}, f)
                    with open(os.path.join(ann_dir, f"{cid}.pbtxt"), "w", encoding="utf-8") as f:
                        f.write('title: "Renamed Title"\n')
                    ov_dir1 = session_telemetry.build_sessions_overview(window="week", limit=20)
                    self.assertTrue(ov_dir1["ok"])
                    self.assertEqual(ov_dir1["sessions"][0]["title"], "Renamed Title")
                    c4 = eval_spy.call_count
                    shutil.rmtree(proj_dir)
                    shutil.rmtree(ann_dir)
                    ov_dir2 = session_telemetry.build_sessions_overview(window="week", limit=20)
                    self.assertTrue(ov_dir2["ok"])
                    self.assertGreater(eval_spy.call_count, c4)
                    self.assertNotEqual(ov_dir2["sessions"][0]["title"], "Renamed Title")
                    self.assertIsNone(session_telemetry._PROJ_CACHE["key"])
                    self.assertIsNone(session_telemetry._ANN_CACHE["key"])

                session_telemetry.clear_caches()
                self.assertEqual(len(session_telemetry._FOREST_CACHE), 0)

    def test_dashboard_ui_polish_markers_i18n_and_js_syntax(self):
        html = dashboard_ui.DASHBOARD_HTML

        # P0 #1: Excursion + rpcGap visual isolation
        for marker in (
            "excHatch",
            "--um-exc-band",
            "chartExcursion",
            "chartRpcGap",
            "filteredWithExc",
            "p.excursionRecovery",
            "p.rpcGap",
            "tagExcursion",
            "tagRpcGap",
        ):
            self.assertIn(marker, html)

        # P0 #2 & #3: Overview reconciled periodBody + C/G rows + per-pool badges & Sessions C/G split
        for marker in (
            "billMetaSub",
            "rowTodayCg",
            "rowWeekCg",
            "pool-badge",
            "m.pool === 'claude_gpt' || isClaudeModel(m.model)",
            "sessCardSplit",
            "sessCardRecCg",
        ):
            self.assertIn(marker, html)

        # P1 #5, #7, #8, #9: Critical pool UX, resilience, perf, i18n
        for marker in (
            "visible-sliver",
            "weeklyCapped",
            "poolIdle",
            "claudeGptSince",
            "recCapNote",
            "used.toFixed(3)}%",
            "safeGetStorage",
            "safeSetStorage",
            "dashReqSeq",
            "detectPoolPresence",
            "Math.ceil(val / 25) * 25",
            "if (!rect || !rect.width) return;",
            "json.ok === false",
            "if (activeTab === 'monitor') renderMonitor(latestData);",
            "renderSessionsTreeOnly",
            "localizeObsStr",
            "rawSt.includes('转录补录')",
            "sessThStepNode",
            "sr.nodeLabel",
            "optLangAuto",
        ):
            self.assertIn(marker, html)

        # P2 #10-#12: Responsive breakpoint, wrap, tooltips, chart polish, preset text fix
        for marker in (
            "@media (max-width: 380px)",
            "flex-wrap: wrap;",
            "minTailGap",
            "carbon 2.0% · neon 0.5%",
        ):
            self.assertIn(marker, html)

        # Verify zero missing or unused t.<key> references across both locales
        scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
        js = "\n;\n".join(scripts)
        m_zh = re.search(r"'zh-CN':\s*\{(.*?)\n\s*\},\s*\n\s*'en':", js, re.S)
        m_en = re.search(r"'en':\s*\{(.*?)\n\s*\},\s*\n\s*\};", js, re.S)
        self.assertIsNotNone(m_zh)
        self.assertIsNotNone(m_en)
        zh_keys = set(re.findall(r"^\s+([A-Za-z0-9_]+)\s*:", m_zh.group(1), re.M))
        en_keys = set(re.findall(r"^\s+([A-Za-z0-9_]+)\s*:", m_en.group(1), re.M))
        self.assertEqual(zh_keys, en_keys)
        t_refs = set(re.findall(r"\bt\.([A-Za-z0-9_]+)\b", js))
        self.assertEqual(t_refs - zh_keys, set())
        self.assertEqual(zh_keys - t_refs, set())

        # Validate JS syntax with node --check if Node.js is available
        node_exe = _find_node_exe()
        if node_exe:
            with tempfile.TemporaryDirectory() as td:
                js_path = os.path.join(td, "dashboard_ui_check.js")
                with open(js_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(js)
                res = subprocess.run([node_exe, "--check", js_path], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, msg=res.stderr)


if __name__ == "__main__":
    unittest.main()

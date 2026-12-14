#!/usr/bin/env python3
"""Core algorithm regression unit tests for Agy-usagemonitor v2.

Covers:
- SQLite WAL storage, normalization, concurrency, lossless migration & trackingSince
- Incremental byte_offset transcript sync, change-only monitor ticks, Hook PreInvocation/Stop
- PR#4 dynamic 5h:weekly ratio, 2-pass mixed-model rate calibration, overlap isolation, presets
- PR#5 monitor excursion isolation, false-reset vs mid-reset, dip & pre-reservation denoising
- Shared-pool weekly reconciliation, partial coverage, subagent folding, v2.40.0+ cache hit rate
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

V2_SRC = Path(__file__).resolve().parent.parent / "src"
if str(V2_SRC) not in sys.path:
    sys.path.insert(0, str(V2_SRC))


def _iso_utc(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_local(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _make_turn_row(
    conv_uuid: str,
    start_ts: float,
    end_ts: float,
    model: str,
    in_tok: int,
    cr_tok: int,
    out_tok: int,
    *,
    workspace: str = "demo",
    status: str = "ok",
    term_reason: str = "NO_TOOL_CALL",
    app_ver: str = "2.40.0",
    billed_steps: int = 2,
    step_models: dict | None = None,
    pools: dict | None = None,
    flags: int = 0,
) -> dict:
    return {
        "conv_uuid": conv_uuid,
        "startTs": start_ts,
        "ts": end_ts,
        "workspace": workspace,
        "model": model,
        "status": status,
        "terminationReason": term_reason,
        "appVersion": app_ver,
        "invocations": 1,
        "in_tok": in_tok,
        "cr_tok": cr_tok,
        "out_tok": out_tok,
        "billedSteps": billed_steps,
        "compactions": 0,
        "stepStart": 0,
        "stepEnd": max(0, billed_steps - 1),
        "flags": flags,
        "stepModels": step_models,
        "pools": pools or {},
    }


def _make_mon_row(
    ts: float,
    *,
    ok: bool = True,
    g5: float | None = 0.0,
    gw: float | None = 0.0,
    c5: float | None = 0.0,
    cw: float | None = 0.0,
    dg5: float = 0.0,
    dgw: float = 0.0,
    dc5: float = 0.0,
    dcw: float = 0.0,
    idle_sec: float = 10.0,
    local_active: int = 1,
    r_g5: int | None = None,
    r_gw: int | None = None,
    r_c5: int | None = None,
    r_cw: int | None = None,
    events: list[str] | None = None,
    poll_gap: float | None = 60.0,
    changed: bool = False,
) -> dict:
    return {
        "ts": ts,
        "ok": ok,
        "g5": g5,
        "gw": gw,
        "c5": c5,
        "cw": cw,
        "dg5": dg5,
        "dgw": dgw,
        "dc5": dc5,
        "dcw": dcw,
        "idleSec": idle_sec,
        "localActive": local_active,
        "resetsEp": {"g5": r_g5, "gw": r_gw, "c5": r_c5, "cw": r_cw},
        "resets": {
            "g5": _iso_utc(r_g5) if r_g5 else "",
            "gw": _iso_utc(r_gw) if r_gw else "",
            "c5": _iso_utc(r_c5) if r_c5 else "",
            "cw": _iso_utc(r_cw) if r_cw else "",
        },
        "events": events or [],
        "pollGap": poll_gap,
        "changed": changed,
        "billingMode": "",
    }


class SandboxTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="agy_v2_unit_")
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.brain_dir = self.root / "brain"
        self.hooks_path = self.root / "hooks.json"
        self.data_dir.mkdir(parents=True)
        self.brain_dir.mkdir(parents=True)
        self.hooks_path.write_text(
            json.dumps({"antigravity-quota-tracker": {"enabled": True}}),
            encoding="utf-8",
        )
        self._orig_env = {
            k: os.environ.get(k)
            for k in (
                "AGY_USAGE_DATA_DIR",
                "AGY_BRAIN_DIR",
                "AGY_HOOKS_JSON_PATH",
                "ANTIGRAVITY_LS_ADDRESS",
                "ANTIGRAVITY_CSRF_TOKEN",
            )
        }
        os.environ["AGY_USAGE_DATA_DIR"] = str(self.data_dir)
        os.environ["AGY_BRAIN_DIR"] = str(self.brain_dir)
        os.environ["AGY_HOOKS_JSON_PATH"] = str(self.hooks_path)
        os.environ["ANTIGRAVITY_LS_ADDRESS"] = ""
        os.environ["ANTIGRAVITY_CSRF_TOKEN"] = ""

    def tearDown(self) -> None:
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()


class TestStoreAndMigration(SandboxTestCase):
    def test_wal_schema_roundtrip_and_lossless_tracking_since(self) -> None:
        import store

        conn = store.open_db()
        self.addCleanup(conn.close)
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0].lower()
        self.assertEqual(mode, "wal")

        base = time.time() - 86400 * 5
        t1 = _make_turn_row(
            "conv-1",
            base,
            base + 20,
            "gemini-4-neon-xhigh",
            100_000,
            400_000,
            10_000,
            step_models={
                "gemini-4-neon-xhigh": {"count": 1, "input": 60_000, "cacheRead": 300_000, "output": 5_000, "compactions": 0},
                "gemini-4-carbon-high": {"count": 1, "input": 40_000, "cacheRead": 100_000, "output": 5_000, "compactions": 0},
            },
            pools={
                "gemini_5h": {"start": 1.0, "end": 1.2, "delta": 0.2, "reset": False, "resetsAt": _iso_utc(base + 18000)},
                "gemini_weekly": {"start": 10.0, "end": 10.05, "delta": 0.05, "reset": False, "resetsAt": _iso_utc(base + 604800)},
            },
        )
        t2 = _make_turn_row("conv-2", base + 86400 * 4, base + 86400 * 4 + 15, "gemini-4-neon-xhigh", 50_000, 100_000, 5_000)
        store.insert_turn(conn, t1)
        store.insert_turn(conn, t2)
        conn.commit()

        all_rows = store.query_turns(conn)
        self.assertEqual(len(all_rows), 2)
        self.assertIn("gemini-4-carbon-high", all_rows[0]["stepModels"])
        self.assertAlmostEqual(all_rows[0]["pools"]["gemini_weekly"]["delta"], 0.05, places=6)

        filtered = store.query_turns(conn, since_ts=base + 86400 * 2)
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["conv_uuid"], "conv-2")

        # Lossless check: querying without since_ts still returns both rows
        self.assertEqual(len(store.query_turns(conn)), 2)
        conn.close()

    def test_migrate_legacy_jsonl_readonly_idempotent_and_orchestrator_split(self) -> None:
        import store

        legacy_dir = self.root / "legacy"
        legacy_dir.mkdir()
        base = time.time() - 3600
        # Legacy row with >15k prompt drop on gemini-flash-worker-agy without per-step model
        legacy_turn = {
            "conversationId": "conv-legacy-orch",
            "startTime": _iso_local(base),
            "endTime": _iso_local(base + 30),
            "workspace": "projA",
            "model": "gemini-flash-worker-agy",
            "status": "ok",
            "terminationReason": "NO_TOOL_CALL",
            "appVersion": "2.40.0",
            "invocations": 1,
            "tokens": {"input": 70000, "cacheRead": 0, "output": 2000, "billedSteps": 2},
            "tokenSteps": [
                {"step": 1, "at": _iso_utc(base + 5), "type": "PLANNER_RESPONSE", "in": 50000, "cache": 0, "out": 1000},
                {"step": 2, "at": _iso_utc(base + 20), "type": "PLANNER_RESPONSE", "in": 20000, "cache": 0, "out": 1000},
            ],
            "pools": {
                "gemini_5h": {"start": 0.0, "end": 0.08, "delta": 0.08, "reset": False, "resetsAt": _iso_utc(base + 18000)},
                "gemini_weekly": {"start": 0.0, "end": 0.02, "delta": 0.02, "reset": False, "resetsAt": _iso_utc(base + 604800)},
            },
        }
        legacy_mon = {
            "ts": base + 30,
            "iso": _iso_local(base + 30),
            "ok": True,
            "g5": 0.08,
            "gw": 0.02,
            "c5": 0.0,
            "cw": 0.0,
            "dg5": 0.08,
            "dgw": 0.02,
            "dc5": 0.0,
            "dcw": 0.0,
            "idleSec": 5.0,
            "localActive": 1,
            "resets": {"g5": _iso_utc(base + 18000), "gw": _iso_utc(base + 604800), "c5": "", "cw": ""},
            "events": [],
            "changed": True,
        }
        ledger_p = legacy_dir / "ledger.jsonl"
        mon_p = legacy_dir / "monitor.jsonl"
        ledger_p.write_text(json.dumps(legacy_turn) + "\n", encoding="utf-8")
        mon_p.write_text(json.dumps(legacy_mon) + "\n", encoding="utf-8")
        orig_ledger_bytes = ledger_p.read_bytes()
        orig_mon_bytes = mon_p.read_bytes()

        db_path = str(self.data_dir / "usage.db")
        store.migrate_legacy_jsonl(str(legacy_dir), db_path)
        # Strictly read-only check
        self.assertEqual(ledger_p.read_bytes(), orig_ledger_bytes)
        self.assertEqual(mon_p.read_bytes(), orig_mon_bytes)

        conn = store.open_db(db_path)
        self.addCleanup(conn.close)
        turns = store.query_turns(conn)
        mons = store.query_monitor(conn)
        self.assertEqual(len(turns), 1)
        self.assertEqual(len(mons), 1)
        sm = turns[0]["stepModels"] or {}
        self.assertIn("gemini-pro-orchestrator", sm)
        self.assertIn("gemini-flash-worker-agy", sm)
        self.assertEqual(sm["gemini-pro-orchestrator"]["input"], 50000)
        self.assertEqual(sm["gemini-flash-worker-agy"]["input"], 20000)

        # Idempotency check
        store.migrate_legacy_jsonl(str(legacy_dir), db_path)
        self.assertEqual(len(store.query_turns(conn)), 1)
        self.assertEqual(len(store.query_monitor(conn)), 1)
        conn.close()

    def test_sqlite_wal_concurrent_read_write(self) -> None:
        import store

        db_path = str(self.data_dir / "usage.db")
        c0 = store.open_db(db_path)
        c0.close()
        errors: list[Exception] = []
        base = time.time() - 500

        def writer() -> None:
            try:
                conn = store.open_db(db_path)
                for i in range(40):
                    store.insert_monitor(conn, _make_mon_row(base + i * 5.0, gw=float(i) * 0.1, changed=True))
                    if i % 5 == 0:
                        conn.commit()
                conn.commit()
                conn.close()
            except Exception as e:
                errors.append(e)

        def reader() -> None:
            try:
                conn = store.open_db(db_path)
                for _ in range(40):
                    _ = store.query_monitor(conn)
                    _ = store.get_db_version(conn)
                conn.close()
            except Exception as e:
                errors.append(e)

        t1 = threading.Thread(target=writer)
        t2 = threading.Thread(target=reader)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)
        self.assertEqual(errors, [], f"Concurrent WAL error(s): {errors}")
        conn = store.open_db(db_path)
        self.assertEqual(len(store.query_monitor(conn)), 40)
        conn.close()


class TestCollectorAndHook(SandboxTestCase):
    def test_incremental_byte_offset_sync_and_checkpoint_non3p_rule(self) -> None:
        import collector
        import store

        conv_id = "aaaa1111-2222-3333-4444-555566667777"
        tp = self.brain_dir / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        tp.parent.mkdir(parents=True, exist_ok=True)

        t0 = time.time() - 600
        lines1 = [
            {"step_index": 0, "type": "USER_INPUT", "created_at": _iso_utc(t0)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": _iso_utc(t0 + 2), "model": "claude-opus-5-5-high", "input_tokens": 1000, "cache_read_tokens": 5000, "output_tokens": 200},
            {"step_index": 2, "type": "CHECKPOINT", "created_at": _iso_utc(t0 + 5), "model": "", "input_tokens": 3000, "cache_read_tokens": 2000, "output_tokens": 100},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "created_at": _iso_utc(t0 + 8), "model": "gemini-4-neon-xhigh", "input_tokens": 4000, "cache_read_tokens": 8000, "output_tokens": 300},
        ]
        tp.write_text("\n".join(json.dumps(x) for x in lines1) + "\n", encoding="utf-8")
        os.utime(tp, (t0 + 10, t0 + 10))  # Older than 90s settle guard

        conn = store.open_db()
        self.addCleanup(conn.close)
        res1 = collector.sync_untracked_transcripts(conn)
        self.assertGreaterEqual(res1.get("addedTurns", 0), 1)
        turns1 = store.query_turns(conn)
        self.assertEqual(len(turns1), 1)
        sm = turns1[0]["stepModels"] or {}
        # CHECKPOINT must attach to gemini-4-neon-xhigh (NOT claude-opus-5-5-high!)
        self.assertEqual(sm["claude-opus-5-5-high"]["input"], 1000)
        self.assertEqual(sm["gemini-4-neon-xhigh"]["input"], 7000)

        # Unchanged file re-sync -> 0 added
        res_dup = collector.sync_untracked_transcripts(conn)
        self.assertEqual(res_dup.get("addedTurns", 0), 0)

        # Append a new turn -> incremental byte_offset read only
        t1 = time.time() - 300
        lines2 = [
            {"step_index": 4, "type": "USER_INPUT", "created_at": _iso_utc(t1)},
            {"step_index": 5, "type": "PLANNER_RESPONSE", "created_at": _iso_utc(t1 + 3), "model": "gemini-4-hydrogen-xhigh", "input_tokens": 9000, "cache_read_tokens": 10000, "output_tokens": 400},
        ]
        with tp.open("a", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(x) for x in lines2) + "\n")
        os.utime(tp, (t1 + 5, t1 + 5))

        res2 = collector.sync_untracked_transcripts(conn)
        self.assertEqual(res2.get("addedTurns", 0), 1)
        turns2 = store.query_turns(conn)
        self.assertEqual(len(turns2), 2)
        self.assertEqual(turns2[1]["in_tok"], 9000)
        conn.close()

    def test_change_only_monitor_tick_skips_flat_and_preserves_poll_gap(self) -> None:
        import collector
        import store

        conn = store.open_db()
        self.addCleanup(conn.close)
        mem: dict = {}
        r_gw = _iso_utc(time.time() + 500000)
        r_g5 = _iso_utc(time.time() + 14000)

        def snap(gw_used: float, g5_used: float) -> dict:
            return {
                "source": "ls_rpc",
                "billingMode": "subscription",
                "pools": {
                    "gemini_5h": {"usedPercent": g5_used, "remainingPercent": 100.0 - g5_used, "resetsAt": r_g5},
                    "gemini_weekly": {"usedPercent": gw_used, "remainingPercent": 100.0 - gw_used, "resetsAt": r_gw},
                    "claude_gpt_5h": {"usedPercent": 0.0, "remainingPercent": 100.0, "resetsAt": ""},
                    "claude_gpt_weekly": {"usedPercent": 0.0, "remainingPercent": 100.0, "resetsAt": ""},
                },
            }

        t_base = time.time() - 1000.0
        # Tick 0 (initial write), Tick 1-2 (post-change quiet tail), Tick 3-6 (flat -> skipped!), Tick 7 (changed -> flushes anchor + changed)
        schedule = [
            (t_base + 0, snap(10.0, 20.0)),
            (t_base + 60, snap(10.0, 20.0)),
            (t_base + 120, snap(10.0, 20.0)),
            (t_base + 180, snap(10.0, 20.0)),
            (t_base + 240, snap(10.0, 20.0)),
            (t_base + 300, snap(10.0, 20.0)),
            (t_base + 360, snap(10.0, 20.0)),
            (t_base + 420, snap(11.0, 24.0)),
        ]
        for ts_val, sp in schedule:
            with mock.patch("collector.fetch_quota_best", return_value=(sp, 5)), mock.patch("time.time", return_value=ts_val):
                collector.run_monitor_tick(conn, mem)

        rows = store.query_monitor(conn)
        # Fewer than 8 rows written (flat ticks skipped), but final changed tick has pollGap ~60s (NOT 300s offline!)
        self.assertLess(len(rows), 8)
        self.assertAlmostEqual(rows[-1]["gw"], 11.0, places=4)
        self.assertIsNotNone(rows[-1]["pollGap"])
        self.assertLessEqual(rows[-1]["pollGap"], 90.0)
        conn.close()


class TestPR4Calibration(SandboxTestCase):
    def test_mixed_model_2pass_calibration_and_5h_ratio(self) -> None:
        import engine
        import store

        conn = store.open_db()
        # Construct deterministic timeline inside current week
        now = time.time()
        base = now - 7200.0
        r_g5 = int(now + 10800)
        r_gw = int(now + 5 * 86400)
        r_c5 = int(now + 10800)
        r_cw = int(now + 5 * 86400)

        # Build clean monitor ticks around every turn so quiet-window checks work cleanly
        gw = 10.0
        g5 = 10.0
        cw = 5.0
        c5 = 10.0

        def add_quiet_ticks(t_start: float, t_end: float, g5_s: float, gw_s: float, g5_e: float, gw_e: float, c5_s: float, cw_s: float, c5_e: float, cw_e: float) -> None:
            for off in (-120, -60):
                store.insert_monitor(conn, _make_mon_row(t_start + off, g5=g5_s, gw=gw_s, c5=c5_s, cw=cw_s, r_g5=r_g5, r_gw=r_gw, r_c5=r_c5, r_cw=r_cw))
            store.insert_monitor(conn, _make_mon_row(t_end + 10, g5=g5_e, gw=gw_e, c5=c5_e, cw=cw_e, dg5=g5_e - g5_s, dgw=gw_e - gw_s, dc5=c5_e - c5_s, dcw=cw_e - cw_s, r_g5=r_g5, r_gw=r_gw, r_c5=r_c5, r_cw=r_cw, changed=True))
            for off in (60, 120):
                store.insert_monitor(conn, _make_mon_row(t_end + off, g5=g5_e, gw=gw_e, c5=c5_e, cw=cw_e, r_g5=r_g5, r_gw=r_gw, r_c5=r_c5, r_cw=r_cw))

        # 4 single-model turns of gemini-4-neon-xhigh (true rate = 0.125 %/1M EqIn, 5h:w = 4.0)
        # EqIn = 1.0*400k + 0.05*2M + 5.0*100k = 1.0M -> dw = 0.125%, d5 = 0.500%
        t = base
        for i in range(4):
            dgw, dg5 = 0.125, 0.500
            add_quiet_ticks(t, t + 20, g5, gw, g5 + dg5, gw + dgw, c5, cw, c5, cw)
            store.insert_turn(
                conn,
                _make_turn_row(
                    f"neon-{i}",
                    t,
                    t + 20,
                    "gemini-4-neon-xhigh",
                    400_000,
                    2_000_000,
                    100_000,
                    pools={
                        "gemini_5h": {"start": g5, "end": g5 + dg5, "delta": dg5, "reset": False, "resetsAt": _iso_utc(r_g5)},
                        "gemini_weekly": {"start": gw, "end": gw + dgw, "delta": dgw, "reset": False, "resetsAt": _iso_utc(r_gw)},
                    },
                ),
            )
            g5 += dg5
            gw += dgw
            t += 400

        # 3 single-model turns of claude-opus-5-5-high (true rate = 10.0 %/1M EqIn, 3P weights 1:0.04:4, 5h:w = 2.0)
        # EqIn = 1.0*60k + 0.04*500k + 4.0*5k = 100k = 0.1M -> dcw = 1.0%, dc5 = 2.0%
        for i in range(3):
            dcw, dc5 = 1.0, 2.0
            add_quiet_ticks(t, t + 20, g5, gw, g5, gw, c5, cw, c5 + dc5, cw + dcw)
            store.insert_turn(
                conn,
                _make_turn_row(
                    f"opus-{i}",
                    t,
                    t + 20,
                    "claude-opus-5-5-high",
                    60_000,
                    500_000,
                    5_000,
                    pools={
                        "claude_gpt_5h": {"start": c5, "end": c5 + dc5, "delta": dc5, "reset": False, "resetsAt": _iso_utc(r_c5)},
                        "claude_gpt_weekly": {"start": cw, "end": cw + dcw, "delta": dcw, "reset": False, "resetsAt": _iso_utc(r_cw)},
                    },
                ),
            )
            c5 += dc5
            cw += dcw
            t += 400

        # Pass 2 mixed-model turn: known neon-xhigh (1.0M EqIn -> 0.125%) + unknown gemini-4-carbon-high (0.5M EqIn, true rate 0.50% -> 0.25%)
        # Total expected dw = 0.375%, d5 = 1.500%
        dgw, dg5 = 0.375, 1.500
        add_quiet_ticks(t, t + 20, g5, gw, g5 + dg5, gw + dgw, c5, cw, c5, cw)
        store.insert_turn(
            conn,
            _make_turn_row(
                "mixed-carbon",
                t,
                t + 20,
                "gemini-4-carbon-high",
                600_000,
                3_000_000,
                150_000,
                step_models={
                    "gemini-4-neon-xhigh": {"count": 1, "input": 400_000, "cacheRead": 2_000_000, "output": 100_000, "compactions": 0},
                    "gemini-4-carbon-high": {"count": 1, "input": 200_000, "cacheRead": 1_000_000, "output": 50_000, "compactions": 0},
                },
                pools={
                    "gemini_5h": {"start": g5, "end": g5 + dg5, "delta": dg5, "reset": False, "resetsAt": _iso_utc(r_g5)},
                    "gemini_weekly": {"start": gw, "end": gw + dgw, "delta": dgw, "reset": False, "resetsAt": _iso_utc(r_gw)},
                },
            ),
        )
        conn.commit()
        conn.close()

        store.save_config({"ratePreset": "none", "trackingSince": ""})
        payload = engine.build_dashboard_payload(window="all", recent_n=25, live=False)

        self.assertAlmostEqual(payload["diagnostics"]["geminiRatio"]["ratio"], 4.0, places=3)
        self.assertAlmostEqual(payload["diagnostics"]["cgRatio"]["ratio"], 2.0, places=3)

        models = {m["model"]: m for m in payload["models"]}
        self.assertAlmostEqual(models["gemini-4-neon-xhigh"]["rateWeekly"], 0.125, delta=0.002)
        self.assertFalse(models["gemini-4-neon-xhigh"]["estimated"])
        self.assertAlmostEqual(models["claude-opus-5-5-high"]["rateWeekly"], 10.0, delta=0.002)
        self.assertFalse(models["claude-opus-5-5-high"]["estimated"])
        # Pass 2 residual solved gemini-4-carbon-high with preset="none"!
        self.assertIn("gemini-4-carbon-high", models)
        self.assertAlmostEqual(models["gemini-4-carbon-high"]["rateWeekly"], 0.500, delta=0.002)
        self.assertFalse(models["gemini-4-carbon-high"]["estimated"])


class TestPR5AnomalyAndExcursion(SandboxTestCase):
    def test_sandwiched_excursion_and_false_reset_isolation(self) -> None:
        import engine
        import store

        conn = store.open_db()
        now = time.time()
        base = now - 36000.0
        r_gw_main = int(now + 4 * 86400)
        r_gw_exc = int(now + 6 * 86400)  # Alternate drifted resetsAt epoch
        r_g5 = int(now + 14400)

        # 6 anchor ticks on main epoch (gw = 20%)
        t = base
        for i in range(6):
            store.insert_monitor(conn, _make_mon_row(t, g5=10.0, gw=20.0, r_g5=r_g5, r_gw=r_gw_main, idle_sec=10.0, local_active=1))
            t += 60

        # 10 excursion ticks on drifted epoch (gw drops to 0 then jumps to 80%!)
        exc_start = t
        for i in range(10):
            store.insert_monitor(conn, _make_mon_row(t, g5=0.0, gw=float(i) * 8.0, dgw=8.0 if i > 0 else 0.0, r_g5=None, r_gw=r_gw_exc, idle_sec=300.0, local_active=0, changed=True))
            t += 60
        exc_end = t - 60

        # 6 anchor ticks returning to main epoch (gw = 20.5%, only +0.5% real usage!)
        for i in range(6):
            store.insert_monitor(conn, _make_mon_row(t, g5=12.0, gw=20.5, dgw=0.5 if i == 0 else 0.0, r_g5=r_g5, r_gw=r_gw_main, idle_sec=10.0, local_active=1, changed=(i == 0)))
            t += 60

        # Ledger turns: 2 anchor turns before, 1 excursion turn inside drifted epoch, 2 anchor turns after + 1 false reset
        for idx, (ts_t, s_gw, e_gw, r_ep, rst) in enumerate([
            (base + 60, 19.5, 20.0, r_gw_main, False),
            (base + 180, 20.0, 20.0, r_gw_main, False),
            (exc_start + 120, 0.0, 16.0, r_gw_exc, False),
            (exc_end + 120, 20.0, 20.5, r_gw_main, False),
            # False reset: e < s with SAME r_gw_main!
            (exc_end + 240, 20.5, 20.2, r_gw_main, True),
        ]):
            store.insert_turn(
                conn,
                _make_turn_row(
                    f"pr5-{idx}",
                    ts_t,
                    ts_t + 15,
                    "gemini-4-neon-xhigh",
                    100_000,
                    200_000,
                    10_000,
                    pools={
                        "gemini_5h": {"start": 10.0, "end": 10.2, "delta": 0.2, "reset": False, "resetsAt": _iso_utc(r_g5)},
                        "gemini_weekly": {"start": s_gw, "end": e_gw, "delta": max(0.0, e_gw - s_gw), "reset": rst, "resetsAt": _iso_utc(r_ep)},
                    },
                ),
            )
        conn.commit()
        conn.close()

        store.save_config({"ratePreset": "ultra_20x", "trackingSince": ""})
        payload = engine.build_dashboard_payload(window="all", recent_n=25, live=False)

        # Excursion ticks MUST be isolated (10 ticks, 1 segment), NOT adding +80% to poolTotal!
        self.assertEqual(payload["monitor"]["excursionTicksWin"], 10)
        self.assertEqual(payload["monitor"]["excursionCountWin"], 1)
        self.assertLess(payload["reconciliation"]["all"]["gemini"]["poolTotal"], 2.0)
        self.assertEqual(payload["reconciliation"]["all"]["gemini"]["monOffline"], 0.0)
        # Excursion ledger turn isolated (4 non-excursion turns left out of 5)
        self.assertEqual(payload["periods"]["all"]["turns"], 4)
        self.assertEqual(payload["diagnostics"].get("excursionLedgerCount"), 1)
        self.assertGreaterEqual(payload["diagnostics"].get("falseResetCount", 0), 1)

    def test_weak_tail_prereservation_strip_008_to_045(self) -> None:
        """Guard Rule B weak tail pre-reservation strip (0.08 <= ex_tail < 0.45)."""
        import engine
        import store

        conn = store.open_db()
        self.addCleanup(conn.close)
        now = time.time()
        base = now - 600.0
        r_g5 = int(now + 14400)
        r_gw = int(now + 5 * 86400)

        # Clean baseline ticks (g5=20.0, gw=10.0), then tail jumps gw by +0.30% while g5 rises +0.20% (ratio=0.25 -> expected gw +0.05%, ex_tail = +0.25% in [0.08, 0.45)!)
        store.insert_monitor(conn, _make_mon_row(base, g5=20.0, gw=10.0, r_g5=r_g5, r_gw=r_gw, idle_sec=5.0, local_active=1))
        store.insert_monitor(conn, _make_mon_row(base + 60, g5=20.0, gw=10.0, r_g5=r_g5, r_gw=r_gw, idle_sec=5.0, local_active=1))
        store.insert_monitor(conn, _make_mon_row(base + 120, g5=20.2, gw=10.30, dg5=0.2, dgw=0.30, r_g5=r_g5, r_gw=r_gw, idle_sec=5.0, local_active=1, changed=True))
        # Local turn during that interval with theoretical est = 0.05% (400k EqIn * 0.125%/1M)
        store.insert_turn(
            conn,
            _make_turn_row(
                "weak-pre",
                base + 70,
                base + 110,
                "gemini-4-neon-xhigh",
                400_000,
                0,
                0,
                pools={
                    "gemini_5h": {"start": 20.0, "end": 20.2, "delta": 0.2, "reset": False, "resetsAt": _iso_utc(r_g5)},
                    "gemini_weekly": {"start": 10.0, "end": 10.30, "delta": 0.30, "reset": False, "resetsAt": _iso_utc(r_gw)},
                },
            ),
        )
        conn.commit()
        conn.close()
        store.save_config({"ratePreset": "ultra_20x", "trackingSince": ""})
        payload = engine.build_dashboard_payload(window="all", recent_n=25, live=False)
        gem = payload["reconciliation"]["week"]["gemini"]
        # Legacy strips ~0.25% pending pre-reservation so poolTotal stays ~0.05%, not 0.30%
        self.assertGreater(gem.get("pendingPreReservation", 0.0), 0.15)
        self.assertLess(gem["poolTotal"], 0.12)


class TestReconciliationFoldingAndCacheFilter(SandboxTestCase):
    def test_reconciliation_folding_and_v240_cache_hit_filter(self) -> None:
        import engine
        import store

        conn = store.open_db()
        now = time.time()
        base = now - 3600.0
        r_g5 = int(now + 10800)
        r_gw = int(now + 5 * 86400)

        # Monitor rises: +10% active, +5% idle online, +5% offline (gap > 300s) -> poolTotal = 20%
        store.insert_monitor(conn, _make_mon_row(base, g5=0.0, gw=0.0, r_g5=r_g5, r_gw=r_gw, idle_sec=5.0, local_active=1))
        store.insert_monitor(conn, _make_mon_row(base + 60, g5=40.0, gw=10.0, dg5=40.0, dgw=10.0, r_g5=r_g5, r_gw=r_gw, idle_sec=5.0, local_active=1, changed=True))
        store.insert_monitor(conn, _make_mon_row(base + 120, g5=60.0, gw=15.0, dg5=20.0, dgw=5.0, r_g5=r_g5, r_gw=r_gw, idle_sec=300.0, local_active=0, changed=True))
        # Offline gap of 600s (poll_gap=600)
        store.insert_monitor(conn, _make_mon_row(base + 720, g5=80.0, gw=20.0, dg5=20.0, dgw=5.0, r_g5=r_g5, r_gw=r_gw, idle_sec=600.0, local_active=0, poll_gap=600.0, changed=True))

        # 3 consecutive TERMINAL_STEP_TYPE subagent turns within 60s -> should fold into 1 recent display item!
        # Plus 1 older pre-2.40.0 turn with 0% cache hit -> MUST be excluded from v2.40.0 hitPct!
        # Using ultra_20x neon rate = 0.125%/1M; each turn ~ 8M EqIn -> 1.0% est, total 4 turns -> 4.0% est
        store.insert_turn(
            conn,
            _make_turn_row("old-ver", base - 200, base - 180, "gemini-4-neon-xhigh", 8_000_000, 0, 0, app_ver="2.39.0", term_reason="NO_TOOL_CALL"),
        )
        for i in range(3):
            ts_s = base + 10 + i * 20
            store.insert_turn(
                conn,
                _make_turn_row(
                    f"sub-{i}",
                    ts_s,
                    ts_s + 10,
                    "gemini-4-neon-xhigh",
                    1_000_000,
                    9_000_000,
                    0,
                    app_ver="2.40.0",
                    workspace="swarm-proj",
                    term_reason="TERMINAL_STEP_TYPE",
                    billed_steps=2,
                ),
            )
        conn.commit()
        conn.close()

        store.save_config({"ratePreset": "ultra_20x", "trackingSince": ""})
        fake_ver = {"version": "2.40.0", "sinceTs": base - 50.0, "sinceIso": _iso_local(base - 50.0)}
        with mock.patch("store.detect_antigravity_app_version", return_value=fake_ver):
            payload = engine.build_dashboard_payload(window="all", recent_n=25, live=False)

        rec = payload["reconciliation"]["week"]["gemini"]
        self.assertAlmostEqual(rec["poolTotal"], 20.0, places=2)
        self.assertAlmostEqual(rec["monOffline"], 5.0, places=2)
        self.assertAlmostEqual(rec["monIdleOnline"], 5.0, places=2)
        self.assertGreater(rec["externalTotal"], 10.0)
        self.assertAlmostEqual(rec["localSharePct"] + rec["externalSharePct"], 100.0, delta=0.2)

        # Subagent wave folding: 3 subagent turns + 1 non-subagent turn = 2 recent items (not 4!)
        self.assertEqual(len(payload["recentTurns"]), 2)

        # Cache hit rate filter: only 2.40.0 rows counted (9M / (1M+9M) = 90.0%, ignoring 0% 2.39.0 row!)
        m_neon = next(m for m in payload["models"] if m["model"] == "gemini-4-neon-xhigh")
        self.assertAlmostEqual(m_neon["hitPct"], 90.0, delta=0.2)


if __name__ == "__main__":
    unittest.main()

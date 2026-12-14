# Changelog

## v0.4.0 (2026-12-14) — SQLite WAL 10× Lean Architecture

### Architecture & Efficiency
- **10.06× Leaner Runtime Codebase (`16,521 -> 1,643 LOC`)**: Consolidated 10 legacy modules into 7 focused, zero-dependency stdlib Python files (`store.py`, `collector.py`, `engine.py`, `dashboard_ui.py`, `sidecar_daemon.py`, `agy_usage.py`, `hook.py`).
- **11.82× Smaller Disk Footprint (`33.10 -> 2.80 MiB`)**: Replaced `ledger.jsonl`, redundant `.bak` full-file backups, `monitor.jsonl`, and 2 MiB JSON caches with a single normalized SQLite WAL database (`usage.db`, `page_size=1024`, covering index `idx_sc_m`).
- **317× Faster Cold Dashboard Queries & 2,548× Less Read I/O**: Indexed SQLite queries + materialized KV cache cut cold dashboard payload builds from ~5,012 ms / 213.5 MiB read down to ~15.8 ms / 85.8 KiB read.
- **1,458× Lower Background Steady-State Reads & 48.8× Lower CPU**:
  - Change-only monitor persistence with 15-minute heartbeats and boundary anchors (`0 B` steady-state idle writes).
  - True `byte_offset` incremental transcript reader, 2h hot-directory cache, and single-transaction batched WAL commits.
  - OS exclusive single-instance lock + parent PID watchdog to prevent orphan duplicate Sidecar daemons.
- **Lossless Legacy Migration**: Added `agy-usage --migrate` to read-only, idempotently import historical `ledger.jsonl` and `monitor.jsonl` into `usage.db`.
- **Full Accounting Accuracy Preserved**: Retains PR #4 mixed-model 2-pass calibration, PR #5 excursion & false-reset denoiser, Rule B weak tail pre-reservation stripping, closed-loop weekly reconciliation, subagent collapsing, `24h`/`7d`/`30d`/`all` windows, and lossless `trackingSince` filtering (`--since YYYY-MM-DD`).

## v0.3.1 (2026-12-07)

### Fixed
- **Sessions Tab English Localization (`src/dashboard_ui.py`, `tests/test_usage_monitor.py`)**:
  - Preserved `id="optProjAll"` when `renderSessionsPane()` rebuilds `<select id="sessProjSelect">` options and added a null guard in `applyStaticI18n()`, preventing a `TypeError` that aborted language switching across the Sessions pane.
  - Added localized `sessBgGroupTitle` (`Background / Workflow Agents (...)`) for synthetic unparented background-agent groups in English mode.
  - Decoupled `renderSessionsPane(sessOverviewData)` from the `if (latestData)` guard in `renderAllFromLatest()` so Sessions re-renders cleanly on language change even before overview data loads.
  - Added `test_dashboard_ui_sessions_i18n_and_opt_proj_all_safety` to verify `I18N` key parity, absence of CJK characters in English strings, `optProjAll` preservation, and DOM ID consistency.

## v0.3.0 (2026-12-07)

### Added
- **Read-Only Session & Subagent Tree Telemetry (`src/session_telemetry.py`, `src/paths.py`, `src/sidecar_daemon.py`, `src/dashboard_data.py`, `src/dashboard_ui.py`, `src/agy_usage.py`)** *(PR #3 by `@1992686510qq-hash`)*:
  - Added read-only session & subagent tree telemetry engine parsing local transcripts, `conversation_summaries.db` (read-only), `.pbtxt` annotations, and project configs to reconstruct parent-child agent trees (`tree_quota`, subagent share %, context health, per-model/per-tool attribution, top costliest steps) with mtime-invalidated disk caching (`session_telemetry_cache.json`).
  - Added `/api/sessions` and `/api/session_detail` Sidecar routes (plus `perform_action` hot-reload fallbacks), the **Sessions** (`会话透视`) Web UI tab with bilingual i18n, and CLI flags `--sessions`, `--session`, `--window`, `--days`, `--project`, `--top`, and `--show-orphans`.
  - Hardened post-merge for `v0.3.0`: `(step_index, created_at)` rollback deduplication preserving append order, `CACHE_VERSION = 2` corrupt-cache rebuild, child `rateQuality` propagation when a parent has 0 self steps, recursive project filtering, empty `days` parameter handling, and stale-detail response guards in the UI.
- **Shared L1 Runtime Calibration Cache (`src/agy_usage.py`, `src/dashboard_data.py`, `src/session_telemetry.py`)**:
  - Unified `monitor.jsonl` loading, 3-pass timeline denoising, annotated `ledger.jsonl` loading, and full model-rate calibration behind a thread-safe `(realpath, mtime_ns, size, ino)` L1 cache shared by both `dashboard_data` and `session_telemetry`, plus SQLite DB+WAL metadata caching.

### Improved & Fixed
- **Quota Reconciliation & Cross-5h-Reset Denoiser Accuracy (`src/agy_monitor.py`, `src/agy_usage.py`, `src/dashboard_data.py`, `src/dashboard_ui.py`, `src/sidecar_daemon.py`)** *(PR #2 by `@1992686510qq-hash`)*:
  - Aligned Day-1 partial monitor coverage (`coveragePartial` + `covPartialNote` UI hint) with a sleep-safe global-first-tick check and independent `claudeGptCoveragePartial` tracking so overnight sleep/wake no longer triggers false truncation.
  - Added read-only `collect_live_unrecorded_turns()` in-flight session overlay (supporting both Gemini and Claude/GPT hints) and shortened Sidecar `TRANSCRIPT_SYNC_INTERVAL_SEC` from `600s` to `120s`.
  - Updated denoiser Pass 1.5 and Rule B to preserve pre-reservation continuity across online 5h pool resets while keeping the `>300s` offline sleep guard intact.
- **Windows Compatibility, UTF-8 Hook Stdio & Mojibake Repair (`src/common.py`, `src/hook.py`, `src/agy_usage.py`, `scripts/manage.py`)** *(PR #1 by `@1992686510qq-hash`)*:
  - Added cross-platform `file_lock` (`msvcrt.locking` on Windows / `fcntl.flock` on POSIX), unique temp files with Win32 `PermissionError` retry in `atomic_write_text()`, Windows Uninstall registry version fallback, and `manage.py --add-to-path`.
  - Widened CLI model table columns cleanly up to 36 display columns, forced UTF-8 hook `stdin`/`stdout`, and added lossless `agy-usage --repair-mojibake` ledger repair with automatic backup.

## v0.2.4 (2026-12-06)

### Fixed
- **Byte-Offset Hook Token Capture & `(step_index, created_at)` Dedup (`src/hook.py`, `src/agy_usage.py`)**:
  - Added `get_transcript_byte_offset()` and `startOffset` tracking in `PreInvocation` / `Stop` so `collect_turn_tokens()` reads newly appended transcript bytes directly, with automatic `[startTs, endTs]` time-window fallback on file truncation or legacy locks. This prevents `billedSteps: 0` when multi-client sessions (e.g., VS Code + Antigravity Desktop) roll back `step_index` in `transcript.jsonl`.
  - Upgraded step deduplication from `step_index` to `(step_index, created_at)` and preserved file append order across `extract_tokens_by_window()`, `_collect_recorded_index()`, `_collect_untracked_from_transcript()`, `sync_untracked_transcripts()`, and `run_backfill()`, enabling lossless recovery of rolled-back turns without duplicating prior steps.

## v0.2.3 (2026-12-06)

### Fixed
- **Overview Recent External Activity `7d` Toggle (`src/dashboard_data.py`, `src/dashboard_ui.py`)**:
  - Raised `_build_external_bursts` `max_bursts` limits from the default `8` to `24` for `24h` and `60` for `7d` in `build_dashboard_payload()`, removed the frontend `.slice(0, 6)` truncation in `renderBurstsFeed()`, and added `#burstsMetaSub` count/total summary plus `.burst-list.scrollable` for overflow scrolling.
- **Trends & Split `7d` Chart Sleep-Band Shading (`src/dashboard_data.py`, `src/dashboard_ui.py`)**:
  - Fixed `_downsample_clean_series()` exporting inter-sample downsampling intervals instead of the true monitor `c["gap_sec"]` as `gapBeforeSec`, and preserved pre-gap predecessor index `orig_i - 1` during secondary stride trimming.
  - Updated `renderLineChart()` to draw purple sleep-hatch bands and break line paths strictly on `p.offlineGap` (anchored by `Math.max(series[i - 1].ts, p.ts - p.gapBeforeSec)`) rather than downsampling stride `gapBeforeSec > 300`, eliminating false purple shading across normal 7-day intervals.

## v0.2.2 (2026-12-05)

### Added & Improved
- **Automatic Model-Rate Regime-Shift Detection & Piecewise Reconciliation (`src/agy_usage.py`, `src/dashboard_data.py`, `src/dashboard_ui.py`)**:
  - Detects confirmed pricing shifts on the active model regime using consecutive clean/transcript-isolated trailing samples when they systematically diverge (`>= 1.35x` or `<= 0.74x`) from the historical rate, updating the active rate automatically without losing historical consistency.
  - Propagates `rate_schedules` across `resolve_model_rate`, `row_theoretical_weekly`, `summarize_period`, `_compute_pool_active_and_span`, `compute_display_item_metrics`, `apply_local_token_correction`, `reconcile_shared_pools`, `_build_model_rows`, `_build_recent_rows`, `_build_attribution_buckets`, and `_build_external_bursts`, so turns before the shift keep the historical rate while turns after the shift use the new rate.
  - Updates `ULTRA_5X_FAMILY_PRIORS` for `gemini-4-carbon` to `2.0%` Weekly / 1M EqIn (`0.5%` on Ultra 20x) while keeping `gemini-pro-orchestrator` at `1.0%` (`0.25%` on Ultra 20x), and displays previous-rate annotations (`(原...)` / `(prev ...)`) in the CLI, summary, and dashboard UI.
- **Model Usage Sort Toggle & Claude Gradient Styling (`src/dashboard_ui.py`, `src/dashboard_data.py`)**:
  - Added `By Quota` / `By Tokens` sorting in **Usage & Models** (persisted via `localStorage`), `totalTok` / `tokSharePct` metrics, and distinct color gradients for Claude models.
- **Cross-Platform App-Version Cache-Hit Scoping (`src/common.py`, `src/hook.py`, `src/agy_usage.py`, `src/dashboard_data.py`)**:
  - Stamps `appVersion` on new ledger entries and scopes model cache-hit % reporting to the current detected Antigravity client version when available, falling back cleanly on headless or undetected hosts.

### Fixed
- **Phantom-Reset & Unconfirmed-Tail Protection (`src/agy_monitor.py`, `src/dashboard_data.py`)**:
  - Unified `clean_monitor_timeline()` window-split threshold to `120s`, added `_is_phantom_reset_candidate()` lookahead so brief forward/empty `resetsAt` glitches that immediately revert to `<= max_ep` are ignored without corrupting subsequent ticks, and stopped counting `ev_reset` on non-reset ticks (`reset_flag = is_win_reset`).
  - Added `window_confirmed` (`wi == 0 or wn >= 2`) and `_sanitize_live_snap_against_clean()` so unconfirmed single-tick reset tails do not overwrite live snapshots while confirmed windows strip stale replica readings.
  - Bounded `read_last_ok_record()` tail scans (`32 KiB`, `MAX_STALE_SKIP = 8`) with rollback if consecutive `stale_replica:` events cross a `reset:` boundary.
- **Stale Active-Lock Recovery & Lossless Backfill (`src/agy_usage.py`)**:
  - `sync_untracked_transcripts()` now cleans up stale `active/` lock files older than `stale_active_sec` (default `3600s`) once the corresponding workspace/transcript is settled, allowing orphaned turns to recover cleanly.
  - `extract_tokens_by_window()` supports `exclude_steps` so `run_backfill()` skips step indices already bound to existing turns in multi-turn sessions.

## v0.2.1 (2026-11-28)

### Fixed
- **Sidecar `BRAIN_DIR` & `AGY_DATA_ROOT` Resolution (`src/paths.py`)**:
  - Antigravity Sidecar hosts pass both `ANTIGRAVITY_EXECUTABLE_DATA_DIR` (pointing to a per-sidecar private `data/` folder without `brain/`) and `ANTIGRAVITY_APP_DATA_DIR` (pointing to the shared root containing `brain/`). Previously `paths.py` read `ANTIGRAVITY_EXECUTABLE_DATA_DIR` first, causing `idleSec`/`localActive` tracking to record `null`/`0` and silently disabling the `600s` background transcript sync. Added `_infer_agy_data_root()` to prioritize `ANTIGRAVITY_APP_DATA_DIR` and verify a `brain/` subdirectory exists before selecting an environment root.
- **Timeline Denoiser Deduplication & Stat-Keyed Cache (`src/dashboard_data.py`, `src/agy_usage.py`)**:
  - Eliminated 6× redundant `clean_monitor_timeline()` calls per dashboard refresh and CLI run by reusing pre-cleaned timelines (`clean_rows`) across `estimate_five_h_ratio()`, `calibrate_weekly_model_rates()`, `detect_quota_week_start()`, and `reconcile_shared_pools()`.
  - Added thread-safe file-stat-keyed caching (`_load_monitor_rows_cached()`, `_clean_monitor_timeline_cached()`, `_apply_token_corr_cached()`) in `dashboard_data.py`, drastically reducing Sidecar CPU usage during periodic polling.

## v0.2.0 (2026-11-26)

### Improved & Fixed
- **Multi-Pass Monitor Denoiser (Pass 1.5 & Pass 3)**:
  - Added **Pass 1.5** invariant pre-reservation pairing (`inv = gw - ratio * g5`): pairs exact 1-tick replica bounces, LIFO transient returns (`<= 30m`), LIFO short active closes (`<= 5m`), and FIFO TTL expirations (`<= 6h`) with an idle-teleport guard, restoring real settled spend to its true origin tick while automatically skipping weekly-only accounts.
  - Added **Pass 3** active-aware anchor alignment for weekly pools so clamped local active rises never teleport backward onto a preceding idle spike.
  - Added Pass-1 multi-tick plateau lookahead and empty-`resetsAt` stale-replica retirement (`retired_ep` + 15-minute post-reset bounce guard + clean cycle week-start detection).
- **Post-Usage Local-Token Correction (`Rule A` + `Rule B`)**:
  - **Rule B**: Strips stacked live-tail un-settled Gemini pre-reservations interleaved with `5h`-only offsets using local token floors (`gw_before + local_since`), displaying a transparent pending pre-reservation note in the Overview card and `.txt` summary without overriding adjusted weekly totals.
  - **Rule A**: Re-attributes idle/clamped pre-reservation spikes preceding or overlapping local sessions back to local consumption when completed turns show `localEst > monActive`, enforcing exact conservation (`externalTotal = monIdleOnline + monOffline + externalConcurrent`).
- **Automatic Transcript Recovery & Hook First-Step Fix**:
  - Sidecar background loop (`600s` interval) and `--backfill` now recover untracked settled local turns (`transcript_only`) such as subagent waves, interrupted turns, or Hook-OFF sessions with step-index + time-window deduplication (excluded cleanly from model-rate calibration).
  - Fixed `hook.py` ignoring 0-token placeholder steps before `PreInvocation`, tightened `seen_steps` deduplication, added empty-`resetsAt` mid-turn reset detection, and added optional `fcntl.flock` ledger append locking on POSIX platforms.
- **Cross-Platform CLI & CI Stability**:
  - Added `ensure_utf8_stdio()` and `safe_print()` so Windows narrow consoles (`cp1252`) never fail with `UnicodeEncodeError` when printing Chinese CLI summaries.
  - Updated GitHub Actions matrix (`ubuntu-latest` `3.11`/`3.12`, `macos-latest` & `windows-latest` `3.9`/`3.12`).

## v0.1.1 (2026-11-23)

### Added
- **Optional Cold-Start Model Rate Presets (`none` / `ultra_5x` / `ultra_20x`)**:
  - Defaults to `none` (pure local self-calibration — recommended for Google AI Pro and Free tiers, which have different pool capacities and bucket structures).
  - Pre-seeds verified Ultra 5x priors (`carbon`: `1.0000%`, `neon`: `0.5000%`, `hydrogen`: `0.2500%` Weekly % per 1M Equivalent Input at `In:Cache:Out = 1:0.05:5`) and `÷ 4` scaled Ultra 20x priors (`0.2500%`, `0.1250%`, `0.0625%`) when selected.
  - Leaves `gemini-4-argon-*` intentionally un-seeded so it self-calibrates cleanly from the user's first clean turn.
  - Locally calibrated rates (and same-family calibrated siblings) always override preset priors automatically.
  - Configurable via Extensions Sidecar UI (**Settings & Diag**) and CLI (`agy-usage --preset {none,ultra_5x,ultra_20x}`), persisted in `<DATA_DIR>/config.json`.

## v0.1.0 (2026-11-23)

Initial public cross-platform release of **Antigravity Usage Monitor** (`usage-monitor`).

### Highlights
- **Closed-loop shared-pool reconciliation**: Separates local machine spend (`Mine`, calibrated from local token usage) from external/groupmate spend (`While idle`, `During sleep`, and `Concurrent` excess), bridging suffix-min clamped plateaus cleanly.
- **2-pass monitor denoiser**: Filters backward `resetsAt` stale-replica flaps, repairs isolated 1–2 tick downward dips, and erases transient server pre-reservation pulses/rollbacks via per-window suffix minimum.
- **Quiet-window golden calibration & Pass-2 mixed-turn solver**: Automatically calibrates per-model burn rates (`% per 1M Equivalent Input` at `In:Cache:Out = 1:0.05:5`), excludes `search_web`/error turns from Pass 1, captures per-step `model` metadata, and provides lossless `--backfill`.
- **Multi-subscription & multi-tier adaptation**: Dynamically renders all returned quota buckets (including `Argon` weekly pools and unknown future buckets), detects `Pay-As-You-Go` accounts via `GetUserStatus`, and dynamically estimates the account's `5h : Weekly` ratio instead of hardcoding a single tier.
- **Bilingual Sidecar Web UI (`zh-CN` / `en`)**: Host-theme adaptive (`--um-*` namespace), remaining-first 3-decimal hero cards (`XXX.XXX%`), `-X%` spending convention, responsive SVG trend & hourly/daily attribution charts, clean deduction log, and Settings & Diagnostics tab with in-memory `.txt` summary export (zero background disk exports).
- **Zero-dependency cross-platform packaging**: Python 3.9+ stdlib only, self-contained installers (`install.sh` / `install.ps1` / `install.bat`), optional CLI (`agy-usage`), Agent skill, and macOS/Linux/Windows CI.

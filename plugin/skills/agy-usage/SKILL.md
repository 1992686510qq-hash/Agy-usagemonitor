---
name: agy-usage
description: Inspect Antigravity shared-pool quota reconciliation, 1-minute denoised global pool telemetry, calibrated per-model weekly burn rates, and local conversation token ledgers (SQLite Lite v2 engine). Use when the user asks to check Antigravity quota usage, shared-pool attribution, external/concurrent usage bursts, or model rate calibration.
---

# Antigravity Usage Monitor (`agy-usage`)

Zero-dependency SQLite WAL telemetry & shared-pool accounting plugin for Google Antigravity (`v2.0.0`, re-architected from and inspired by [`lenze374/Agy-usagemonitor`](https://github.com/lenze374/Agy-usagemonitor)).

## Where Data Lives

Runtime state is stored strictly outside workspaces and Antigravity plugin configs:
- **macOS / Linux**: `~/.local/share/agy-usage/` (or `$XDG_DATA_HOME/agy-usage/`)
- **Windows**: `%LOCALAPPDATA%\agy-usage\`
- Override via `AGY_USAGE_DATA_DIR`.

Files:
- `usage.db` (+ `-wal` / `-shm`): compact SQLite WAL store (`turns`, `monitor`, `sync_cursor`, `active_turns`, `models`, `workspaces`, `kv`)
- `config.json`: user preferences (`ratePreset`, `trackingSince`)
- `sidecar_runtime.json`: live local Sidecar PID & HTTP port

## Sidecar Web UI

Open the **UsageMonitor** panel from Antigravity's Extensions / Plugins sidebar (`has_web_ui: true`).
All hero cards highlight **Remaining Quota %** (`3` decimals) while deductions display as **`-X%`**. Supports `24h` / `7d` / `30d` / `all`, lossless `trackingSince` filtering, and `EN` / `ZH` i18n.

## CLI Commands

Run `agy-usage` (if installed with `--with-cli`) or `python <plugin_dir>/sidecars/usage_monitor_daemon/agy_usage.py`:

- `agy-usage` — Offline summary, closed-loop shared-pool reconciliation (`Mine` vs `External`), calibrated per-model rates, and recent conversation groups.
- `agy-usage --live` — Query live 4-pool quotas from local Language Server RPC / Sidecar alongside the SQLite ledger.
- `agy-usage --models` — Show calibrated model burn rates (`% per 1M Equivalent Input`, `Gem 1:0.05:5` / `3P 1:0.04:4`).
- `agy-usage --steps N` — Inspect per-step token counts and model tags for the latest `N` turns.
- `agy-usage --monitor` / `--monitor-changes` — Inspect the denoised 1-minute monitor timeline.
- `agy-usage --migrate` — Idempotently and losslessly import legacy `ledger.jsonl` / `monitor.jsonl` into `usage.db` (read-only on legacy files).
- `agy-usage --since YYYY-MM-DD|none` — Set or clear lossless `trackingSince` start-date filter.
- `agy-usage --preset {none,ultra_5x,ultra_20x}` — Set cold-start model burn-rate preset (auto-overridden once clean local samples calibrate).
- `agy-usage --backfill` — Run full incremental transcript sync.
- `agy-usage --on` / `--off` / `--status` — Toggle or inspect PreInvocation/Stop hooks and saved preferences.

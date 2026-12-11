#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-contained bilingual (zh-CN / en) HTML/CSS/JS Web UI for Antigravity Usage Monitor."""

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>UsageMonitor</title>
  <script src="/preload.js"></script>
  <style>
    :root {
      --um-bg: var(--background, #ffffff);
      --um-fg: var(--foreground, #111827);
      --um-fg-2: color-mix(in srgb, var(--foreground, #111827) 84%, var(--background, #ffffff));
      --um-muted: var(--muted-foreground, color-mix(in srgb, var(--foreground, #111827) 66%, var(--background, #ffffff)));
      --um-surface: var(--card, color-mix(in srgb, var(--foreground, #111827) 4%, var(--background, #ffffff)));
      --um-surface-2: color-mix(in srgb, var(--foreground, #111827) 6%, var(--background, #ffffff));
      --um-surface-hover: color-mix(in srgb, var(--foreground, #111827) 11%, var(--background, #ffffff));
      --um-active-bg: var(--background, #ffffff);
      --um-border: var(--border, color-mix(in srgb, var(--foreground, #111827) 14%, transparent));
      --um-border-strong: color-mix(in srgb, var(--foreground, #111827) 24%, transparent);
      --um-glass: var(--card, var(--background, #ffffff));
      --um-shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.08);
      --um-shadow-md: 0 6px 20px rgba(0, 0, 0, 0.16);

      --um-local: #1d4ed8;
      --um-ext: #c2410c;
      --um-off: #6d28d9;
      --um-g5: #047857;
      --um-cg: #be185d;
      --um-warn: #b45309;
      --um-danger: #b91c1c;
      --um-ok: #047857;
      --um-claude-0a: #db2777;
      --um-claude-0b: #f97316;
      --um-claude-1a: #ea580c;
      --um-claude-1b: #eab308;
      --um-claude-2a: #9333ea;
      --um-claude-2b: #ec4899;
      --um-claude-3a: #e11d48;
      --um-claude-3b: #f59e0b;
      --um-claude-4a: #7c3aed;
      --um-claude-4b: #f43f5e;
      --um-idle-band: color-mix(in srgb, var(--foreground, #111827) 7%, transparent);
      --um-sleep-band: color-mix(in srgb, var(--um-off) 11%, transparent);
      --um-exc-band: color-mix(in srgb, var(--um-warn) 13%, transparent);
      --um-grid-line: color-mix(in srgb, var(--foreground, #111827) 16%, transparent);
      --um-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      --um-sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", Roboto, sans-serif;
    }

    html[data-theme="dark"] {
      --um-bg: var(--background, #141414);
      --um-fg: var(--foreground, #ebebeb);
      --um-fg-2: color-mix(in srgb, var(--foreground, #ebebeb) 86%, var(--background, #141414));
      --um-muted: var(--muted-foreground, color-mix(in srgb, var(--foreground, #ebebeb) 68%, var(--background, #141414)));
      --um-surface: var(--card, color-mix(in srgb, var(--foreground, #ebebeb) 5%, var(--background, #141414)));
      --um-surface-2: color-mix(in srgb, var(--foreground, #ebebeb) 8%, var(--background, #141414));
      --um-surface-hover: color-mix(in srgb, var(--foreground, #ebebeb) 13%, var(--background, #141414));
      --um-active-bg: color-mix(in srgb, var(--foreground, #ebebeb) 14%, var(--background, #141414));
      --um-border: var(--border, color-mix(in srgb, var(--foreground, #ebebeb) 14%, transparent));
      --um-border-strong: color-mix(in srgb, var(--foreground, #ebebeb) 26%, transparent);
      --um-glass: var(--card, var(--background, #1c1f26));
      --um-shadow-sm: 0 1px 3px rgba(0, 0, 0, 0.28);
      --um-shadow-md: 0 10px 26px rgba(0, 0, 0, 0.48);

      --um-local: #93c5fd;
      --um-ext: #fdba74;
      --um-off: #d8b4fe;
      --um-g5: #6ee7b7;
      --um-cg: #f9a8d4;
      --um-warn: #fcd34d;
      --um-danger: #fca5a5;
      --um-ok: #6ee7b7;
      --um-claude-0a: #f472b6;
      --um-claude-0b: #fb923c;
      --um-claude-1a: #fb923c;
      --um-claude-1b: #fde047;
      --um-claude-2a: #c084fc;
      --um-claude-2b: #f472b6;
      --um-claude-3a: #fb7185;
      --um-claude-3b: #fbbf24;
      --um-claude-4a: #a78bfa;
      --um-claude-4b: #fb7185;
    }

    * { box-sizing: border-box; }

    body {
      margin: 0;
      padding: 0;
      background: var(--um-bg);
      color: var(--um-fg);
      font-family: var(--um-sans);
      font-size: 12.5px;
      line-height: 1.45;
      font-variant-numeric: tabular-nums;
      -webkit-font-smoothing: antialiased;
    }

    .app-shell {
      padding: 0 14px 22px;
      min-height: 100vh;
      color: var(--um-fg);
    }

    .header-sticky {
      position: sticky;
      top: 0;
      z-index: 20;
      background: var(--um-bg);
      padding: 10px 14px 8px;
      margin: 0 -14px 10px;
      border-bottom: 1px solid var(--um-border);
    }

    .topbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 5px 8px;
      margin-bottom: 8px;
    }

    .brand {
      display: flex;
      align-items: center;
      gap: 7px;
      min-width: 0;
    }

    .brand-dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--um-ok);
      box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.18);
      flex-shrink: 0;
    }
    .brand-dot.offline {
      background: var(--um-muted);
      box-shadow: none;
    }

    .brand-title {
      font-size: 14px;
      font-weight: 700;
      letter-spacing: -0.015em;
    }

    .meta-pill {
      font-size: 10.5px;
      color: var(--um-fg-2);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      font-family: var(--um-mono);
    }

    .top-actions {
      display: flex;
      align-items: center;
      gap: 5px;
      flex-shrink: 0;
    }

    .seg-tabs {
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 3px;
      background: var(--um-surface-2);
      border: 1px solid var(--um-border);
      border-radius: 9px;
      padding: 3px;
    }

    .tab {
      background: transparent;
      border: 1px solid transparent;
      border-radius: 6px;
      color: var(--um-fg-2);
      padding: 5px 2px;
      font-size: 11px;
      font-weight: 500;
      cursor: pointer;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      transition: background 0.15s, color 0.15s, box-shadow 0.15s, border-color 0.15s;
    }
    .tab:hover { color: var(--um-fg); background: var(--um-surface-hover); }
    .tab.active {
      background: var(--um-active-bg);
      color: var(--um-fg);
      border-color: var(--um-border-strong);
      font-weight: 700;
      box-shadow: var(--um-shadow-sm);
    }

    .pane { display: none; }
    .pane.active { display: block; }

    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 4px;
      background: var(--um-surface);
      color: var(--um-fg);
      border: 1px solid var(--um-border);
      border-radius: 7px;
      padding: 4px 10px;
      font-size: 11.5px;
      font-weight: 500;
      cursor: pointer;
      white-space: nowrap;
      transition: border-color 0.15s, background 0.15s, opacity 0.15s;
    }
    .btn:hover { border-color: var(--um-border-strong); background: var(--um-surface-hover); }
    .btn:disabled { opacity: 0.5; cursor: default; }
    .btn-primary {
      border-color: var(--um-local);
      color: var(--um-local);
      font-weight: 600;
    }
    .btn-icon {
      padding: 4px 7px;
      font-size: 11.5px;
    }

    .pill {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 1px 7px;
      border-radius: 99px;
      font-size: 10.5px;
      font-weight: 600;
      border: 1px solid var(--um-border);
      color: var(--um-fg-2);
      background: var(--um-surface-2);
      white-space: nowrap;
    }
    .pill.ok { color: var(--um-ok); border-color: rgba(4, 120, 87, 0.38); background: rgba(16, 185, 129, 0.14); }
    .pill.warn { color: var(--um-warn); border-color: rgba(180, 83, 9, 0.42); background: rgba(245, 158, 11, 0.15); }
    .pill.danger { color: var(--um-danger); border-color: rgba(185, 28, 28, 0.44); background: rgba(239, 68, 68, 0.15); }
    .pill.critical { color: var(--um-danger); border-color: var(--um-danger); background: rgba(239, 68, 68, 0.24); }
    .pill.pool-badge { padding: 0 5px; font-size: 9.5px; flex-shrink: 0; }
    .pill.local { color: var(--um-local); border-color: rgba(29, 78, 216, 0.38); background: rgba(59, 130, 246, 0.14); }
    .pill.ext { color: var(--um-ext); border-color: rgba(194, 65, 12, 0.42); background: rgba(249, 115, 22, 0.15); }
    .pill.off { color: var(--um-off); border-color: rgba(109, 40, 217, 0.42); background: rgba(139, 92, 246, 0.15); }

    .sec-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin: 14px 0 8px;
      flex-wrap: wrap;
    }
    .sec-head:first-child { margin-top: 2px; }
    .sec-title {
      font-size: 12px;
      font-weight: 700;
      color: var(--um-fg);
      letter-spacing: -0.01em;
    }
    .sec-sub {
      font-size: 11px;
      color: var(--um-muted);
      font-family: var(--um-mono);
    }

    .card {
      background: var(--um-surface);
      border: 1px solid var(--um-border);
      border-radius: 11px;
      padding: 11px 12px;
      box-shadow: var(--um-shadow-sm);
    }

    .grid-2 {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px;
    }
    @media (max-width: 380px) {
      .grid-2 { grid-template-columns: 1fr; }
    }

    .pool-card {
      display: flex;
      flex-direction: column;
      gap: 6px;
      padding: 10px 11px;
    }
    .pool-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 4px;
    }
    .pool-name {
      font-size: 12px;
      font-weight: 600;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .pool-hero {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      justify-content: space-between;
      gap: 2px 6px;
    }
    .pool-pct {
      font-family: var(--um-mono);
      font-size: 16.5px;
      font-weight: 700;
      letter-spacing: -0.02em;
      white-space: nowrap;
    }
    .pool-rem {
      font-size: 11px;
      color: var(--um-muted);
      font-family: var(--um-mono);
      white-space: nowrap;
    }
    .dual-bar {
      display: flex;
      width: 100%;
      height: 7px;
      border-radius: 99px;
      background: var(--um-surface-2);
      overflow: hidden;
      border: 1px solid var(--um-border);
    }
    .dual-seg { height: 100%; transition: width 0.3s ease; }
    .dual-seg.visible-sliver { min-width: 2px; }
    .pool-foot {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      font-size: 10.5px;
      color: var(--um-muted);
      gap: 2px 6px;
    }

    .rec-block { margin-bottom: 12px; }
    .rec-block:last-of-type { margin-bottom: 8px; }
    .rec-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 6px;
      flex-wrap: wrap;
    }
    .rec-title { font-weight: 600; font-size: 12.5px; }
    .rec-split {
      display: flex;
      align-items: center;
      gap: 5px;
      font-family: var(--um-mono);
      font-size: 11px;
    }
    .rec-bar {
      display: flex;
      height: 11px;
      width: 100%;
      border-radius: 99px;
      background: var(--um-surface-2);
      overflow: hidden;
      border: 1px solid var(--um-border);
      margin-bottom: 6px;
    }
    .rec-chips {
      display: flex;
      flex-wrap: wrap;
      gap: 6px 12px;
      font-size: 11px;
      color: var(--um-muted);
    }
    .chip-item {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      font-family: var(--um-mono);
    }
    .swatch {
      width: 8px;
      height: 8px;
      border-radius: 2px;
      flex-shrink: 0;
    }
    .rec-note {
      padding-top: 8px;
      border-top: 1px dashed var(--um-border);
      font-size: 11px;
      color: var(--um-muted);
    }

    .burst-list {
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .burst-list.scrollable {
      max-height: 380px;
      overflow-y: auto;
      padding-right: 3px;
    }
    .burst-item {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 6px 10px;
      align-items: center;
      padding: 8px 10px;
      border-radius: 9px;
      background: var(--um-surface);
      border: 1px solid var(--um-border);
    }
    .burst-main {
      display: flex;
      flex-direction: column;
      gap: 3px;
      min-width: 0;
    }
    .burst-time {
      font-family: var(--um-mono);
      font-size: 11.5px;
      font-weight: 600;
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }
    .burst-sub {
      font-size: 10.5px;
      color: var(--um-muted);
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }
    .burst-val {
      text-align: right;
      font-family: var(--um-mono);
      font-size: 11.5px;
      font-weight: 700;
    }

    .table-wrap {
      width: 100%;
      overflow-x: auto;
      border: 1px solid var(--um-border);
      border-radius: 10px;
      background: var(--um-surface);
      box-shadow: var(--um-shadow-sm);
    }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 11.5px;
    }
    th, td {
      padding: 7px 9px;
      text-align: left;
      border-bottom: 1px solid var(--um-border);
      white-space: nowrap;
    }
    tr:last-child td { border-bottom: none; }
    th {
      font-weight: 600;
      color: var(--um-fg-2);
      font-size: 10.5px;
      background: var(--um-surface-2);
    }
    tbody tr:hover td { background: var(--um-surface-hover); }
    td.num, th.num { text-align: right; font-family: var(--um-mono); }
    tr.row-warn td { background: rgba(245, 158, 11, 0.08); }

    .toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      flex-wrap: wrap;
      margin-bottom: 8px;
    }
    .toolbar-lbl {
      font-size: 11px;
      color: var(--um-fg-2);
      margin-right: 4px;
    }
    .seg-mini {
      display: inline-flex;
      gap: 2px;
      background: var(--um-surface-2);
      border: 1px solid var(--um-border);
      border-radius: 7px;
      padding: 2px;
    }
    .seg-mini button {
      background: transparent;
      border: 1px solid transparent;
      border-radius: 5px;
      color: var(--um-fg-2);
      padding: 3px 8px;
      font-size: 11px;
      font-weight: 500;
      cursor: pointer;
    }
    .seg-mini button:hover {
      color: var(--um-fg);
      background: var(--um-surface-hover);
    }
    .seg-mini button.active {
      background: var(--um-active-bg);
      color: var(--um-fg);
      border-color: var(--um-border-strong);
      font-weight: 700;
      box-shadow: var(--um-shadow-sm);
    }
    .toggle-chk {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      font-size: 11px;
      color: var(--um-fg-2);
      cursor: pointer;
      user-select: none;
    }

    .chart-card {
      position: relative;
      padding: 10px 10px 8px;
      margin-bottom: 10px;
    }
    .chart-legend {
      display: flex;
      flex-wrap: wrap;
      gap: 6px 12px;
      font-size: 11px;
      color: var(--um-muted);
      margin-bottom: 6px;
    }
    .leg-item {
      display: inline-flex;
      align-items: center;
      gap: 5px;
    }
    .leg-dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      flex-shrink: 0;
    }
    .svg-host {
      position: relative;
      width: 100%;
      min-height: 170px;
    }
    .svg-host svg {
      display: block;
      width: 100%;
      height: auto;
      overflow: visible;
    }
    .chart-tooltip {
      position: absolute;
      top: 8px;
      left: 8px;
      z-index: 15;
      pointer-events: none;
      background: var(--um-glass);
      backdrop-filter: blur(8px);
      -webkit-backdrop-filter: blur(8px);
      border: 1px solid var(--um-border-strong);
      border-radius: 8px;
      padding: 6px 9px;
      box-shadow: var(--um-shadow-md);
      font-size: 11px;
      line-height: 1.45;
      min-width: 165px;
      max-width: 245px;
      opacity: 0;
      transition: opacity 0.1s ease;
    }
    .chart-tooltip.show { opacity: 1; }
    .tt-time {
      font-family: var(--um-mono);
      font-weight: 700;
      font-size: 11px;
      margin-bottom: 3px;
      display: flex;
      justify-content: space-between;
      gap: 8px;
    }
    .tt-row {
      display: flex;
      justify-content: space-between;
      gap: 10px;
      font-family: var(--um-mono);
      font-size: 10.5px;
    }

    .model-bars {
      display: flex;
      flex-direction: column;
      gap: 7px;
      margin-bottom: 10px;
    }
    .mbar-row {
      display: flex;
      flex-direction: column;
      gap: 4px;
      padding: 8px 10px;
      border-radius: 9px;
      background: var(--um-surface);
      border: 1px solid var(--um-border);
    }
    .mbar-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      font-size: 11.5px;
    }
    .mbar-name {
      font-weight: 600;
      font-family: var(--um-mono);
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .mbar-track {
      height: 7px;
      width: 100%;
      border-radius: 99px;
      background: var(--um-surface-2);
      overflow: hidden;
    }
    .mbar-fill {
      height: 100%;
      border-radius: 99px;
      background: linear-gradient(90deg, var(--um-local), var(--um-g5));
    }
    .mbar-fill.claude-bar-0 { background: linear-gradient(90deg, var(--um-claude-0a), var(--um-claude-0b)); }
    .mbar-fill.claude-bar-1 { background: linear-gradient(90deg, var(--um-claude-1a), var(--um-claude-1b)); }
    .mbar-fill.claude-bar-2 { background: linear-gradient(90deg, var(--um-claude-2a), var(--um-claude-2b)); }
    .mbar-fill.claude-bar-3 { background: linear-gradient(90deg, var(--um-claude-3a), var(--um-claude-3b)); }
    .mbar-fill.claude-bar-4 { background: linear-gradient(90deg, var(--um-claude-4a), var(--um-claude-4b)); }
    .models-meta-line {
      margin: -4px 0 8px;
      font-size: 11px;
      color: var(--um-muted);
      font-family: var(--um-mono);
    }
    .mbar-sub {
      display: flex;
      justify-content: space-between;
      font-size: 10.5px;
      color: var(--um-muted);
      font-family: var(--um-mono);
      flex-wrap: wrap;
      gap: 4px;
    }

    .ops-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 7px;
      margin-bottom: 8px;
    }
    .toast {
      font-size: 11.5px;
      color: var(--um-local);
      min-height: 18px;
      margin-bottom: 8px;
      font-family: var(--um-mono);
    }
    .diag-row {
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 10px;
      padding: 5px 0;
      border-bottom: 1px solid var(--um-border);
      font-size: 11.5px;
    }
    .diag-row:last-child { border-bottom: none; }
    .diag-k { color: var(--um-muted); flex-shrink: 0; }
    .diag-v {
      font-family: var(--um-mono);
      text-align: right;
      word-break: break-all;
      color: var(--um-fg);
    }
    select {
      background: var(--um-surface);
      color: var(--um-fg);
      border: 1px solid var(--um-border);
      border-radius: 7px;
      padding: 4px 9px;
      font-size: 12px;
      font-family: var(--um-mono);
    }
    pre.daily-pre {
      margin: 8px 0 0;
      padding: 10px;
      background: var(--um-surface);
      border: 1px solid var(--um-border);
      border-radius: 10px;
      font-family: var(--um-mono);
      font-size: 11px;
      line-height: 1.5;
      overflow-x: auto;
      max-height: 280px;
      white-space: pre;
    }
    .empty {
      color: var(--um-muted);
      padding: 14px 10px;
      text-align: center;
      font-size: 11.5px;
    }

    /* Sessions & Subagents Tab */
    .sess-controls {
      display: flex;
      flex-direction: column;
      gap: 6px;
      margin-bottom: 10px;
    }
    .sess-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      flex-wrap: wrap;
    }
    .sess-input {
      flex: 1 1 130px;
      min-width: 110px;
      background: var(--um-surface);
      color: var(--um-fg);
      border: 1px solid var(--um-border);
      border-radius: 7px;
      padding: 4px 8px;
      font-size: 11.5px;
      font-family: var(--um-sans);
    }
    .sess-sum-card {
      padding: 9px 10px;
      display: flex;
      flex-direction: column;
      gap: 3px;
    }
    .sess-sum-lbl {
      font-size: 10.5px;
      color: var(--um-muted);
    }
    .sess-sum-val {
      font-family: var(--um-mono);
      font-size: 14.5px;
      font-weight: 700;
      color: var(--um-fg);
    }
    .sess-sum-sub {
      font-family: var(--um-mono);
      font-size: 10.5px;
      color: var(--um-muted);
      word-break: break-word;
    }
    .proj-bars {
      display: flex;
      flex-direction: column;
      gap: 6px;
      margin-bottom: 10px;
    }
    .proj-chip-row {
      padding: 6px 9px;
      border-radius: 8px;
      background: var(--um-surface);
      border: 1px solid var(--um-border);
      cursor: pointer;
      transition: border-color 0.15s, background 0.15s;
    }
    .proj-chip-row:hover { background: var(--um-surface-hover); }
    .proj-chip-row.active {
      border-color: var(--um-local);
      box-shadow: 0 0 0 1px color-mix(in srgb, var(--um-local) 40%, transparent);
    }
    .proj-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      font-size: 11.5px;
      margin-bottom: 3px;
    }
    .proj-track {
      height: 5px;
      border-radius: 99px;
      background: var(--um-surface-2);
      overflow: hidden;
    }
    .proj-fill {
      height: 100%;
      border-radius: 99px;
      background: linear-gradient(90deg, var(--um-local), var(--um-off));
    }
    .sess-tree-list {
      display: flex;
      flex-direction: column;
      gap: 7px;
    }
    .sess-card {
      background: var(--um-surface);
      border: 1px solid var(--um-border);
      border-radius: 10px;
      padding: 8px 10px;
      box-shadow: var(--um-shadow-sm);
    }
    .sess-head {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 6px 8px;
      align-items: start;
    }
    .sess-title-line {
      display: flex;
      align-items: center;
      gap: 5px;
      flex-wrap: wrap;
      min-width: 0;
    }
    .sess-title {
      font-weight: 600;
      font-size: 12px;
      color: var(--um-fg);
      word-break: break-word;
    }
    .sess-id {
      font-family: var(--um-mono);
      font-size: 10px;
      color: var(--um-muted);
    }
    .sess-right {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-shrink: 0;
    }
    .sess-cost {
      text-align: right;
      font-family: var(--um-mono);
    }
    .sess-cost-main {
      font-size: 12px;
      font-weight: 700;
      color: var(--um-local);
    }
    .sess-cost-sub {
      font-size: 10px;
      color: var(--um-muted);
    }
    .sess-meta-line {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
      margin-top: 4px;
      font-size: 10.5px;
      color: var(--um-muted);
      font-family: var(--um-mono);
    }
    .btn-xs {
      padding: 2px 6px;
      font-size: 10.5px;
      border-radius: 5px;
    }
    .sess-children {
      margin-top: 7px;
      padding-left: 10px;
      border-left: 2px solid var(--um-border);
      display: flex;
      flex-direction: column;
      gap: 5px;
    }
    .sess-children .sess-children .sess-children {
      padding-left: 4px;
    }
    .sess-child-card {
      padding: 6px 8px;
      border-radius: 7px;
      background: var(--um-surface-2);
      border: 1px solid var(--um-border);
    }
    .sess-detail-box {
      margin-top: 8px;
      padding: 8px 9px;
      border-radius: 8px;
      background: var(--um-bg);
      border: 1px solid var(--um-border-strong);
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .sess-det-sec-title {
      font-size: 11px;
      font-weight: 700;
      color: var(--um-fg-2);
      margin-bottom: 4px;
    }
    .sess-health-grid {
      display: flex;
      flex-wrap: wrap;
      gap: 5px 10px;
      font-family: var(--um-mono);
      font-size: 10.5px;
      color: var(--um-fg-2);
    }
    .sess-mini-tbl th, .sess-mini-tbl td {
      padding: 4px 6px;
      font-size: 10.5px;
    }
  </style>
</head>
<body>
  <div class="app-shell">
  <div class="header-sticky">
    <div class="topbar">
      <div class="brand">
        <span id="liveDot" class="brand-dot offline"></span>
        <span class="brand-title">UsageMonitor</span>
        <span id="liveSourceTag" class="meta-pill" title="-">-</span>
      </div>
      <div class="top-actions">
        <span id="hookBadge" class="pill">-</span>
        <button id="langToggleBtn" class="btn btn-icon" title="Switch language">中/EN</button>
        <button id="refreshBtn" class="btn btn-icon" title="Refresh">↻</button>
      </div>
    </div>
    <div class="seg-tabs">
      <button class="tab active" data-tab="overview" id="tabOverview" title="总览">总览</button>
      <button class="tab" data-tab="monitor" id="tabMonitor" title="趋势与分账">趋势与分账</button>
      <button class="tab" data-tab="ledger" id="tabLedger" title="我的用量">我的用量</button>
      <button class="tab" data-tab="sessions" id="tabSessions" title="会话透视">会话透视</button>
      <button class="tab" data-tab="settings" id="tabSettings" title="设置与诊断">设置与诊断</button>
    </div>
  </div>

  <!-- TAB 1: OVERVIEW -->
  <div id="pane-overview" class="pane active">
    <div class="sec-head">
      <span class="sec-title" id="secRemTitle">当前剩余额度</span>
      <span id="metaLine" class="sec-sub">-</span>
    </div>
    <div id="poolsGrid" class="grid-2"></div>

    <div class="sec-head">
      <span class="sec-title" id="secWhoTitle">这周谁用了多少？</span>
      <span id="weekSinceTag" class="sec-sub"></span>
    </div>
    <div id="reconcileCard" class="card"></div>

    <div class="sec-head">
      <span class="sec-title" id="secExtTitle">最近别人啥时候在用</span>
      <div class="seg-mini" id="overviewBurstGroup">
        <button class="active" data-obw="24h" id="btnObw24h">近24小时</button>
        <button data-obw="7d" id="btnObw7d">近7天</button>
      </div>
    </div>
    <div class="models-meta-line" id="burstsMetaSub"></div>
    <div id="burstsFeed" class="burst-list"></div>

    <div class="sec-head">
      <span class="sec-title" id="secBillTitle">我的简明账单</span>
      <span id="billMetaSub" class="sec-sub"></span>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th id="thPeriod">时间</th>
            <th class="num" id="thTurnsSteps">对话/步数</th>
            <th class="num" id="thTokens">Token</th>
            <th class="num" id="thMine">我用的</th>
            <th class="num" id="thOther">别人用的</th>
            <th class="num" id="thPoolTot">账号共用</th>
          </tr>
        </thead>
        <tbody id="periodBody"></tbody>
      </table>
    </div>
  </div>

  <!-- TAB 2: MONITOR CHARTS & EVENTS -->
  <div id="pane-monitor" class="pane">
    <div class="toolbar">
      <div style="display:flex;align-items:center;gap:4px;">
        <span class="toolbar-lbl" id="lblWin">看最近:</span>
        <div class="seg-mini" id="winGroup">
          <button data-win="today" id="btnWinToday">今天</button>
          <button class="active" data-win="24h" id="btnWin24h">近24小时</button>
          <button data-win="7d" id="btnWin7d">近7天</button>
        </div>
      </div>
      <div class="seg-mini" id="poolGroup">
        <button class="active" data-pool="gemini" id="btnPoolGem">Gemini</button>
        <button data-pool="cg" id="btnPoolCg">Claude/GPT</button>
        <button data-pool="both" id="btnPoolBoth">全部</button>
      </div>
      <label class="toggle-chk" id="lblRawNoise">
        <input type="checkbox" id="chkRawNoise" />
        <span id="txtRawNoise">对比原始数据</span>
      </label>
    </div>

    <div class="card chart-card">
      <div class="sec-head" style="margin:0 0 6px;">
        <span class="sec-title" id="chartLineTitle">额度剩余走势</span>
        <span id="chgMeta" class="sec-sub">-</span>
      </div>
      <div class="chart-legend" id="lineLegend"></div>
      <div class="svg-host" id="lineChartHost">
        <div id="lineTooltip" class="chart-tooltip"></div>
      </div>
    </div>

    <div class="card chart-card">
      <div class="sec-head" style="margin:0 0 6px;">
        <span class="sec-title" id="barTitle">每小时谁用了多少</span>
        <div class="seg-mini" id="barPoolGroup">
          <button class="active" data-bpool="gw" id="btnBarGw">Gemini 这周</button>
          <button data-bpool="cw" id="btnBarCw">Claude/GPT 这周</button>
        </div>
      </div>
      <div class="chart-legend">
        <span class="leg-item"><i class="leg-dot" style="background:var(--um-local)"></i><span id="legMine">我用的</span></span>
        <span class="leg-item"><i class="leg-dot" style="background:var(--um-ext)"></i><span id="legExt">别人用的</span></span>
        <span class="leg-item"><i class="leg-dot" style="background:var(--um-off)"></i><span id="legSleep">电脑休眠期间</span></span>
      </div>
      <div class="svg-host" id="barChartHost">
        <div id="barTooltip" class="chart-tooltip"></div>
      </div>
      <div id="barOverlayHint" style="display:none;font-size:10.5px;color:var(--um-muted);margin:-2px 0 6px;font-family:var(--um-mono);"></div>
    </div>

    <div class="sec-head">
      <span class="sec-title" id="secChangesTitle">每次扣额记录</span>
      <div class="seg-mini" id="chgFilterGroup">
        <button class="active" data-cfilter="all" id="btnChgAll">全部</button>
        <button data-cfilter="ext" id="btnChgExt">仅他人消耗</button>
        <button data-cfilter="reset" id="btnChgReset">重置</button>
      </div>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th id="thChgTime">时间</th>
            <th class="num" id="thChgG5">Gem 5h 剩</th>
            <th class="num" id="thChgGw">Gem 这周 剩</th>
            <th class="num" id="thChgCw">C/G 这周 剩</th>
            <th id="thChgTag">当时情况</th>
          </tr>
        </thead>
        <tbody id="changesBody"></tbody>
      </table>
    </div>
  </div>

  <!-- TAB 3: LEDGER & MODELS -->
  <div id="pane-ledger" class="pane">
    <div class="sec-head">
      <span class="sec-title" id="secModelsTitle">我最常用哪些模型</span>
      <div class="seg-mini" id="modelSortGroup">
        <button class="active" data-msort="quota" id="btnModelSortQuota">按耗额</button>
        <button data-msort="token" id="btnModelSortToken">按Token</button>
      </div>
    </div>
    <div class="models-meta-line" id="modelsMetaSub">In:Cache:Out = 1:0.05:5</div>
    <div id="modelBars" class="model-bars"></div>

    <div class="sec-head">
      <span class="sec-title" id="secRecentTurnsTitle">我最近的对话记录 (最近 25 组)</span>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th id="thRecTime">时间</th>
            <th id="thRecWs">项目</th>
            <th id="thRecModel">模型</th>
            <th class="num" id="thRecSteps">步数</th>
            <th class="num" id="thRecMine">我用的</th>
            <th class="num" id="thRecObs">接口测得</th>
            <th id="thRecNote">说明</th>
          </tr>
        </thead>
        <tbody id="recentBody"></tbody>
      </table>
    </div>
  </div>

  <!-- TAB 4: SESSIONS & SUBAGENTS -->
  <div id="pane-sessions" class="pane">
    <div class="sess-controls">
      <div class="sess-row">
        <div class="seg-mini" id="sessWinGroup">
          <button data-swin="today" id="btnSwinToday">今日</button>
          <button data-swin="24h" id="btnSwin24h">24h</button>
          <button class="active" data-swin="week" id="btnSwinWeek">本周</button>
          <button data-swin="7d" id="btnSwin7d">7d</button>
          <button data-swin="all" id="btnSwinAll">全部</button>
        </div>
        <select id="sessSortSelect" title="Sort">
          <option value="tree_quota" id="optSortTree">按总耗额</option>
          <option value="subagent_quota" id="optSortSub">按子代理耗额</option>
          <option value="tokens" id="optSortTok">按 Token</option>
          <option value="recent" id="optSortRec">按最近活跃</option>
        </select>
      </div>
      <div class="sess-row">
        <select id="sessProjSelect" style="max-width:46%;">
          <option value="" id="optProjAll">全部项目</option>
        </select>
        <input id="sessSearchInput" class="sess-input" type="search" placeholder="搜索标题 / ID / 模型..." />
        <label class="toggle-chk">
          <input type="checkbox" id="chkGroupOrphans" checked />
          <span id="txtGroupOrphans">折叠无父后台代理</span>
        </label>
      </div>
    </div>

    <div class="sec-head" style="margin-top:4px;">
      <span class="sec-title" id="secSessSummaryTitle">会话与子代理透视总览</span>
      <span id="sessMetaLine" class="sec-sub">-</span>
    </div>
    <div id="sessSummaryGrid" class="grid-2" style="margin-bottom:10px;"></div>

    <div class="sec-head">
      <span class="sec-title" id="secSessProjTitle">按项目消耗分布 (点击筛选)</span>
      <span id="sessProjClearHint" class="sec-sub"></span>
    </div>
    <div id="sessProjectsCard" class="proj-bars"></div>

    <div class="sec-head">
      <span class="sec-title" id="secSessTreeTitle">会话与子代理树 (点击展开与详情)</span>
      <span id="sessCountSub" class="sec-sub">-</span>
    </div>
    <div id="sessTreeList" class="sess-tree-list"></div>
  </div>

  <!-- TAB 5: SETTINGS & DIAGNOSTICS -->
  <div id="pane-settings" class="pane">
    <div class="sec-head">
      <span class="sec-title" id="secControlsTitle">控制与操作</span>
      <select id="langSelect">
        <option value="auto" id="optLangAuto">Auto (System)</option>
        <option value="zh-CN">简体中文</option>
        <option value="en">English</option>
      </select>
    </div>
    <div class="ops-grid">
      <button class="btn" id="btnToggleHook">开/关自动记账</button>
      <button class="btn" id="btnBackfill">补录缺失 Token</button>
      <button class="btn btn-primary" id="btnCopySummary">复制文本摘要</button>
      <button class="btn" id="btnDownloadSummary">下载 .txt 摘要</button>
    </div>
    <div id="opsToast" class="toast"></div>

    <div class="sec-head">
      <span class="sec-title" id="secPresetTitle">冷启动模型单价预设</span>
    </div>
    <div class="card">
      <select id="presetSelect" style="width:100%;margin-bottom:6px;">
        <option value="none" id="optPresetNone">关闭 — 仅按本机实测自动校准</option>
        <option value="ultra_5x" id="optPresetUltra5x">Google AI Ultra 5x (carbon 2.0% · neon 0.5% · hydrogen 0.25%)</option>
        <option value="ultra_20x" id="optPresetUltra20x">Google AI Ultra 20x (carbon 0.5% · neon 0.125% · hydrogen 0.0625%)</option>
      </select>
      <div id="presetNote" style="font-size:11px;color:var(--um-muted);line-height:1.45;">
        仅适用于 Ultra 5x / 20x 用户冷启动；Pro 与免费用户请保持关闭。有本地实测样本时自动覆盖；gemini-4-argon 暂不预置，会在首轮实测后自动校准。
      </div>
    </div>

    <div class="sec-head">
      <span class="sec-title" id="secDiagTitle">运行诊断</span>
    </div>
    <div id="diagCard" class="card"></div>

    <pre id="summaryPreview" class="daily-pre" style="display:none;"></pre>
  </div>
  </div>

  <script>
    function safeGetStorage(key, fallback) {
      try {
        const val = localStorage.getItem(key);
        return val === null ? fallback : val;
      } catch (_e) {
        return fallback;
      }
    }
    function safeSetStorage(key, val) {
      try {
        localStorage.setItem(key, val);
      } catch (_e) {
        // ignore sandboxed/restricted storage errors
      }
    }

    const params = new URLSearchParams(window.location.search);
    const uiToken = params.get('token') || '';
    let activeTab = 'overview';
    let currentWindow = '24h';
    let overviewBurstWindow = '24h';
    let linePoolMode = 'gemini';
    let barPoolMode = 'gw';
    let chgFilter = 'all';
    let modelSortMode = safeGetStorage('um_model_sort', 'quota') === 'token' ? 'token' : 'quota';
    let showRawNoise = false;
    let latestData = null;
    let bootUiVersion = '';
    let langPref = safeGetStorage('um_lang', 'auto') || 'auto';
    let dashReqSeq = 0;
    let sessWindow = 'week';
    let sessProject = '';
    let sessQuery = '';
    let sessSortBy = 'tree_quota';
    let sessGroupOrphans = true;
    let sessOverviewData = null;
    const sessExpanded = new Set();
    const sessDetailOpen = new Set();
    const sessDetailCache = {};
    const sessShowAllChildren = new Set();
    let sessReqSeq = 0;

    const I18N = {
      'zh-CN': {
        tabOverview: '总览',
        tabMonitor: '趋势分账',
        tabMonitorFull: '趋势与分账',
        tabLedger: '我的用量',
        tabSessions: '会话透视',
        tabSettings: '设置诊断',
        tabSettingsFull: '设置与诊断',
        langToggleTip: '切换语言',
        sessSortTip: '排序方式',
        optLangAuto: '自动 (跟随系统)',
        liveOnline: '实时已连',
        liveOffline: '离线',
        liveOfflineTip: '本地接口离线',
        hookOn: '自动记账 开',
        hookOff: '自动记账 关',
        refreshTip: '立即刷新',
        secRem: '当前剩余额度',
        secWho: '这周谁用了多少？',
        secExt: '最近别人啥时候在用',
        secBill: '我的简明账单',
        billMetaSub: '轮/Token 含全模型 · % 按池对齐',
        winToday: '今天',
        win24h: '近24小时',
        win7d: '近7天',
        allPools: '全部',
        thPeriod: '时间',
        thTurnsSteps: '对话/步数',
        thMine: '我用的',
        thOther: '别人用的',
        thPoolTot: '账号共用',
        rowToday: '今天 (Gem)',
        rowWeek: '这周 (Gem)',
        rowTodayCg: '今天 (C/G)',
        rowWeekCg: '这周 (C/G)',
        healthy: '充裕',
        tight: '偏紧',
        low: '告急',
        critical: '即将耗尽',
        weeklyCapped: '受周池限制',
        exhausted: '已用完',
        disabled: '已停用',
        poolIdle: '空闲',
        usedWord: '已用',
        resetWord: '重置',
        remWord: '剩',
        totUsedWord: '共耗',
        cycleShort: s => `自 ${s}`,
        recCapNote: p => `本机估算 ${p} 略高于实测（单价波动）`,
        rolling5h: '5小时滚动额度',
        weeklyPool: '周额度池',
        poolSplitHint: (l, e) => `我 ${l} · 别人 ${e}`,
        noLivePools: '暂无实时额度数据',
        paygoNotice: '当前账号为按量付费模式 (Pay-As-You-Go)，无周期性共享额度池；「我的用量」中的本地 Token 记账仍正常工作。',
        weekSince: s => `本周期自 ${s} 起`,
        myShare: p => `我占 ${p}%`,
        extShare: p => `别人占 ${p}%`,
        chipMine: '我用的',
        chipExtOn: '别人用的(电脑开着时)',
        chipExtOff: '电脑休眠期间',
        recNote: '按你电脑的 Token 记录算「我用的」，其余扣额计入「别人用的 / 休眠期间」。',
        pendingPreresNote: p => `当前含未结算预扣约 ${p}%（已按本机 Token 暂修正）`,
        tokenCorrNote: p => `已按本机 Token 修正预扣错位 ${p}%`,
        covPartialNote: s => `监控自 ${s} 起覆盖（分账按同区间对齐）`,
        liveOverlayNote: (n, p) => `已实时归入 ${n} 个进行中/待入账并发会话 (-${p}%)`,
        uncalOverlayNote: tok => `另有 ${tok} 待校准 Token 暂不计入 %（可到设置页选 Ultra 预设）`,
        gemWeekTitle: 'Gemini 这周',
        cgWeekTitle: 'Claude/GPT 这周',
        pillIdle: '我没用电脑时',
        pillSleep: '电脑休眠期间',
        pillConc: '与你同时用',
        pillMixedConc: '含与你同时用',
        pillDual: '双池',
        durApprox: d => `持续约 ${d}`,
        sub5hPool: s => `5小时池 ${s}`,
        subConc: s => `含并发 ${s}`,
        weeklyUnit: '周额度',
        fiveHUnit: '5小时',
        noExtBursts: '这段时间没人偷偷用你的额度',
        burstsMeta: (w, n, parts) => `${w} 共 ${n} 次${parts ? ' · ' + parts : ''}`,
        lookRecent: '看最近:',
        compareRaw: '对比原始数据',
        compareRawTip: '叠加官方未过滤跳变的原始曲线',
        lineTitle: '额度剩余走势',
        filteredNoise: n => `已自动过滤 ${n} 次系统误报跳变`,
        filteredWithExc: (n, e) => `已过滤 ${n} 次误报 · 隔离 ${e} 段异常`,
        noLineData: '这段时间记录太少，暂时画不出曲线',
        noBarData: '这段时间暂无数据',
        barDayGem: '每天谁用了多少 (Gemini)',
        barDayCg: '每天谁用了多少 (Claude/GPT)',
        barHourGem: '每小时谁用了多少 (Gemini)',
        barHourCg: '每小时谁用了多少 (Claude/GPT)',
        chartSleep: '休眠',
        chartExcursion: '异常已隔离',
        chartRpcGap: '接口暂断',
        stSleepWake: '休眠刚醒',
        stExcursion: '服务端异常(已隔离)',
        stRpcGap: '接口暂断',
        stIdle: '我没用电脑',
        stActive: '你正在用',
        ttGemWk: 'Gem 这周',
        ttGem5h: 'Gem 5h',
        ttCgWk: 'C/G 这周',
        poolBadgeGem: 'Gemini',
        poolBadgeCg: 'C/G',
        obsTokOnly: '仅Token',
        obsSleep: '跨休眠',
        obsRollback: '水位回退',
        mixedPoolTip: (models, g, c) => `混池明细: ${models} | Gem ${g} · C/G ${c}`,
        barTotal: v => `共 ${v}`,
        secChanges: '每次扣额记录',
        filterExt: '仅他人消耗',
        filterReset: '重置',
        thChgTime: '时间',
        thChgG5: 'Gem 5h 剩',
        thChgGw: 'Gem 这周 剩',
        thChgCw: 'C/G 这周 剩',
        thChgTag: '当时情况',
        noChanges: '当前筛选下没有扣额记录',
        secModels: '我最常用哪些模型',
        sortByQuota: '按耗额',
        sortByToken: '按Token',
        modelsMetaToken: '按总 Token (In+Cache+Out) 排序',
        modelsMetaTokenWithVer: v => `按总 Token 排序 · 缓存命中仅统计 v${v}`,
        tokBreakdown: (i, c, o) => `In ${i} / C ${c} / Out ${o}`,
        pendingCal: '待采集',
        estSibling: '* 参考同系',
        estPreset: '* 预设初值',
        ratePrev: p => ` (原${p})`,
        modelSub: (t, s, hit) => `${t} 次对话 / ${s} 步 · 缓存命中 ${hit}%`,
        modelSubNoCurCache: (t, s) => `${t} 次对话 / ${s} 步 · 缓存命中 - (当前版本暂无)`,
        modelsMetaWithVer: v => `In:Cache:Out = 1:0.05:5 · 缓存命中仅统计 v${v}`,
        ratePer1M: r => `每1M耗额 ${r}`,
        noModels: '暂无模型用量记录',
        secRecent: '我最近的对话记录 (最近 25 组)',
        thRecTime: '时间',
        thRecWs: '项目',
        thRecModel: '模型',
        thRecSteps: '步数',
        thRecObs: '接口测得',
        thRecNote: '说明',
        contamPill: '撞车偏高',
        contamTip: '你发消息时刚好有别人在用或系统抖动，请以「我用的」为准',
        normalPill: '正常',
        noTurns: '暂无对话记录',
        secControls: '控制与操作',
        btnToggleHook: '开/关自动记账',
        btnBackfill: '补录缺失 Token',
        btnCopySummary: '复制文本摘要',
        btnDownloadSummary: '下载 .txt 摘要',
        secPreset: '冷启动模型单价预设',
        presetNone: '关闭 — 仅按本机实测自动校准（推荐 Pro / 免费用户）',
        presetUltra5x: 'Google AI Ultra 5x（carbon 2.0% · neon 0.5% · hydrogen 0.25%）',
        presetUltra20x: 'Google AI Ultra 20x（carbon 0.5% · neon 0.125% · hydrogen 0.0625%）',
        presetNote: '仅适用于 Ultra 5x / 20x 用户冷启动估算；Pro 与免费用户请保持关闭。积累到本机干净实测样本后会自动覆盖预设；gemini-4-argon 暂不预置，会在首轮实测后自动校准。',
        presetSaved: p => `已切换单价预设: ${p}`,
        secDiag: '运行诊断',
        running: '执行中...',
        done: '已完成',
        opFailed: m => `操作失败: ${m}`,
        copiedSummary: '已复制当前摘要到剪贴板',
        copyFailed: '复制失败',
        downloadedSummary: f => `已下载 ${f}`,
        diagVer: '插件版本',
        diagAppVer: 'Antigravity 版本',
        diagBill: '计费模式',
        diagPreset: '冷启动预设',
        diagPresetVal: p => p === 'ultra_5x' ? 'Ultra 5x' : (p === 'ultra_20x' ? 'Ultra 20x' : '关闭 (纯自校准)'),
        diagRatioGem: 'Gemini 5h:周 比例',
        diagRatioCg: 'C/G 5h:周 比例',
        diagCal: (r, n, ok) => ok ? `${r}:1 (已校准 n=${n})` : `${r}:1 (默认兜底 n=${n})`,
        diagPools: '识别到的额度池',
        diagCounts: '本地账本 / 监控采样',
        diagTranscriptSync: '转录补录轮次',
        diagDir: '数据存储目录',
        diagEnv: '运行环境',
        updatedAt: t => `更新于 ${t}`,
        refreshFail: m => `刷新失败: ${m}`,
        tagReset: '额度重置',
        tagExcursion: '服务端异常恢复',
        tagRpcGap: d => `接口暂断(${d})`,
        tagSleep: d => `休眠期间(${d})`,
        tagExtIdle: d => `别人用了(闲置${d})`,
        tagExt: '别人用了',
        tagActive: '你正在用',
        tagJustNow: s => `你刚用完(${s}秒前)`,
        sessWinToday: '今日',
        sessWin24h: '24h',
        sessWinWeek: '本周',
        sessWin7d: '7d',
        sessWinAll: '全部',
        optSortTree: '按总耗额',
        optSortSub: '按子代理耗额',
        optSortTok: '按 Token',
        optSortRec: '按最近活跃',
        optProjAll: '全部项目',
        sessSearchPh: '搜索标题 / ID / 模型...',
        txtGroupOrphans: '折叠无父后台代理',
        secSessSummaryTitle: '会话与子代理透视总览',
        secSessProjTitle: '按项目消耗分布 (点击筛选)',
        secSessTreeTitle: '会话与子代理树 (点击展开与详情)',
        sessClickClear: '点已选项目可取消筛选',
        sessCardCount: '活跃会话 / 子代理',
        sessCardCountSub: (n, r, c) => `共 ${n} 个活跃节点 · 本地已校准 ${c} 个模型`,
        sessCardSpend: '透视周耗额 (含5h参考)',
        sessCardSplit: (g, c) => `Gem ${g} · C/G ${c}`,
        sessCardUncal: t => `另有待校准 Token ${t} (未计%)`,
        sessCardAllCal: '当前活跃步骤均已纳入估算',
        sessCardSubShare: '子代理总占比',
        sessCardSubSub: (wk, tk) => `子代理周耗 ${wk} · Token ${tk}`,
        sessCardRec: '与主账本 localEst 对账',
        sessCardRecDiff: (l, d) => `主账本 ${l} · 差值 ${d}`,
        sessCardRecGem: (l, d) => `Gem 账本 ${l} (差 ${d})`,
        sessCardRecCg: (l, d) => `C/G 账本 ${l} (差 ${d})`,
        sessCardRecNoLedger: '全部历史窗口不做主账本局部截断对账',
        sessRecNote: '差异通常来自尚未进账的进行中轮次或补录前后台子代理',
        sessNoData: '当前筛选下没有匹配的会话记录',
        sessLoading: '正在加载会话透视...',
        sessLoadFail: m => `加载会话透视失败: ${m}`,
        sessProjMeta: (s, sub, st, tk) => `${s} 会话 / ${sub} 子代理 · ${st} 步 · ${tk}`,
        sessBgGroupBadge: '后台代理组',
        sessBgGroupTitle: p => `后台/工作流代理 (${p})`,
        sessSubBadge: n => `${n} 子代理`,
        sessChainTag: '链',
        sessSubSharePill: p => `子代理 ${p}%`,
        sessDetailBtn: '详情',
        sessDetailHideBtn: '收起',
        sessUncalMark: '含待校准模型',
        sessStepsHit: (st, tok, hit) => `${st} 步 · ${tok} · 命中 ${hit}`,
        sessShowMoreChildren: n => `展开剩余 ${n} 个子代理...`,
        sessDetHealth: '上下文健康度',
        sessDetModels: '分模型明细 (含 Plan/Execute 混跑)',
        sessDetTools: 'Top 调用工具 (按所在推理步均摊)',
        sessDetSteps: '最烧钱单步 Top 5',
        sessDetHealthRow: (h, avgP, maxP, comp, err) => `命中 ${h} · 均Ctx ${avgP} · 峰Ctx ${maxP} · 压缩 ${comp} · 报错 ${err}`,
        sessThModel: '模型',
        sessThSteps: '步',
        sessThTok: 'Token',
        sessThQuota: '周耗额',
        sessThTool: '工具',
        sessThCalls: '次(步)',
        sessThAttrTok: '关联Tok',
        sessThAttrQuota: '关联耗额',
        sessThStepNo: '步',
        sessThStepTime: '时间',
        sessThStepNode: '节点',
        sessThStepTools: '工具/状态',
        sessChkFlag: '压缩',
        sessErrFlag: '报错',
        sessOutsideProj: '无绑定项目',
      },
      'en': {
        tabOverview: 'Overview',
        tabMonitor: 'Trends',
        tabMonitorFull: 'Trends & Split',
        tabLedger: 'Usage',
        tabSessions: 'Sessions',
        tabSettings: 'Settings',
        tabSettingsFull: 'Settings & Diagnostics',
        langToggleTip: 'Switch language',
        sessSortTip: 'Sort order',
        optLangAuto: 'Auto (System)',
        liveOnline: 'Live',
        liveOffline: 'Offline',
        liveOfflineTip: 'Local LS bridge offline',
        hookOn: 'Hook ON',
        hookOff: 'Hook OFF',
        refreshTip: 'Refresh now',
        secRem: 'Remaining Quota',
        secWho: 'Weekly Attribution',
        secExt: 'Recent External Usage',
        secBill: 'My Ledger Summary',
        billMetaSub: 'Turns/Tokens: all models · %: per pool',
        winToday: 'Today',
        win24h: '24h',
        win7d: '7d',
        allPools: 'All',
        thPeriod: 'Period',
        thTurnsSteps: 'Turns/Steps',
        thMine: 'Mine',
        thOther: 'External',
        thPoolTot: 'Pool Total',
        rowToday: 'Today (Gem)',
        rowWeek: 'Week (Gem)',
        rowTodayCg: 'Today (C/G)',
        rowWeekCg: 'Week (C/G)',
        healthy: 'Healthy',
        tight: 'Tight',
        low: 'Low',
        critical: 'Critical',
        weeklyCapped: 'Weekly capped',
        exhausted: 'Exhausted',
        disabled: 'Disabled',
        poolIdle: 'Idle',
        usedWord: 'Used',
        resetWord: 'resets',
        remWord: 'Left',
        totUsedWord: 'Total',
        cycleShort: s => `since ${s}`,
        recCapNote: p => `Local est ${p} slightly above measured (rate variance)`,
        rolling5h: '5h rolling quota',
        weeklyPool: 'Weekly quota pool',
        poolSplitHint: (l, e) => `Mine ${l} · Ext ${e}`,
        noLivePools: 'No live quota pools available',
        paygoNotice: 'Account uses Pay-As-You-Go billing with no periodic quota pools. Local token tracking in "My Usage" remains active.',
        weekSince: s => `Cycle since ${s}`,
        myShare: p => `Mine ${p}%`,
        extShare: p => `Ext ${p}%`,
        chipMine: 'Mine',
        chipExtOn: 'External (while awake)',
        chipExtOff: 'During sleep',
        recNote: '"Mine" is derived from local token usage; remaining pool deductions count as external / sleep.',
        pendingPreresNote: p => `Includes ~${p}% pending pre-reservation (adjusted via local tokens)`,
        tokenCorrNote: p => `Adjusted ${p}% pre-reservation shift via local tokens`,
        covPartialNote: s => `Monitor coverage starts ${s} (reconciled over same span)`,
        liveOverlayNote: (n, p) => `Includes ${n} in-flight/unsynced local session(s) (-${p}%)`,
        uncalOverlayNote: tok => `${tok} uncalibrated tokens excluded from % (check rate preset in Settings)`,
        gemWeekTitle: 'Gemini Weekly',
        cgWeekTitle: 'Claude/GPT Weekly',
        pillIdle: 'While idle',
        pillSleep: 'During sleep',
        pillConc: 'Concurrent',
        pillMixedConc: 'Incl. concurrent',
        pillDual: 'Both pools',
        durApprox: d => `~${d}`,
        sub5hPool: s => `5h pool ${s}`,
        subConc: s => `concurrent ${s}`,
        weeklyUnit: 'Weekly',
        fiveHUnit: '5h',
        noExtBursts: 'No external pool consumption detected in this window',
        burstsMeta: (w, n, parts) => `${w} · ${n} event${n === 1 ? '' : 's'}${parts ? ' · ' + parts : ''}`,
        lookRecent: 'Range:',
        compareRaw: 'Raw overlay',
        compareRawTip: 'Overlay unfiltered raw quota series with server noise spikes',
        lineTitle: 'Remaining Quota Trend',
        filteredNoise: n => `Filtered ${n} server rollback/spike noise ticks`,
        filteredWithExc: (n, e) => `Filtered ${n} spikes · Isolated ${e} outage${e === 1 ? '' : 's'}`,
        noLineData: 'Not enough monitor samples to plot trend yet',
        noBarData: 'No bucket data in this range',
        barDayGem: 'Daily Split (Gemini)',
        barDayCg: 'Daily Split (Claude/GPT)',
        barHourGem: 'Hourly Split (Gemini)',
        barHourCg: 'Hourly Split (Claude/GPT)',
        chartSleep: 'Sleep',
        chartExcursion: 'Outage isolated',
        chartRpcGap: 'API gap',
        stSleepWake: 'Wake after sleep',
        stExcursion: 'Outage (isolated)',
        stRpcGap: 'API gap',
        stIdle: 'Idle',
        stActive: 'Active',
        ttGemWk: 'Gem Wk',
        ttGem5h: 'Gem 5h',
        ttCgWk: 'C/G Wk',
        poolBadgeGem: 'Gemini',
        poolBadgeCg: 'C/G',
        obsTokOnly: 'Token only',
        obsSleep: 'Sleep gap',
        obsRollback: 'Rollback',
        mixedPoolTip: (models, g, c) => `Mixed pools: ${models} | Gem ${g} · C/G ${c}`,
        barTotal: v => `Total ${v}`,
        secChanges: 'Deduction Log',
        filterExt: 'External only',
        filterReset: 'Resets',
        thChgTime: 'Time',
        thChgG5: 'Gem 5h Left',
        thChgGw: 'Gem Wk Left',
        thChgCw: 'C/G Wk Left',
        thChgTag: 'Context',
        noChanges: 'No matching deduction events',
        secModels: 'Calibrated Model Usage',
        sortByQuota: 'By Quota',
        sortByToken: 'By Tokens',
        modelsMetaToken: 'Sorted by total tokens (In+Cache+Out)',
        modelsMetaTokenWithVer: v => `Sorted by total tokens · Cache hit: v${v} only`,
        tokBreakdown: (i, c, o) => `In ${i} / C ${c} / Out ${o}`,
        pendingCal: 'pending',
        estSibling: '* family fallback',
        estPreset: '* preset prior',
        ratePrev: p => ` (prev ${p})`,
        modelSub: (t, s, hit) => `${t} turns / ${s} steps · Cache hit ${hit}%`,
        modelSubNoCurCache: (t, s) => `${t} turns / ${s} steps · Cache hit - (no current-ver data)`,
        modelsMetaWithVer: v => `In:Cache:Out = 1:0.05:5 · Cache hit: v${v} only`,
        ratePer1M: r => `${r} / 1M EqIn`,
        noModels: 'No model usage recorded yet',
        secRecent: 'Recent Conversations (Last 25)',
        thRecTime: 'Time',
        thRecWs: 'Workspace',
        thRecModel: 'Model',
        thRecSteps: 'Steps',
        thRecObs: 'Measured',
        thRecNote: 'Status',
        contamPill: 'Concurrent/Spike',
        contamTip: 'Measured delta exceeded local theoretical spend (concurrent user or spike)',
        normalPill: 'OK',
        noTurns: 'No conversations recorded yet',
        secControls: 'Controls & Actions',
        btnToggleHook: 'Toggle Hook',
        btnBackfill: 'Backfill Tokens',
        btnCopySummary: 'Copy Text Summary',
        btnDownloadSummary: 'Download .txt Summary',
        secPreset: 'Cold-Start Model Rate Preset',
        presetNone: 'Off — Self-calibrate from local data only (Pro / Free)',
        presetUltra5x: 'Google AI Ultra 5x (carbon 2.0% · neon 0.5% · hydrogen 0.25%)',
        presetUltra20x: 'Google AI Ultra 20x (carbon 0.5% · neon 0.125% · hydrogen 0.0625%)',
        presetNote: 'Applies to Google AI Ultra 5x / 20x cold start only; keep Off for Pro & Free tiers. Local clean samples always override presets automatically. gemini-4-argon stays un-seeded until observed locally.',
        presetSaved: p => `Rate preset updated: ${p}`,
        secDiag: 'Diagnostics',
        running: 'Running...',
        done: 'Done',
        opFailed: m => `Action failed: ${m}`,
        copiedSummary: 'Summary copied to clipboard',
        copyFailed: 'Copy failed',
        downloadedSummary: f => `Downloaded ${f}`,
        diagVer: 'Plugin Version',
        diagAppVer: 'Antigravity Version',
        diagBill: 'Billing Mode',
        diagPreset: 'Rate Preset',
        diagPresetVal: p => p === 'ultra_5x' ? 'Ultra 5x' : (p === 'ultra_20x' ? 'Ultra 20x' : 'Off (self-calibrated)'),
        diagRatioGem: 'Gemini 5h:Weekly Ratio',
        diagRatioCg: 'C/G 5h:Weekly Ratio',
        diagCal: (r, n, ok) => ok ? `${r}:1 (calibrated n=${n})` : `${r}:1 (default n=${n})`,
        diagPools: 'Detected Pools',
        diagCounts: 'Ledger / Monitor Rows',
        diagTranscriptSync: 'Transcript-Synced Turns',
        diagDir: 'Runtime Data Dir',
        diagEnv: 'Platform / Python',
        updatedAt: t => `Updated ${t}`,
        refreshFail: m => `Refresh failed: ${m}`,
        tagReset: 'Quota Reset',
        tagExcursion: 'Outage recovery',
        tagRpcGap: d => `API gap (${d})`,
        tagSleep: d => `Sleep (${d})`,
        tagExtIdle: d => `External (idle ${d})`,
        tagExt: 'External',
        tagActive: 'Active',
        tagJustNow: s => `Recent (${s}s ago)`,
        sessWinToday: 'Today',
        sessWin24h: '24h',
        sessWinWeek: 'Week',
        sessWin7d: '7d',
        sessWinAll: 'All',
        optSortTree: 'Tree Spend',
        optSortSub: 'Subagent Spend',
        optSortTok: 'Tokens',
        optSortRec: 'Most Recent',
        optProjAll: 'All Projects',
        sessSearchPh: 'Search title / ID / model...',
        txtGroupOrphans: 'Group unparented background agents',
        secSessSummaryTitle: 'Session & Subagent Telemetry',
        secSessProjTitle: 'Usage by Project (Click to Filter)',
        secSessTreeTitle: 'Session & Subagent Trees',
        sessClickClear: 'Click active project again to clear',
        sessCardCount: 'Active Roots / Subagents',
        sessCardCountSub: (n, r, c) => `${n} active nodes · ${c} calibrated models`,
        sessCardSpend: 'Telemetry Weekly Spend (5h ref)',
        sessCardSplit: (g, c) => `Gem ${g} · C/G ${c}`,
        sessCardUncal: t => `+${t} uncalibrated tokens (excluded from %)`,
        sessCardAllCal: 'All active steps are calibrated/estimated',
        sessCardSubShare: 'Subagent Share',
        sessCardSubSub: (wk, tk) => `Subagents ${wk} · Tokens ${tk}`,
        sessCardRec: 'Reconcile vs Main Ledger',
        sessCardRecDiff: (l, d) => `Ledger ${l} · Diff ${d}`,
        sessCardRecGem: (l, d) => `Gem ledger ${l} (diff ${d})`,
        sessCardRecCg: (l, d) => `C/G ledger ${l} (diff ${d})`,
        sessCardRecNoLedger: 'Full-history view skips windowed ledger diff',
        sessRecNote: 'Diff typically reflects in-flight turns or pre-hook background runs',
        sessNoData: 'No matching sessions in this filter',
        sessLoading: 'Loading session telemetry...',
        sessLoadFail: m => `Failed to load sessions: ${m}`,
        sessProjMeta: (s, sub, st, tk) => `${s} roots / ${sub} sub · ${st} steps · ${tk}`,
        sessBgGroupBadge: 'BG Group',
        sessBgGroupTitle: p => `Background / Workflow Agents (${p})`,
        sessSubBadge: n => `${n} sub`,
        sessChainTag: 'chain',
        sessSubSharePill: p => `Sub ${p}%`,
        sessDetailBtn: 'Detail',
        sessDetailHideBtn: 'Hide',
        sessUncalMark: 'has uncalibrated',
        sessStepsHit: (st, tok, hit) => `${st} steps · ${tok} · Hit ${hit}`,
        sessShowMoreChildren: n => `Show ${n} more subagents...`,
        sessDetHealth: 'Context Health',
        sessDetModels: 'Per-Model Breakdown',
        sessDetTools: 'Top Tools (step-split attribution)',
        sessDetSteps: 'Top 5 Costliest Steps',
        sessDetHealthRow: (h, avgP, maxP, comp, err) => `Hit ${h} · AvgCtx ${avgP} · MaxCtx ${maxP} · Comp ${comp} · Err ${err}`,
        sessThModel: 'Model',
        sessThSteps: 'Steps',
        sessThTok: 'Tokens',
        sessThQuota: 'Weekly',
        sessThTool: 'Tool',
        sessThCalls: 'Calls',
        sessThAttrTok: 'Attr Tok',
        sessThAttrQuota: 'Attr %',
        sessThStepNo: 'Step',
        sessThStepTime: 'Time',
        sessThStepNode: 'Node',
        sessThStepTools: 'Tools / Flags',
        sessChkFlag: 'CHK',
        sessErrFlag: 'ERR',
        sessOutsideProj: 'Unbound Project',
      },
    };

    function effLang() {
      if (langPref === 'en' || langPref === 'zh-CN') return langPref;
      return String(navigator.language || '').toLowerCase().startsWith('zh') ? 'zh-CN' : 'en';
    }
    function T() {
      return I18N[effLang()] || I18N['en'];
    }

    function applyStaticI18n() {
      const t = T();
      document.documentElement.lang = effLang();
      document.getElementById('tabOverview').textContent = t.tabOverview;
      document.getElementById('tabOverview').title = t.tabOverview;
      document.getElementById('tabMonitor').textContent = t.tabMonitor;
      document.getElementById('tabMonitor').title = t.tabMonitorFull;
      document.getElementById('tabLedger').textContent = t.tabLedger;
      document.getElementById('tabLedger').title = t.tabLedger;
      document.getElementById('tabSessions').textContent = t.tabSessions;
      document.getElementById('tabSessions').title = t.tabSessions;
      document.getElementById('tabSettings').textContent = t.tabSettings;
      document.getElementById('tabSettings').title = t.tabSettingsFull;
      document.getElementById('refreshBtn').title = t.refreshTip;
      document.getElementById('langToggleBtn').textContent = effLang() === 'zh-CN' ? 'EN' : '中文';
      document.getElementById('langToggleBtn').title = t.langToggleTip;
      document.getElementById('langSelect').value = langPref;
      document.getElementById('optLangAuto').textContent = t.optLangAuto;

      document.getElementById('secRemTitle').textContent = t.secRem;
      document.getElementById('secWhoTitle').textContent = t.secWho;
      document.getElementById('secExtTitle').textContent = t.secExt;
      document.getElementById('secBillTitle').textContent = t.secBill;
      document.getElementById('billMetaSub').textContent = t.billMetaSub;
      document.getElementById('btnObw24h').textContent = t.win24h;
      document.getElementById('btnObw7d').textContent = t.win7d;
      document.getElementById('thPeriod').textContent = t.thPeriod;
      document.getElementById('thTurnsSteps').textContent = t.thTurnsSteps;
      document.getElementById('thMine').textContent = t.thMine;
      document.getElementById('thOther').textContent = t.thOther;
      document.getElementById('thPoolTot').textContent = t.thPoolTot;

      document.getElementById('lblWin').textContent = t.lookRecent;
      document.getElementById('btnWinToday').textContent = t.winToday;
      document.getElementById('btnWin24h').textContent = t.win24h;
      document.getElementById('btnWin7d').textContent = t.win7d;
      document.getElementById('btnPoolBoth').textContent = t.allPools;
      document.getElementById('lblRawNoise').title = t.compareRawTip;
      document.getElementById('txtRawNoise').textContent = t.compareRaw;
      document.getElementById('chartLineTitle').textContent = t.lineTitle;
      document.getElementById('btnBarGw').textContent = t.gemWeekTitle;
      document.getElementById('btnBarCw').textContent = t.cgWeekTitle;
      document.getElementById('legMine').textContent = t.chipMine;
      document.getElementById('legExt').textContent = t.pillConc === 'Concurrent' ? 'External' : '别人用的';
      document.getElementById('legSleep').textContent = t.chipExtOff;
      document.getElementById('secChangesTitle').textContent = t.secChanges;
      document.getElementById('btnChgAll').textContent = t.allPools;
      document.getElementById('btnChgExt').textContent = t.filterExt;
      document.getElementById('btnChgReset').textContent = t.filterReset;
      document.getElementById('thChgTime').textContent = t.thChgTime;
      document.getElementById('thChgG5').textContent = t.thChgG5;
      document.getElementById('thChgGw').textContent = t.thChgGw;
      document.getElementById('thChgCw').textContent = t.thChgCw;
      document.getElementById('thChgTag').textContent = t.thChgTag;

      document.getElementById('secModelsTitle').textContent = t.secModels;
      const btnQuota = document.getElementById('btnModelSortQuota');
      const btnToken = document.getElementById('btnModelSortToken');
      if (btnQuota && btnToken) {
        btnQuota.textContent = t.sortByQuota;
        btnToken.textContent = t.sortByToken;
        btnQuota.classList.toggle('active', modelSortMode === 'quota');
        btnToken.classList.toggle('active', modelSortMode === 'token');
      }
      document.getElementById('secRecentTurnsTitle').textContent = t.secRecent;
      document.getElementById('thRecTime').textContent = t.thRecTime;
      document.getElementById('thRecWs').textContent = t.thRecWs;
      document.getElementById('thRecModel').textContent = t.thRecModel;
      document.getElementById('thRecSteps').textContent = t.thRecSteps;
      document.getElementById('thRecMine').textContent = t.thMine;
      document.getElementById('thRecObs').textContent = t.thRecObs;
      document.getElementById('thRecNote').textContent = t.thRecNote;

      document.getElementById('secControlsTitle').textContent = t.secControls;
      document.getElementById('btnToggleHook').textContent = t.btnToggleHook;
      document.getElementById('btnBackfill').textContent = t.btnBackfill;
      document.getElementById('btnCopySummary').textContent = t.btnCopySummary;
      document.getElementById('btnDownloadSummary').textContent = t.btnDownloadSummary;
      document.getElementById('secPresetTitle').textContent = t.secPreset;
      document.getElementById('optPresetNone').textContent = t.presetNone;
      document.getElementById('optPresetUltra5x').textContent = t.presetUltra5x;
      document.getElementById('optPresetUltra20x').textContent = t.presetUltra20x;
      document.getElementById('presetNote').textContent = t.presetNote;
      document.getElementById('secDiagTitle').textContent = t.secDiag;

      document.getElementById('btnSwinToday').textContent = t.sessWinToday;
      document.getElementById('btnSwin24h').textContent = t.sessWin24h;
      document.getElementById('btnSwinWeek').textContent = t.sessWinWeek;
      document.getElementById('btnSwin7d').textContent = t.sessWin7d;
      document.getElementById('btnSwinAll').textContent = t.sessWinAll;
      document.getElementById('sessSortSelect').title = t.sessSortTip;
      document.getElementById('optSortTree').textContent = t.optSortTree;
      document.getElementById('optSortSub').textContent = t.optSortSub;
      document.getElementById('optSortTok').textContent = t.optSortTok;
      document.getElementById('optSortRec').textContent = t.optSortRec;
      const optProjAll = document.getElementById('optProjAll');
      if (optProjAll) optProjAll.textContent = t.optProjAll;
      document.getElementById('sessSearchInput').placeholder = t.sessSearchPh;
      document.getElementById('txtGroupOrphans').textContent = t.txtGroupOrphans;
      document.getElementById('secSessSummaryTitle').textContent = t.secSessSummaryTitle;
      document.getElementById('secSessProjTitle').textContent = t.secSessProjTitle;
      document.getElementById('secSessTreeTitle').textContent = t.secSessTreeTitle;
      document.getElementById('sessProjClearHint').textContent = sessProject ? t.sessClickClear : '';
    }

    const _themeCanvas = document.createElement('canvas');
    _themeCanvas.width = 1;
    _themeCanvas.height = 1;
    const _themeCtx = _themeCanvas.getContext('2d');

    function _colorToRgba(str) {
      if (!str) return null;
      const raw = String(str).trim();
      if (!raw || raw === 'transparent' || raw === 'none') return { r: 0, g: 0, b: 0, a: 0 };
      if (_themeCtx) {
        try {
          _themeCtx.clearRect(0, 0, 1, 1);
          _themeCtx.fillStyle = '#010203';
          _themeCtx.fillStyle = raw;
          _themeCtx.fillRect(0, 0, 1, 1);
          const d = _themeCtx.getImageData(0, 0, 1, 1).data;
          return { r: d[0], g: d[1], b: d[2], a: d[3] / 255 };
        } catch (_e) {
          // fallback below
        }
      }
      const m = raw.match(/rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:[\s,/]+([\d.]+))?/i);
      if (m) {
        return { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] !== undefined ? Number(m[4]) : 1 };
      }
      return null;
    }

    function syncThemeFromHost() {
      let isDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
      const rootStyle = getComputedStyle(document.documentElement);
      const bodyStyle = document.body ? getComputedStyle(document.body) : null;
      const hostBgVar = rootStyle.getPropertyValue('--background').trim();
      const hostFgVar = rootStyle.getPropertyValue('--foreground').trim();
      const bg = _colorToRgba(hostBgVar || (bodyStyle && bodyStyle.backgroundColor));
      const fg = _colorToRgba(hostFgVar || (bodyStyle && bodyStyle.color));
      if (bg && bg.a > 0.1) {
        const bgLum = (0.299 * bg.r + 0.587 * bg.g + 0.114 * bg.b) / 255;
        isDark = bgLum < 0.5;
      } else if (fg && fg.a > 0.1) {
        const fgLum = (0.299 * fg.r + 0.587 * fg.g + 0.114 * fg.b) / 255;
        isDark = fgLum > 0.5;
      }
      document.documentElement.setAttribute('data-theme', isDark ? 'dark' : 'light');
    }
    syncThemeFromHost();
    document.addEventListener('DOMContentLoaded', syncThemeFromHost);
    setTimeout(syncThemeFromHost, 50);
    setTimeout(syncThemeFromHost, 250);
    window.addEventListener('message', ev => {
      if (ev.data && ev.data.type === 'theme-change') setTimeout(syncThemeFromHost, 20);
    });
    if (typeof MutationObserver !== 'undefined') {
      new MutationObserver(syncThemeFromHost).observe(document.documentElement, {
        attributes: true,
        attributeFilter: ['style', 'class'],
      });
    }
    if (window.matchMedia) {
      window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', syncThemeFromHost);
    }

    function esc(s) {
      return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }
    function fmtTok(n) {
      n = Number(n || 0);
      if (n >= 1e6) return (n / 1e6).toFixed(2) + 'M';
      if (n >= 1e3) return (n / 1e3).toFixed(1) + 'k';
      return String(Math.round(n));
    }
    function fmtSpend(v, digits = 2, suffix = '') {
      if (v === null || v === undefined || Number.isNaN(Number(v))) return '-';
      const n = Number(v);
      if (Math.abs(n) <= 1e-5) return (0).toFixed(digits) + '%' + suffix;
      return `-${Math.abs(n).toFixed(digits)}%${suffix}`;
    }
    function fmtNegDelta(v) {
      const n = Number(v || 0);
      const abs = Math.abs(n);
      if (abs < 0.0005) return '';
      const digits = abs < 0.01 ? 3 : 2;
      return n > 0 ? ` (-${abs.toFixed(digits)}%)` : ` (+${abs.toFixed(digits)}%)`;
    }
    function fmtSpendStr(str) {
      const s = String(str ?? '').trim();
      if (!s || !s.includes('%')) return s || '-';
      const m = s.match(/^([+-]?[\d.]+)%(.*)$/);
      if (!m) return s;
      const n = Number(m[1]);
      if (Number.isNaN(n) || Math.abs(n) <= 1e-5) return s;
      return `-${Math.abs(n).toFixed(4)}%${m[2]}`;
    }
    function fmtDuration(mins) {
      mins = Number(mins || 0);
      if (mins >= 60) {
        const h = Math.floor(mins / 60);
        const m = mins % 60;
        return m > 0 ? `${h}h${m}m` : `${h}h`;
      }
      return `${mins}m`;
    }
    function fmtGapSec(sec) {
      const mins = Math.max(1, Math.round(Number(sec || 0) / 60));
      return fmtDuration(mins);
    }

    function localizePoolLabel(key, rawLabel) {
      const isZh = effLang() === 'zh-CN';
      const zhMap = {
        gemini_5h: 'Gemini 5小时',
        gemini_weekly: 'Gemini 这周',
        gemini_argon_5h: 'Argon 5小时',
        gemini_argon_weekly: 'Argon 这周',
        claude_gpt_5h: 'Claude/GPT 5小时',
        claude_gpt_weekly: 'Claude/GPT 这周',
      };
      const enMap = {
        gemini_5h: 'Gemini 5h',
        gemini_weekly: 'Gemini Weekly',
        gemini_argon_5h: 'Argon 5h',
        gemini_argon_weekly: 'Argon Weekly',
        claude_gpt_5h: 'Claude/GPT 5h',
        claude_gpt_weekly: 'Claude/GPT Weekly',
      };
      return (isZh ? zhMap[key] : enMap[key]) || rawLabel || key;
    }

    function localizeChangeTag(r) {
      const t = T();
      if (r.kind === 'excursion') return t.tagExcursion;
      if (r.kind === 'rpc_gap') return t.tagRpcGap(fmtGapSec(r.gapSec));
      if (r.kind === 'offline') return t.tagSleep(fmtGapSec(r.gapSec));
      if (r.kind === 'reset') return t.tagReset;
      if (r.kind === 'idle') {
        return r.idleSec !== null && r.idleSec !== undefined
          ? t.tagExtIdle(fmtGapSec(r.idleSec))
          : t.tagExt;
      }
      const act = Number(r.localActive || 0);
      if (act > 0 || (r.idleSec !== null && r.idleSec !== undefined && Number(r.idleSec) <= 65)) {
        return t.tagActive;
      }
      if (r.idleSec !== null && r.idleSec !== undefined) {
        return t.tagJustNow(Math.round(Number(r.idleSec)));
      }
      return t.tagActive;
    }

    function localizeObsStr(str) {
      const t = T();
      const s = String(str ?? '').trim();
      if (s === '仅Token') return t.obsTokOnly;
      if (s === '跨休眠') return t.obsSleep;
      if (s === '水位回退') return t.obsRollback;
      return fmtSpendStr(s);
    }

    function detectPoolPresence(d) {
      const pools = (d && d.live && d.live.pools) || {};
      const series = (d && d.monitor && d.monitor.series) || [];
      const recWk = (d && d.reconciliation && d.reconciliation.week) || {};
      const cgRec = recWk.claude_gpt || {};
      const hasG5 = Boolean(pools.gemini_5h) || series.some(p => Number(p.g5 || 0) > 1e-4 || Number(p.dg5 || 0) > 1e-4 || p.resetG5);
      const hasCg = Boolean(pools.claude_gpt_weekly || pools.claude_gpt_5h)
        || Number(cgRec.poolTotal || 0) > 1e-4
        || Number(cgRec.localEst || 0) > 1e-4
        || series.some(p => Number(p.cw || 0) > 1e-4 || Number(p.dcw || 0) > 1e-4 || p.resetCw);
      return { hasG5, hasCg };
    }

    function localizeTurnStatus(st) {
      if (effLang() === 'zh-CN') return st;
      return String(st || 'OK')
        .replace('正常', 'OK')
        .replace('跨休眠剔除', 'Sleep skipped')
        .replace('假重置已剔除', 'Rollback skipped')
        .replace('跨周重置', 'Cycle reset')
        .replace('转录补录', 'Transcript sync')
        .replace('并发重叠', 'Overlapping')
        .replace('含并发/脉冲', 'Concurrent/Spike')
        .replace('含压缩', 'Compacted')
        .replace(/含Pro规划\((\d+)步\)/g, 'Pro plan ($1 steps)')
        .replace(/混合\((\d+)模型\)/g, 'Mixed ($1 models)')
        .replace(/子代理波次\((\d+)\)/g, 'Subagent wave ($1)');
    }

    async function postApi(path, body = {}) {
      const headers = { 'Content-Type': 'application/json' };
      if (uiToken) headers['x-sidecar-token'] = uiToken;
      const res = await fetch(path, { method: 'POST', headers, body: JSON.stringify(body) });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      if (!json || typeof json !== 'object') throw new Error('invalid_json');
      if (path !== '/api/action' && json.ok === false) throw new Error(json.error || 'request_failed');
      return json;
    }

    function renderBurstsFeed(d) {
      const t = T();
      const m = d.monitor || {};
      const bursts = overviewBurstWindow === '7d'
        ? (m.externalBursts7d || m.externalBursts || [])
        : (m.externalBursts24h || m.externalBursts || []);
      const winLbl = overviewBurstWindow === '7d' ? t.win7d : t.win24h;
      const sumGw = bursts.reduce((s, b) => s + Number(b.gwDelta || 0), 0);
      const sumCw = bursts.reduce((s, b) => s + Number(b.cwDelta || 0), 0);
      const summaryParts = [];
      if (sumGw >= 0.005) summaryParts.push(`Gemini -${sumGw.toFixed(2)}%`);
      if (sumCw >= 0.005) summaryParts.push(`C/G -${sumCw.toFixed(2)}%`);
      const metaEl = document.getElementById('burstsMetaSub');
      if (metaEl) {
        metaEl.textContent = bursts.length ? t.burstsMeta(winLbl, bursts.length, summaryParts.join(' · ')) : '';
      }
      const feedEl = document.getElementById('burstsFeed');
      feedEl.classList.toggle('scrollable', bursts.length > 6);
      feedEl.scrollTop = 0;
      feedEl.innerHTML = bursts.length ? bursts.map(b => {
        const isOff = b.kind === 'offline';
        let kindPill = `<span class="pill ext">${esc(t.pillIdle)}</span>`;
        if (isOff) {
          kindPill = `<span class="pill off">${esc(t.pillSleep)}</span>`;
        } else if (b.hasConcurrent && !b.hasIdleOnline) {
          kindPill = `<span class="pill warn">${esc(t.pillConc)}</span>`;
        } else if (b.hasConcurrent && b.hasIdleOnline) {
          kindPill = `<span class="pill ext">${esc(t.pillMixedConc)}</span>`;
        }
        const poolPill = b.pool === 'claude_gpt'
          ? '<span class="pill warn">Claude/GPT</span>'
          : (b.pool === 'both' ? `<span class="pill danger">${esc(t.pillDual)}</span>` : '<span class="pill local">Gemini</span>');
        const valParts = [];
        if (b.gwDelta > 0) valParts.push(`-${b.gwDelta.toFixed(2)}% (${t.weeklyUnit})`);
        else if (b.g5Delta > 0) valParts.push(`-${b.g5Delta.toFixed(2)}% (${t.fiveHUnit})`);
        if (b.cwDelta > 0) valParts.push(`C/G -${b.cwDelta.toFixed(2)}%`);
        const sShort = b.startIso.slice(5, 16);
        const eShort = b.endIso.slice(5, 16);
        let tRange = sShort;
        if (sShort !== eShort) {
          tRange = isOff ? `${sShort} → ${eShort}` : `${sShort}–${b.endIso.slice(11, 16)}`;
        }
        return `
          <div class="burst-item">
            <div class="burst-main">
              <div class="burst-time">
                <span>${esc(tRange)}</span>
                ${kindPill}
                ${poolPill}
              </div>
              <div class="burst-sub">
                <span>${esc(t.durApprox(fmtDuration(b.durationMin)))}</span>
                ${b.g5Delta > 0 && b.gwDelta > 0 ? `<span>${esc(t.sub5hPool(`-${b.g5Delta.toFixed(2)}%`))}</span>` : ''}
                ${b.hasConcurrent && b.concurrentGwDelta > 0.01 ? `<span>${esc(t.subConc(`-${b.concurrentGwDelta.toFixed(2)}%`))}</span>` : ''}
              </div>
            </div>
            <div class="burst-val" style="color:${isOff ? 'var(--um-off)' : 'var(--um-ext)'}">
              ${esc(valParts.join(' · ') || '-')}
            </div>
          </div>
        `;
      }).join('') : `<div class="card empty">${esc(t.noExtBursts)}</div>`;
    }

    function renderOverview(d) {
      const t = T();
      const live = d.live || {};
      const pools = live.pools || {};
      const poolOrder = live.poolOrder || Object.keys(pools);
      const isOnline = Boolean(live.source && live.source !== 'offline');
      document.getElementById('liveDot').className = 'brand-dot' + (isOnline ? '' : ' offline');
      const liveTagEl = document.getElementById('liveSourceTag');
      liveTagEl.textContent = isOnline ? t.liveOnline : t.liveOffline;
      liveTagEl.title = isOnline ? `${live.source} · ${live.ms}ms` : t.liveOfflineTip;

      const hb = document.getElementById('hookBadge');
      hb.textContent = d.hookEnabled ? t.hookOn : t.hookOff;
      hb.className = 'pill ' + (d.hookEnabled ? 'ok' : 'danger');

      const recWk = (d.reconciliation || {}).week || {};
      const gemRec = recWk.gemini || {};
      const cgRec = recWk.claude_gpt || {};
      const poolPresence = detectPoolPresence(d);

      const grid = document.getElementById('poolsGrid');
      if (live.billingMode === 'paygo' && !poolOrder.length) {
        grid.innerHTML = `<div class="card empty" style="grid-column:1 / -1;">${esc(t.paygoNotice)}</div>`;
      } else {
        const cards = [];
        for (const k of poolOrder) {
          const p = pools[k];
          if (!p) continue;
          const used = Math.max(0, Math.min(100, Number(p.used || 0)));
          const rem = (p.remaining !== undefined && p.remaining !== null)
            ? Math.max(0, Math.min(100, Number(p.remaining)))
            : Math.max(0, 100 - used);
          const sibWeeklyKey = k === 'gemini_5h'
            ? 'gemini_weekly'
            : (k === 'claude_gpt_5h' ? 'claude_gpt_weekly' : (k === 'gemini_argon_5h' ? 'gemini_argon_weekly' : null));
          const sibWeeklyRem = (sibWeeklyKey && pools[sibWeeklyKey])
            ? Math.max(0, Math.min(100, Number(pools[sibWeeklyKey].remaining ?? (100 - Number(pools[sibWeeklyKey].used || 0)))))
            : null;
          const isWeeklyCapped = sibWeeklyRem !== null && sibWeeklyRem < 1.0 && rem > sibWeeklyRem;

          let badge = `<span class="pill ok">${esc(t.healthy)}</span>`;
          let remColor = 'var(--um-fg)';
          let barColor = 'var(--um-ok)';
          if (p.disabled) {
            badge = `<span class="pill">${esc(t.disabled)}</span>`;
            remColor = 'var(--um-muted)';
            barColor = 'var(--um-muted)';
          } else if (rem <= 0.1) {
            badge = `<span class="pill danger">${esc(t.exhausted)}</span>`;
            remColor = 'var(--um-danger)';
            barColor = 'var(--um-danger)';
          } else if (rem < 1.0) {
            badge = `<span class="pill danger critical">${esc(t.critical)}</span>`;
            remColor = 'var(--um-danger)';
            barColor = 'var(--um-danger)';
          } else if (isWeeklyCapped) {
            badge = `<span class="pill warn">${esc(t.weeklyCapped)}</span>`;
            remColor = 'var(--um-warn)';
            barColor = 'var(--um-warn)';
          } else if (rem < 15) {
            badge = `<span class="pill danger">${esc(t.low)}</span>`;
            remColor = 'var(--um-danger)';
            barColor = 'var(--um-danger)';
          } else if (rem < 40) {
            badge = `<span class="pill warn">${esc(t.tight)}</span>`;
            remColor = 'var(--um-warn)';
            barColor = 'var(--um-warn)';
          }

          const sliverCls = (rem > 0 && rem < 1.5) ? ' visible-sliver' : '';
          const barHtml = `<div class="dual-seg${sliverCls}" style="width:${rem.toFixed(2)}%;background:${barColor}"></div>`;
          let splitHint = `<span>${esc(p.cadence === '5h' ? t.rolling5h : t.weeklyPool)}</span>`;
          const wkRec = k === 'gemini_weekly' ? gemRec : (k === 'claude_gpt_weekly' ? cgRec : null);
          if (wkRec) {
            const isPartialPool = k === 'claude_gpt_weekly'
              ? Boolean(recWk.claudeGptCoveragePartial !== undefined ? recWk.claudeGptCoveragePartial : recWk.coveragePartial)
              : Boolean(recWk.coveragePartial);
            const useMonTot = Number(wkRec.pendingPreReservation || 0) > 0.05 || isPartialPool;
            const baseTot = useMonTot ? Number(wkRec.poolTotal || 0) : used;
            const loc = Math.min(baseTot, Number(wkRec.localEst || 0));
            const ext = Math.max(0, baseTot - loc);
            splitHint = `<span>${esc(t.poolSplitHint(fmtSpend(loc, 1), fmtSpend(ext, 1)))}</span>`;
          }
          const resetTxt = (p.resetShort && p.resetShort !== '-')
            ? `${p.resetShort} ${t.resetWord}`
            : t.poolIdle;

          cards.push(`
            <div class="card pool-card">
              <div class="pool-top">
                <span class="pool-name" title="${esc(p.bucketId || k)}">${esc(localizePoolLabel(k, p.label))}</span>
                ${badge}
              </div>
              <div class="pool-hero">
                <span class="pool-pct" style="color:${remColor}">${rem.toFixed(3)}%</span>
                <span class="pool-rem">${esc(t.usedWord)} ${used.toFixed(3)}%</span>
              </div>
              <div class="dual-bar">${barHtml}</div>
              <div class="pool-foot">
                ${splitHint}
                <span>${esc(resetTxt)}</span>
              </div>
            </div>
          `);
        }
        grid.innerHTML = cards.length ? cards.join('') : `<div class="empty" style="grid-column:1 / -1;">${esc(t.noLivePools)}</div>`;
      }

      document.getElementById('weekSinceTag').textContent =
        recWk.geminiSince ? t.weekSince(recWk.geminiSince.slice(5, 16)) : '';

      const renderRecBlock = (title, rec, liveUsedFallback, hasFb, isPartial, cycleSince) => {
        const pendingPreres = Number(rec.pendingPreReservation || 0);
        const useMonSpan = (pendingPreres > 0.05) || Boolean(isPartial);
        const tot = useMonSpan
          ? Number(rec.poolTotal || 0)
          : Math.max(Number(rec.poolTotal || 0), Number(liveUsedFallback || 0));
        const remBase = (isPartial && liveUsedFallback !== undefined && liveUsedFallback !== null)
          ? Number(liveUsedFallback)
          : tot;
        const rem = Math.max(0, 100 - remBase);
        const loc = Number(rec.localEst || 0);
        const off = Number(rec.monOffline || 0);
        const extTotal = Math.max(0, tot - loc);
        const extOff = Math.min(extTotal, off);
        const extOn = Math.max(0, extTotal - extOff);
        const denom = Math.max(tot, loc + extTotal, 1e-6);
        const wLoc = Math.min(100, (loc / denom) * 100);
        const wExtOn = Math.min(100 - wLoc, (extOn / denom) * 100);
        const wExtOff = Math.min(100 - wLoc - wExtOn, (extOff / denom) * 100);
        const locPct = tot > 1e-5 ? Math.min(100, (loc / tot) * 100) : 0;
        const extPct = tot > 1e-5 ? Math.max(0, 100 - locPct) : 0;
        const sinceBadge = cycleSince
          ? ` <span style="color:var(--um-muted);font-weight:400;font-size:10.5px;">${esc(t.cycleShort(cycleSince.slice(5, 16)))}</span>`
          : '';
        const locTitle = (tot > 1e-4 && loc > tot + 0.5) ? ` title="${esc(t.recCapNote(fmtSpend(loc, 2)))}"` : '';

        return `
          <div class="rec-block">
            <div class="rec-head">
              <span class="rec-title">${esc(title)}${sinceBadge} · ${esc(t.remWord)} ${rem.toFixed(1)}% <span style="color:var(--um-muted);font-weight:500">(${esc(t.totUsedWord)} ${fmtSpend(tot, 1)})</span></span>
              <div class="rec-split">
                <span class="pill local">${esc(t.myShare(locPct.toFixed(0)))}</span>
                <span class="pill ext">${esc(t.extShare(extPct.toFixed(0)))}</span>
              </div>
            </div>
            <div class="rec-bar">
              <div class="dual-seg" style="width:${wLoc.toFixed(2)}%;background:var(--um-local)"></div>
              <div class="dual-seg" style="width:${wExtOn.toFixed(2)}%;background:var(--um-ext)"></div>
              <div class="dual-seg" style="width:${wExtOff.toFixed(2)}%;background:var(--um-off)"></div>
            </div>
            <div class="rec-chips">
              <span class="chip-item"${locTitle}><i class="swatch" style="background:var(--um-local)"></i>${esc(t.chipMine)} ${fmtSpend(loc, 2, hasFb ? '*' : '')}</span>
              <span class="chip-item"><i class="swatch" style="background:var(--um-ext)"></i>${esc(t.chipExtOn)} ${fmtSpend(extOn, 2)}</span>
              <span class="chip-item"><i class="swatch" style="background:var(--um-off)"></i>${esc(t.chipExtOff)} ${fmtSpend(extOff, 2)}</span>
            </div>
          </div>
        `;
      };

      const liveOv = d.liveOverlay || {};
      const liveEstTot = Number(liveOv.estGw || 0) + Number(liveOv.estCw || 0);
      const recNotes = [t.recNote];
      if (recWk.coveragePartial && recWk.coverageSinceIso) {
        recNotes.push(t.covPartialNote(recWk.coverageSinceIso.slice(5, 16)));
      }
      if (liveEstTot >= 0.001) {
        recNotes.push(t.liveOverlayNote(liveOv.turns || liveOv.activeHooks || 0, liveEstTot.toFixed(2)));
      } else if (Number(liveOv.activeHooks || 0) > 0 && Number(liveOv.uncalibratedTok || 0) > 0) {
        recNotes.push(t.uncalOverlayNote(fmtTok(liveOv.uncalibratedTok)));
      } else if (Number(liveOv.uncalibratedTok || 0) > 1000000) {
        recNotes.push(t.uncalOverlayNote(fmtTok(liveOv.uncalibratedTok)));
      }
      if (Number(gemRec.tokenCorrectedGw || 0) > 0.01) {
        recNotes.push(t.tokenCorrNote(Number(gemRec.tokenCorrectedGw).toFixed(2)));
      }
      if (Number(gemRec.pendingPreReservation || 0) > 0.05) {
        recNotes.push(t.pendingPreresNote(Number(gemRec.pendingPreReservation).toFixed(2)));
      }
      const cgPartial = Boolean(
        recWk.claudeGptCoveragePartial !== undefined ? recWk.claudeGptCoveragePartial : recWk.coveragePartial
      );
      const cgSinceHint = (recWk.claudeGptSince && recWk.claudeGptSince !== recWk.geminiSince)
        ? recWk.claudeGptSince : '';
      const cgBlockHtml = poolPresence.hasCg
        ? renderRecBlock(t.cgWeekTitle, cgRec, (pools.claude_gpt_weekly || {}).used, false, cgPartial, cgSinceHint)
        : '';
      document.getElementById('reconcileCard').innerHTML =
        renderRecBlock(t.gemWeekTitle, gemRec, (pools.gemini_weekly || {}).used, recWk.hasFallbackEst, recWk.coveragePartial, '') +
        cgBlockHtml +
        `<div class="rec-note">${esc(recNotes.join(' · '))}</div>`;

      renderBurstsFeed(d);

      const recTodayObj = (d.reconciliation || {}).today || {};
      const recTodayGem = recTodayObj.gemini || {};
      const recTodayCg = recTodayObj.claude_gpt || {};
      const pToday = (d.periods && d.periods.today) || { turns: 0, steps: 0, inTok: 0, crTok: 0, outTok: 0, localEst: 0, localEstCg: 0, span: 0 };
      const pWeek = (d.periods && d.periods.week) || { turns: 0, steps: 0, inTok: 0, crTok: 0, outTok: 0, localEst: 0, localEstCg: 0, span: 0 };
      const rows = [
        { name: t.rowToday, s: pToday, r: recTodayGem, hasFb: Boolean(recTodayObj.hasFallbackEst || pToday.hasFallbackEst), isCg: false },
        { name: t.rowWeek, s: pWeek, r: gemRec, hasFb: Boolean(recWk.hasFallbackEst || pWeek.hasFallbackEst), isCg: false },
      ];
      if (Number(recTodayCg.localEst || 0) > 1e-4 || Number(recTodayCg.poolTotal || 0) > 1e-4 || Number(pToday.localEstCg || 0) > 1e-4) {
        rows.push({ name: t.rowTodayCg, s: null, r: recTodayCg, hasFb: false, isCg: true, fallbackLoc: Number(pToday.localEstCg || 0) });
      }
      if (Number(cgRec.localEst || 0) > 1e-4 || Number(cgRec.poolTotal || 0) > 1e-4 || Number(pWeek.localEstCg || 0) > 1e-4) {
        rows.push({ name: t.rowWeekCg, s: null, r: cgRec, hasFb: false, isCg: true, fallbackLoc: Number(pWeek.localEstCg || 0) });
      }
      document.getElementById('periodBody').innerHTML = rows.map(row => {
        const s = row.s;
        const r = row.r || {};
        const tok = s && (s.inTok + s.crTok + s.outTok) > 0
          ? `${fmtTok(s.inTok)}/${fmtTok(s.crTok)}/${fmtTok(s.outTok)}` : '-';
        const tsTxt = s ? `${s.turns}/${s.steps}` : '-';
        const hasRec = r.localEst !== undefined && r.localEst !== null;
        const mineVal = hasRec ? Number(r.localEst || 0) : (s ? Number(s.localEst || 0) : Number(row.fallbackLoc || 0));
        const ext = Number(r.externalTotal || 0);
        const tot = Number(r.poolTotal !== undefined && r.poolTotal !== null ? r.poolTotal : (s ? s.span || 0 : 0));
        return `
          <tr>
            <td><strong>${esc(row.name)}</strong></td>
            <td class="num">${esc(tsTxt)}</td>
            <td class="num">${esc(tok)}</td>
            <td class="num">${fmtSpend(mineVal, 4, row.hasFb ? '*' : '')}</td>
            <td class="num" style="color:${ext > 0.05 ? 'var(--um-ext)' : 'inherit'}">${fmtSpend(ext, 2)}</td>
            <td class="num">${fmtSpend(tot, 2)}</td>
          </tr>
        `;
      }).join('');
    }

    function niceMax(val) {
      if (val <= 5) return 5;
      if (val <= 10) return 10;
      if (val <= 20) return 20;
      if (val <= 25) return 25;
      if (val <= 40) return 40;
      if (val <= 50) return 50;
      if (val <= 75) return 75;
      if (val <= 100) return 100;
      return Math.ceil(val / 25) * 25;
    }

    function renderLineChart(series) {
      const t = T();
      const host = document.getElementById('lineChartHost');
      const tip = document.getElementById('lineTooltip');
      Array.from(host.querySelectorAll('svg, .empty')).forEach(el => el.remove());

      if (!series || series.length < 2) {
        const empty = document.createElement('div');
        empty.className = 'empty';
        empty.textContent = t.noLineData;
        host.appendChild(empty);
        tip.classList.remove('show');
        return;
      }

      const pres = detectPoolPresence(latestData);
      const showGem = linePoolMode === 'gemini' || linePoolMode === 'both';
      const showG5 = showGem && pres.hasG5;
      const showCg = linePoolMode === 'cg' || (linePoolMode === 'both' && pres.hasCg);
      const hasExc = series.some(p => Boolean(p.excursion));
      const hasRpcGap = series.some(p => Boolean(p.rpcGap));

      const legItems = [];
      if (showGem) {
        legItems.push(`<span class="leg-item"><i class="leg-dot" style="background:var(--um-local)"></i>${esc(t.gemWeekTitle)}</span>`);
        if (showG5) {
          legItems.push(`<span class="leg-item"><i class="leg-dot" style="background:var(--um-g5)"></i>${esc(localizePoolLabel('gemini_5h', 'Gemini 5h'))}</span>`);
        }
      }
      if (showCg) {
        legItems.push(`<span class="leg-item"><i class="leg-dot" style="background:var(--um-cg)"></i>${esc(t.cgWeekTitle)}</span>`);
      }
      legItems.push(`<span class="leg-item"><i class="leg-dot" style="background:var(--um-muted);opacity:0.45"></i>${esc(t.pillIdle)}</span>`);
      legItems.push(`<span class="leg-item"><i class="leg-dot" style="background:var(--um-off);opacity:0.55"></i>${esc(t.chartSleep)}</span>`);
      if (hasExc) {
        legItems.push(`<span class="leg-item"><i class="leg-dot" style="background:var(--um-warn);opacity:0.75"></i>${esc(t.chartExcursion)}</span>`);
      }
      if (hasRpcGap) {
        legItems.push(`<span class="leg-item"><i class="leg-dot" style="background:var(--um-muted);opacity:0.7"></i>${esc(t.chartRpcGap)}</span>`);
      }
      document.getElementById('lineLegend').innerHTML = legItems.join('');

      const W = Math.max(300, Math.floor(host.clientWidth || 440));
      const H = 215;
      const padL = 38, padR = 10, padT = 12, padB = 24;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;

      const remOf = v => Math.max(0, Math.min(100, 100 - Number(v || 0)));
      series = series.map(p => Object.assign({}, p, {
        gw: remOf(p.gw),
        g5: remOf(p.g5),
        cw: remOf(p.cw),
        rawGw: remOf(p.rawGw),
        rawG5: remOf(p.rawG5),
        rawCw: remOf(p.rawCw)
      }));
      const tMin = series[0].ts;
      const tMax = Math.max(tMin + 60, series[series.length - 1].ts);
      let minRem = 100;
      for (const p of series) {
        if (!showRawNoise && p.excursion) continue;
        if (showGem) {
          minRem = Math.min(minRem, p.gw, showG5 ? p.g5 : 100, showRawNoise ? Math.min(p.rawGw, showG5 ? p.rawG5 : 100) : 100);
        }
        if (showCg) minRem = Math.min(minRem, p.cw, showRawNoise ? p.rawCw : 100);
      }
      const yMin = minRem >= 50 ? Math.max(0, Math.floor((minRem - 5) / 10) * 10) : 0;
      const yMax = 100;
      const ySpan = Math.max(10, yMax - yMin);
      const xOf = ts => padL + ((ts - tMin) / (tMax - tMin)) * plotW;
      const yOf = v => padT + plotH - (Math.max(0, Math.min(ySpan, v - yMin)) / ySpan) * plotH;

      let bandsSvg = '';
      let bStart = null;
      let excStart = null;
      const flushIdle = endTs => {
        if (bStart !== null) {
          const x1 = xOf(bStart), x2 = xOf(endTs);
          if (x2 > x1) bandsSvg += `<rect x="${x1.toFixed(1)}" y="${padT}" width="${(x2 - x1).toFixed(1)}" height="${plotH}" fill="var(--um-idle-band)" />`;
          bStart = null;
        }
      };
      const flushExc = endTs => {
        if (excStart !== null) {
          const x1 = xOf(excStart), x2 = xOf(endTs);
          const ew = Math.max(2, x2 - x1);
          bandsSvg += `<rect x="${x1.toFixed(1)}" y="${padT}" width="${ew.toFixed(1)}" height="${plotH}" fill="url(#excHatch)" />`;
          if (ew > 42) {
            bandsSvg += `<text x="${(x1 + ew / 2).toFixed(1)}" y="${(padT + 13).toFixed(1)}" text-anchor="middle" font-size="9" fill="var(--um-warn)" opacity="0.95">${esc(t.chartExcursion)}</text>`;
          }
          excStart = null;
        }
      };
      for (let i = 0; i < series.length; i++) {
        const p = series[i];
        if (p.excursion) {
          flushIdle(p.ts);
          if (excStart === null) excStart = p.ts;
          continue;
        }
        if (excStart !== null) {
          flushExc(p.ts);
        }
        if (i > 0 && p.rpcGap) {
          const gapStartTs = p.gapBeforeSec > 0 ? Math.max(series[i - 1].ts, p.ts - p.gapBeforeSec) : series[i - 1].ts;
          flushIdle(gapStartTs);
          const gx1 = xOf(gapStartTs), gx2 = xOf(p.ts);
          const gw = Math.max(2, gx2 - gx1);
          bandsSvg += `<rect x="${gx1.toFixed(1)}" y="${padT}" width="${gw.toFixed(1)}" height="${plotH}" fill="var(--um-idle-band)" stroke="var(--um-muted)" stroke-width="0.6" stroke-dasharray="2,2" opacity="0.7" />`;
          if (gw > 36) {
            bandsSvg += `<text x="${(gx1 + gw / 2).toFixed(1)}" y="${(padT + 13).toFixed(1)}" text-anchor="middle" font-size="9" fill="var(--um-muted)" opacity="0.9">${esc(t.chartRpcGap)}</text>`;
          }
          if (p.idle) bStart = p.ts;
          continue;
        }
        if (i > 0 && p.offlineGap) {
          const sleepStartTs = p.gapBeforeSec > 0 ? Math.max(series[i - 1].ts, p.ts - p.gapBeforeSec) : series[i - 1].ts;
          flushIdle(sleepStartTs);
          const gx1 = xOf(sleepStartTs), gx2 = xOf(p.ts);
          const gw = Math.max(2, gx2 - gx1);
          bandsSvg += `<rect x="${gx1.toFixed(1)}" y="${padT}" width="${gw.toFixed(1)}" height="${plotH}" fill="url(#sleepHatch)" />`;
          if (gw > 28) {
            bandsSvg += `<text x="${(gx1 + gw / 2).toFixed(1)}" y="${(padT + 13).toFixed(1)}" text-anchor="middle" font-size="9" fill="var(--um-off)" opacity="0.9">${esc(t.chartSleep)}</text>`;
          }
          if (p.idle) bStart = p.ts;
          continue;
        }
        if (p.idle && bStart === null) bStart = p.ts;
        if (!p.idle && bStart !== null) flushIdle(p.ts);
      }
      if (excStart !== null) flushExc(series[series.length - 1].ts);
      if (bStart !== null) flushIdle(series[series.length - 1].ts);

      let resetsSvg = '';
      for (let i = 1; i < series.length; i++) {
        const p = series[i];
        if (p.resetGw || p.resetCw) {
          const rx = xOf(p.ts).toFixed(1);
          resetsSvg += `<line x1="${rx}" y1="${padT}" x2="${rx}" y2="${padT + plotH}" stroke="var(--um-danger)" stroke-width="1" stroke-dasharray="3,3" opacity="0.65" />`;
        }
      }

      function buildPaths(key, resetFlagKey, withArea, isRaw = false) {
        let lineD = '';
        let bridgeD = '';
        let areaD = '';
        let segPts = [];
        const flushSeg = () => {
          if (segPts.length === 0) return;
          lineD += segPts.map((pt, idx) => `${idx === 0 ? 'M' : 'L'}${pt[0].toFixed(1)},${pt[1].toFixed(1)}`).join(' ') + ' ';
          if (withArea && segPts.length >= 2) {
            const baseY = (padT + plotH).toFixed(1);
            areaD += `M${segPts[0][0].toFixed(1)},${baseY} ` +
              segPts.map(pt => `L${pt[0].toFixed(1)},${pt[1].toFixed(1)}`).join(' ') +
              ` L${segPts[segPts.length - 1][0].toFixed(1)},${baseY} Z `;
          }
        };
        let lastNormalPt = null;
        for (let i = 0; i < series.length; i++) {
          const p = series[i];
          const x = xOf(p.ts);
          const y = yOf(p[key]);
          if (!isRaw && p.excursion) {
            if (segPts.length > 0) {
              lastNormalPt = segPts[segPts.length - 1];
              flushSeg();
              segPts = [];
            }
            continue;
          }
          if (!isRaw && lastNormalPt !== null) {
            bridgeD += `M${lastNormalPt[0].toFixed(1)},${lastNormalPt[1].toFixed(1)} L${x.toFixed(1)},${y.toFixed(1)} `;
            lastNormalPt = null;
            segPts = [[x, y]];
            continue;
          }
          const breakGap = i > 0 && Boolean(p.offlineGap || p.rpcGap || p.excursionRecovery);
          const breakRst = i > 0 && resetFlagKey && p[resetFlagKey];
          if (breakGap || breakRst) {
            const hadSeg = segPts.length > 0;
            flushSeg();
            if (breakGap && hadSeg && (isRaw || !series[i - 1].excursion)) {
              const px = xOf(series[i - 1].ts), py = yOf(series[i - 1][key]);
              bridgeD += `M${px.toFixed(1)},${py.toFixed(1)} L${x.toFixed(1)},${y.toFixed(1)} `;
            }
            segPts = [[x, y]];
          } else {
            segPts.push([x, y]);
          }
        }
        flushSeg();
        return { lineD, bridgeD, areaD };
      }

      const yGrid = [0, 0.25, 0.5, 0.75, 1].map(f => {
        const v = yMin + ySpan * f;
        const y = yOf(v);
        return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="var(--um-grid-line)" stroke-dasharray="${f === 0 ? '' : '2,3'}" />
                <text x="${padL - 5}" y="${(y + 3).toFixed(1)}" text-anchor="end" font-size="9.5" font-family="var(--um-mono)" fill="var(--um-muted)">${Math.round(v)}%</text>`;
      }).join('');

      const tMid = (tMin + tMax) / 2;
      let midIdx = 0;
      let midDist = Infinity;
      for (let i = 0; i < series.length; i++) {
        const dMid = Math.abs(series[i].ts - tMid);
        if (dMid < midDist) { midDist = dMid; midIdx = i; }
      }
      const xSpecs = [
        { p: series[0], anchor: 'start', force: true },
        { p: series[midIdx], anchor: 'middle', force: false },
        { p: series[series.length - 1], anchor: 'end', force: true },
      ];
      const xStartPx = xOf(series[0].ts);
      const xEndPx = xOf(series[series.length - 1].ts);
      const xLabels = xSpecs.map(spec => {
        const x = xOf(spec.p.ts);
        if (!spec.force && (x - xStartPx < 42 || xEndPx - x < 42)) return '';
        const lbl = currentWindow === '7d' ? spec.p.iso.slice(5, 10) : spec.p.iso.slice(11, 16);
        return `<text x="${x.toFixed(1)}" y="${H - 6}" text-anchor="${spec.anchor}" font-size="9.5" font-family="var(--um-mono)" fill="var(--um-muted)">${esc(lbl)}</text>`;
      }).join('');

      let pathsSvg = '';
      if (showRawNoise) {
        if (showGem) {
          const rgw = buildPaths('rawGw', null, false, true);
          pathsSvg += `<path d="${rgw.lineD}" fill="none" stroke="var(--um-local)" stroke-width="1" stroke-dasharray="2,2" opacity="0.40" />`;
        }
        if (showCg) {
          const rcw = buildPaths('rawCw', null, false, true);
          pathsSvg += `<path d="${rcw.lineD}" fill="none" stroke="var(--um-cg)" stroke-width="1" stroke-dasharray="2,2" opacity="0.40" />`;
        }
      }
      if (showCg) {
        const cwP = buildPaths('cw', 'resetCw', !showGem);
        if (cwP.areaD) pathsSvg += `<path d="${cwP.areaD}" fill="url(#gradCg)" />`;
        if (cwP.bridgeD) pathsSvg += `<path d="${cwP.bridgeD}" fill="none" stroke="var(--um-cg)" stroke-width="1.2" stroke-dasharray="2,4" opacity="0.55" />`;
        pathsSvg += `<path d="${cwP.lineD}" fill="none" stroke="var(--um-cg)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />`;
      }
      if (showGem) {
        const gwP = buildPaths('gw', 'resetGw', true);
        if (gwP.areaD) pathsSvg += `<path d="${gwP.areaD}" fill="url(#gradGem)" />`;
        if (showG5) {
          const g5P = buildPaths('g5', 'resetG5', false);
          if (g5P.bridgeD) pathsSvg += `<path d="${g5P.bridgeD}" fill="none" stroke="var(--um-g5)" stroke-width="1.1" stroke-dasharray="2,4" opacity="0.50" />`;
          pathsSvg += `<path d="${g5P.lineD}" fill="none" stroke="var(--um-g5)" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round" opacity="0.9" />`;
        }
        if (gwP.bridgeD) pathsSvg += `<path d="${gwP.bridgeD}" fill="none" stroke="var(--um-local)" stroke-width="1.3" stroke-dasharray="2,4" opacity="0.60" />`;
        pathsSvg += `<path d="${gwP.lineD}" fill="none" stroke="var(--um-local)" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" />`;
      }

      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
      svg.setAttribute('width', String(W));
      svg.setAttribute('height', String(H));
      svg.innerHTML = `
        <defs>
          <linearGradient id="gradGem" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="var(--um-local)" stop-opacity="0.22" />
            <stop offset="100%" stop-color="var(--um-local)" stop-opacity="0.01" />
          </linearGradient>
          <linearGradient id="gradCg" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="var(--um-cg)" stop-opacity="0.20" />
            <stop offset="100%" stop-color="var(--um-cg)" stop-opacity="0.01" />
          </linearGradient>
          <pattern id="sleepHatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="6" height="6" fill="var(--um-sleep-band)" />
            <line x1="0" y1="0" x2="0" y2="6" stroke="var(--um-off)" stroke-width="1" opacity="0.22" />
          </pattern>
          <pattern id="excHatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">
            <rect width="6" height="6" fill="var(--um-exc-band)" />
            <line x1="0" y1="0" x2="0" y2="6" stroke="var(--um-warn)" stroke-width="1" opacity="0.32" />
          </pattern>
        </defs>
        ${bandsSvg}
        ${yGrid}
        ${resetsSvg}
        ${pathsSvg}
        <line id="lineCross" x1="0" y1="${padT}" x2="0" y2="${padT + plotH}" stroke="var(--um-fg)" stroke-width="1" stroke-dasharray="2,2" opacity="0.5" visibility="hidden" />
        <circle id="dotGw" r="3.8" fill="var(--um-local)" stroke="var(--um-bg)" stroke-width="1.5" visibility="hidden" />
        <circle id="dotG5" r="3.2" fill="var(--um-g5)" stroke="var(--um-bg)" stroke-width="1.3" visibility="hidden" />
        <circle id="dotCw" r="3.6" fill="var(--um-cg)" stroke="var(--um-bg)" stroke-width="1.5" visibility="hidden" />
        ${xLabels}
      `;
      host.insertBefore(svg, tip);

      const cross = svg.getElementById('lineCross');
      const dGw = svg.getElementById('dotGw');
      const dG5 = svg.getElementById('dotG5');
      const dCw = svg.getElementById('dotCw');

      const handleMove = clientX => {
        const rect = svg.getBoundingClientRect();
        if (!rect || !rect.width) return;
        const relX = ((clientX - rect.left) / rect.width) * W;
        const ratio = Math.max(0, Math.min(1, (relX - padL) / plotW));
        const targetTs = tMin + ratio * (tMax - tMin);
        let best = series[0], bestDist = Infinity;
        for (const p of series) {
          const dist = Math.abs(p.ts - targetTs);
          if (dist < bestDist) { bestDist = dist; best = p; }
        }
        const cx = xOf(best.ts);
        cross.setAttribute('x1', cx.toFixed(1));
        cross.setAttribute('x2', cx.toFixed(1));
        cross.setAttribute('visibility', 'visible');

        if (showGem && !best.excursion) {
          dGw.setAttribute('cx', cx.toFixed(1)); dGw.setAttribute('cy', yOf(best.gw).toFixed(1)); dGw.setAttribute('visibility', 'visible');
          if (showG5) {
            dG5.setAttribute('cx', cx.toFixed(1)); dG5.setAttribute('cy', yOf(best.g5).toFixed(1)); dG5.setAttribute('visibility', 'visible');
          } else {
            dG5.setAttribute('visibility', 'hidden');
          }
        } else {
          dGw.setAttribute('visibility', 'hidden'); dG5.setAttribute('visibility', 'hidden');
        }
        if (showCg && !best.excursion) {
          dCw.setAttribute('cx', cx.toFixed(1)); dCw.setAttribute('cy', yOf(best.cw).toFixed(1)); dCw.setAttribute('visibility', 'visible');
        } else {
          dCw.setAttribute('visibility', 'hidden');
        }

        const st = best.excursion
          ? t.stExcursion
          : (best.rpcGap ? t.stRpcGap : (best.offlineGap ? t.stSleepWake : (best.idle ? t.stIdle : t.stActive)));
        const tipRows = (best.excursion && !showRawNoise)
          ? `<div class="tt-row"><span style="color:var(--um-warn)">${esc(t.chartExcursion)}</span><span>-</span></div>`
          : `
            ${showGem ? `<div class="tt-row"><span style="color:var(--um-local)">${esc(t.ttGemWk)}</span><span>${esc(t.remWord)} ${best.gw.toFixed(2)}%${esc(fmtNegDelta(best.dgw))}</span></div>` : ''}
            ${showG5 ? `<div class="tt-row"><span style="color:var(--um-g5)">${esc(t.ttGem5h)}</span><span>${esc(t.remWord)} ${best.g5.toFixed(2)}%${esc(fmtNegDelta(best.dg5))}</span></div>` : ''}
            ${showCg ? `<div class="tt-row"><span style="color:var(--um-cg)">${esc(t.ttCgWk)}</span><span>${esc(t.remWord)} ${best.cw.toFixed(2)}%${esc(fmtNegDelta(best.dcw))}</span></div>` : ''}
          `;
        tip.innerHTML = `
          <div class="tt-time"><span>${esc(best.iso.slice(5, 19))}</span><span style="color:var(--um-muted)">${esc(st)}</span></div>
          ${tipRows}
        `;
        tip.classList.add('show');
        const tipW = tip.offsetWidth || 180;
        const leftPx = (cx / W) * rect.width;
        const clamped = leftPx + 12 + tipW > rect.width ? Math.max(4, leftPx - tipW - 10) : Math.min(rect.width - tipW - 4, leftPx + 10);
        tip.style.left = `${clamped.toFixed(0)}px`;
        tip.style.top = '8px';
      };

      svg.addEventListener('mousemove', e => handleMove(e.clientX));
      svg.addEventListener('touchmove', e => {
        if (e.touches && e.touches[0]) handleMove(e.touches[0].clientX);
      }, { passive: true });
      svg.addEventListener('mouseleave', () => {
        cross.setAttribute('visibility', 'hidden');
        dGw.setAttribute('visibility', 'hidden');
        dG5.setAttribute('visibility', 'hidden');
        dCw.setAttribute('visibility', 'hidden');
        tip.classList.remove('show');
      });
    }

    function renderBarChart(buckets) {
      const t = T();
      const host = document.getElementById('barChartHost');
      const tip = document.getElementById('barTooltip');
      Array.from(host.querySelectorAll('svg, .empty')).forEach(el => el.remove());

      const isGw = barPoolMode === 'gw';
      document.getElementById('barTitle').textContent = currentWindow === '7d'
        ? (isGw ? t.barDayGem : t.barDayCg)
        : (isGw ? t.barHourGem : t.barHourCg);

      if (!buckets || !buckets.length) {
        const empty = document.createElement('div');
        empty.className = 'empty';
        empty.textContent = t.noBarData;
        host.appendChild(empty);
        tip.classList.remove('show');
        return;
      }

      const kLoc = isGw ? 'gwLocal' : 'cwLocal';
      const kOn = isGw ? 'gwExtOnline' : 'cwExtOnline';
      const kOff = isGw ? 'gwExtOffline' : 'cwExtOffline';
      const kTot = isGw ? 'gwTotal' : 'cwTotal';

      const W = Math.max(300, Math.floor(host.clientWidth || 440));
      const H = 175;
      const padL = 38, padR = 10, padT = 10, padB = 22;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;

      let maxTot = 1;
      for (const b of buckets) maxTot = Math.max(maxTot, Number(b[kTot] || 0));
      const yMax = niceMax(maxTot * 1.12);
      const yOf = v => padT + plotH - (Math.max(0, Math.min(yMax, v)) / yMax) * plotH;

      const yGrid = [0, 0.5, 1].map(f => {
        const v = yMax * f;
        const y = yOf(v);
        const yLbl = v === 0 ? '0%' : `-${v >= 10 ? Math.round(v) : v.toFixed(1)}%`;
        return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="var(--um-grid-line)" stroke-dasharray="${f === 0 ? '' : '2,3'}" />
                <text x="${padL - 5}" y="${(y + 3).toFixed(1)}" text-anchor="end" font-size="9.5" font-family="var(--um-mono)" fill="var(--um-muted)">${yLbl}</text>`;
      }).join('');

      const n = buckets.length;
      const slotW = plotW / n;
      const barW = Math.max(4, Math.min(24, slotW * 0.62));
      const stride = n > 14 ? Math.ceil(n / 6) : (n > 8 ? 2 : 1);
      const minTailGap = Math.max(1, Math.ceil(stride / 2));

      let barsSvg = '';
      let xLbls = '';
      buckets.forEach((b, i) => {
        const cx = padL + (i + 0.5) * slotW;
        const x = cx - barW / 2;
        const vLoc = Number(b[kLoc] || 0);
        const vOn = Number(b[kOn] || 0);
        const vOff = Number(b[kOff] || 0);

        const y0 = yOf(0);
        const y1 = yOf(vLoc);
        const y2 = yOf(vLoc + vOn);
        const y3 = yOf(vLoc + vOn + vOff);

        barsSvg += `<rect class="bar-hit" data-bi="${i}" x="${(padL + i * slotW).toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH}" fill="transparent" />`;
        if (vLoc > 1e-4) barsSvg += `<rect x="${x.toFixed(1)}" y="${y1.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(1.5, y0 - y1).toFixed(1)}" rx="1.5" fill="var(--um-local)" pointer-events="none" />`;
        if (vOn > 1e-4) barsSvg += `<rect x="${x.toFixed(1)}" y="${y2.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(1.5, y1 - y2).toFixed(1)}" rx="1.5" fill="var(--um-ext)" pointer-events="none" />`;
        if (vOff > 1e-4) barsSvg += `<rect x="${x.toFixed(1)}" y="${y3.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(1.5, y2 - y3).toFixed(1)}" rx="1.5" fill="var(--um-off)" pointer-events="none" />`;

        if ((i % stride === 0 && (n - 1 - i) >= minTailGap) || i === n - 1) {
          xLbls += `<text x="${cx.toFixed(1)}" y="${H - 5}" text-anchor="middle" font-size="9.5" font-family="var(--um-mono)" fill="var(--um-muted)">${esc(b.label)}</text>`;
        }
      });

      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
      svg.setAttribute('width', String(W));
      svg.setAttribute('height', String(H));
      svg.innerHTML = `${yGrid}${barsSvg}${xLbls}`;
      host.insertBefore(svg, tip);

      svg.addEventListener('mousemove', e => {
        const rect = svg.getBoundingClientRect();
        if (!rect || !rect.width) return;
        const relX = ((e.clientX - rect.left) / rect.width) * W;
        const idx = Math.max(0, Math.min(n - 1, Math.floor((relX - padL) / slotW)));
        const b = buckets[idx];
        if (!b) return;
        tip.innerHTML = `
          <div class="tt-time"><span>${esc(b.key)}</span><span>${esc(t.barTotal(fmtSpend(b[kTot], 2)))}</span></div>
          <div class="tt-row"><span style="color:var(--um-local)">${esc(t.chipMine)}</span><span>${fmtSpend(b[kLoc], 2)}</span></div>
          <div class="tt-row"><span style="color:var(--um-ext)">${esc(t.thOther)}</span><span>${fmtSpend(b[kOn], 2)}</span></div>
          <div class="tt-row"><span style="color:var(--um-off)">${esc(t.chipExtOff)}</span><span>${fmtSpend(b[kOff], 2)}</span></div>
        `;
        tip.classList.add('show');
        const tipW = tip.offsetWidth || 165;
        const cxPx = ((padL + (idx + 0.5) * slotW) / W) * rect.width;
        const left = cxPx + 10 + tipW > rect.width ? Math.max(4, cxPx - tipW - 8) : Math.min(rect.width - tipW - 4, cxPx + 8);
        tip.style.left = `${left.toFixed(0)}px`;
        tip.style.top = '6px';
      });
      svg.addEventListener('mouseleave', () => tip.classList.remove('show'));
    }

    function renderChangesTable(d) {
      const t = T();
      const m = d.monitor || {};
      const chgs = m.recentChanges || [];
      const pres = detectPoolPresence(d);
      const filtered = chgs.filter(r => {
        if (chgFilter === 'ext') return r.kind === 'idle' || r.kind === 'offline';
        if (chgFilter === 'reset') return r.kind === 'reset';
        return true;
      });
      document.getElementById('changesBody').innerHTML = filtered.length ? filtered.map(r => {
        const badgeCls = r.kind === 'excursion'
          ? 'warn'
          : (r.kind === 'rpc_gap' ? '' : (r.kind === 'offline' ? 'off' : (r.kind === 'idle' ? 'ext' : (r.kind === 'reset' ? 'danger' : 'local'))));
        const g5Rem = Math.max(0, 100 - Number(r.g5 || 0));
        const gwRem = Math.max(0, 100 - Number(r.gw || 0));
        const cwRem = Math.max(0, 100 - Number(r.cw || 0));
        const g5Cell = pres.hasG5 ? `${g5Rem.toFixed(1)}%${esc(fmtNegDelta(r.dg5))}` : '-';
        const cwCell = pres.hasCg ? `${cwRem.toFixed(1)}%${esc(fmtNegDelta(r.dcw))}` : '-';
        return `
          <tr>
            <td>${esc(r.iso.slice(5, 19))}</td>
            <td class="num">${g5Cell}</td>
            <td class="num">${gwRem.toFixed(1)}%${esc(fmtNegDelta(r.dgw))}</td>
            <td class="num">${cwCell}</td>
            <td><span class="pill ${badgeCls}">${esc(localizeChangeTag(r))}</span></td>
          </tr>
        `;
      }).join('') : `<tr><td colspan="5" class="empty">${esc(t.noChanges)}</td></tr>`;
    }

    function renderMonitor(d) {
      const t = T();
      const m = d.monitor || {};
      const liveOv = d.liveOverlay || {};
      const pres = detectPoolPresence(d);
      const excCnt = Number(m.excursionCountWin || 0);
      document.getElementById('chgMeta').textContent = excCnt > 0
        ? t.filteredWithExc(m.rollbackCountWin || 0, excCnt)
        : t.filteredNoise(m.rollbackCountWin || 0);
      const btnPoolCg = document.getElementById('btnPoolCg');
      const btnBarCw = document.getElementById('btnBarCw');
      if (btnPoolCg) btnPoolCg.style.display = pres.hasCg ? '' : 'none';
      if (btnBarCw) btnBarCw.style.display = pres.hasCg ? '' : 'none';
      if (!pres.hasCg && linePoolMode === 'cg') {
        linePoolMode = 'gemini';
        document.querySelectorAll('#poolGroup button').forEach(b => b.classList.toggle('active', b.dataset.pool === 'gemini'));
      }
      if (!pres.hasCg && barPoolMode === 'cw') {
        barPoolMode = 'gw';
        document.querySelectorAll('#barPoolGroup button').forEach(b => b.classList.toggle('active', b.dataset.bpool === 'gw'));
      }
      const hintEl = document.getElementById('barOverlayHint');
      if (hintEl) {
        const parts = [];
        const liveEstTot = Number(liveOv.estGw || 0) + Number(liveOv.estCw || 0);
        if (liveEstTot >= 0.001) {
          parts.push(t.liveOverlayNote(liveOv.turns || liveOv.activeHooks || 0, liveEstTot.toFixed(2)));
        }
        if (Number(liveOv.uncalibratedTok || 0) > 1000000) {
          parts.push(t.uncalOverlayNote(fmtTok(liveOv.uncalibratedTok)));
        }
        if (parts.length) {
          hintEl.textContent = parts.join(' · ');
          hintEl.style.display = 'block';
        } else {
          hintEl.style.display = 'none';
        }
      }
      renderLineChart(m.series || []);
      renderBarChart(m.buckets || []);
      renderChangesTable(d);
    }

    function getModelTotalTok(m) {
      if (m && m.totalTok !== undefined && m.totalTok !== null) return Number(m.totalTok) || 0;
      return (Number(m && m.inTok) || 0) + (Number(m && m.crTok) || 0) + (Number(m && m.outTok) || 0);
    }

    function isClaudeModel(name) {
      return String(name || '').toLowerCase().includes('claude');
    }

    function pickClaudeBarClass(modelName, usedSlots) {
      const low = String(modelName || '').toLowerCase();
      let slot = -1;
      if (low.includes('opus')) slot = 0;
      else if (low.includes('sonnet')) slot = 1;
      else if (low.includes('haiku')) slot = 2;
      else {
        let h = 0;
        for (let i = 0; i < low.length; i++) h = (h * 31 + low.charCodeAt(i)) >>> 0;
        slot = h % 5;
      }
      if (usedSlots.has(slot)) {
        for (let k = 1; k <= 5; k++) {
          const cand = (slot + k) % 5;
          if (!usedSlots.has(cand)) {
            slot = cand;
            break;
          }
        }
      }
      usedSlots.add(slot);
      return `claude-bar-${slot}`;
    }

    function renderLedger(d) {
      const t = T();
      const isTokSort = modelSortMode === 'token';
      const modelsSubEl = document.getElementById('modelsMetaSub');
      if (modelsSubEl) {
        if (isTokSort) {
          modelsSubEl.textContent = d.cacheFilterVersion
            ? t.modelsMetaTokenWithVer(d.cacheFilterVersion)
            : t.modelsMetaToken;
        } else {
          modelsSubEl.textContent = d.cacheFilterVersion
            ? t.modelsMetaWithVer(d.cacheFilterVersion)
            : 'In:Cache:Out = 1:0.05:5';
        }
      }
      const rawModels = Array.isArray(d.models) ? d.models : [];
      const claudeClassMap = {};
      const usedClaudeSlots = new Set();
      rawModels.slice().sort((a, b) => String(a.model || '').localeCompare(String(b.model || ''))).forEach(m => {
        if (m.pool === 'claude_gpt' || isClaudeModel(m.model)) {
          claudeClassMap[m.model] = pickClaudeBarClass(m.model, usedClaudeSlots);
        }
      });
      const grandTotalTok = rawModels.reduce((s, m) => s + getModelTotalTok(m), 0);
      const models = isTokSort
        ? rawModels.slice().sort((a, b) => (getModelTotalTok(b) - getModelTotalTok(a)) || ((b.turns || 0) - (a.turns || 0)) || ((b.steps || 0) - (a.steps || 0)))
        : rawModels;
      document.getElementById('modelBars').innerHTML = models.length ? models.map(m => {
        const is3p = m.pool === 'claude_gpt' || isClaudeModel(m.model);
        const poolPill = `<span class="pill pool-badge ${is3p ? 'warn' : 'local'}">${esc(is3p ? t.poolBadgeCg : t.poolBadgeGem)}</span>`;
        const estTag = m.rateKind === 'preset' ? t.estPreset : (m.estimated ? t.estSibling : '');
        const shiftTag = (m.rateShifted && m.prevRateWeekly !== null && m.prevRateWeekly !== undefined)
          ? t.ratePrev(Number(m.prevRateWeekly).toFixed(2))
          : '';
        const rateTxt = m.rateWeekly !== null
          ? `${fmtSpend(m.rateWeekly, 4)}${shiftTag}${estTag}`
          : t.pendingCal;
        const estTxt = m.estGw !== null ? `${fmtSpend(m.estGw, 4)}${m.estimated ? '*' : ''}` : '-';
        const totTok = getModelTotalTok(m);
        const wPct = isTokSort
          ? Math.max(0, Math.min(100, m.tokSharePct !== undefined && m.tokSharePct !== null ? Number(m.tokSharePct) : (grandTotalTok > 0 ? (100 * totTok / grandTotalTok) : 0)))
          : Math.max(0, Math.min(100, Number(m.sharePct || 0)));
        const fillW = wPct > 0 ? Math.max(0.8, wPct) : 0;
        const barCls = `mbar-fill${claudeClassMap[m.model] ? ' ' + claudeClassMap[m.model] : ''}`;
        const primaryValHtml = isTokSort
          ? `${esc(fmtTok(totTok))} <span style="color:var(--um-muted);font-weight:400">(${wPct.toFixed(1)}%)</span>`
          : `${esc(estTxt)} <span style="color:var(--um-muted);font-weight:400">(${wPct.toFixed(1)}%)</span>`;
        const rightSubTxt = isTokSort
          ? t.tokBreakdown(fmtTok(m.inTok), fmtTok(m.crTok), fmtTok(m.outTok))
          : t.ratePer1M(rateTxt);
        const subTxt = (m.hitPct === null || m.hitPct === undefined)
          ? t.modelSubNoCurCache(m.turns, m.steps)
          : t.modelSub(m.turns, m.steps, Number(m.hitPct).toFixed(1));
        return `
          <div class="mbar-row">
            <div class="mbar-top">
              <span style="display:flex;align-items:center;gap:5px;min-width:0;">${poolPill}<span class="mbar-name">${esc(m.model)}</span></span>
              <span style="font-family:var(--um-mono);font-weight:700;flex-shrink:0;">${primaryValHtml}</span>
            </div>
            <div class="mbar-track"><div class="${barCls}" style="width:${fillW.toFixed(1)}%"></div></div>
            <div class="mbar-sub">
              <span>${esc(subTxt)}</span>
              <span>${esc(rightSubTxt)}</span>
            </div>
          </div>
        `;
      }).join('') : `<div class="card empty">${esc(t.noModels)}</div>`;

      const turns = d.recentTurns || [];
      document.getElementById('recentBody').innerHTML = turns.length ? turns.map(turn => {
        const rowCls = turn.contaminated ? 'row-warn' : '';
        const rawSt = String(turn.status || '');
        const stLocal = localizeTurnStatus(rawSt);
        let stPill = `<span class="pill">${esc(stLocal)}</span>`;
        if (turn.contaminated) {
          stPill = `<span class="pill warn" title="${esc(t.contamTip)}">${esc(t.contamPill)}</span>`;
        } else if (rawSt.includes('转录补录')) {
          stPill = `<span class="pill local">${esc(stLocal)}</span>`;
        } else if (rawSt === '正常') {
          stPill = `<span class="pill ok">${esc(t.normalPill)}</span>`;
        }
        let modelTip = turn.fullModel || turn.model || '';
        let estTip = '';
        if (Array.isArray(turn.modelsFull) && turn.modelsFull.length >= 2) {
          const mTxt = turn.modelsFull.join(' + ');
          if (turn.poolSplit) {
            const mp = t.mixedPoolTip(mTxt, fmtSpend(turn.poolSplit.gemini || 0, 4), fmtSpend(turn.poolSplit.claude_gpt || 0, 4));
            modelTip = mp;
            estTip = mp;
          } else {
            modelTip = mTxt;
          }
        }
        return `
          <tr class="${rowCls}">
            <td>${esc(turn.endIso.slice(5, 16))}</td>
            <td>${esc(turn.workspace.slice(0, 12))}</td>
            <td title="${esc(modelTip)}">${esc(turn.model)}</td>
            <td class="num">${turn.steps}</td>
            <td class="num"${estTip ? ` title="${esc(estTip)}"` : ''}>${esc(fmtSpendStr(turn.est))}</td>
            <td class="num">${esc(localizeObsStr(turn.obs))}</td>
            <td>${stPill}</td>
          </tr>
        `;
      }).join('') : `<tr><td colspan="7" class="empty">${esc(t.noTurns)}</td></tr>`;
    }

    function renderSettingsDiag(d) {
      const t = T();
      const diag = d.diagnostics || {};
      const activePreset = diag.ratePreset || d.ratePreset || 'none';
      const presetSel = document.getElementById('presetSelect');
      if (presetSel) presetSel.value = activePreset;
      const gR = diag.geminiRatio || { ratio: 4.0, samples: 0, calibrated: false };
      const cR = diag.cgRatio || { ratio: 4.0, samples: 0, calibrated: false };
      const poolsTxt = (diag.poolKeys && diag.poolKeys.length) ? diag.poolKeys.join(', ') : '-';
      const rows = [
        [t.diagVer, `v${diag.version || '0.3.1'}`],
        [t.diagAppVer, diag.appVersion ? `v${diag.appVersion}${diag.appVersionSince ? ' (' + diag.appVersionSince.slice(5, 16) + ')' : ''}` : '-'],
        [t.diagBill, `${diag.billingMode || '-'}${diag.plan ? ' (' + diag.plan + ')' : ''}`],
        [t.diagPreset, t.diagPresetVal(activePreset)],
        [t.diagRatioGem, t.diagCal(Number(gR.ratio || 4).toFixed(2), gR.samples || 0, gR.calibrated)],
        [t.diagRatioCg, t.diagCal(Number(cR.ratio || 4).toFixed(2), cR.samples || 0, cR.calibrated)],
        [t.diagPools, poolsTxt],
        [t.diagCounts, `${diag.ledgerCount || 0} / ${diag.monitorCount || 0}`],
        ...(diag.transcriptSyncTurns > 0 ? [[t.diagTranscriptSync, String(diag.transcriptSyncTurns)]] : []),
        [t.diagEnv, `${diag.platform || '-'} · Python ${diag.pythonVersion || '-'}`],
        [t.diagDir, diag.dataDir || '-'],
      ];
      document.getElementById('diagCard').innerHTML = rows.map(([k, v]) => `
        <div class="diag-row">
          <span class="diag-k">${esc(k)}</span>
          <span class="diag-v">${esc(v)}</span>
        </div>
      `).join('');
    }

    function renderAllFromLatest() {
      const t = T();
      if (latestData) {
        document.getElementById('metaLine').textContent = t.updatedAt(String(latestData.generatedAt || '').slice(11, 19));
        renderOverview(latestData);
        if (activeTab === 'monitor') renderMonitor(latestData);
        renderLedger(latestData);
        renderSettingsDiag(latestData);
      }
      if (sessOverviewData) renderSessionsPane(sessOverviewData);
    }

    async function postSessionApi(path, fallbackAction, body = {}) {
      const headers = { 'Content-Type': 'application/json' };
      if (uiToken) headers['x-sidecar-token'] = uiToken;
      const res = await fetch(path, { method: 'POST', headers, body: JSON.stringify(body) });
      if (res.status === 404) {
        return postApi('/api/action', { action: fallbackAction, ...body });
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.json();
    }

    function fmtProjName(raw) {
      const t = T();
      if (!raw || raw === 'outside-of-project') return t.sessOutsideProj;
      return raw;
    }

    function renderSessionDetailHtml(det) {
      const t = T();
      if (!det || !det.ok) {
        return `<div class="sess-detail-box"><span class="sess-sum-sub">${esc((det && det.error) || 'unavailable')}</span></div>`;
      }
      const h = det.contextHealth || {};
      const hitStr = h.cacheHitPct !== null && h.cacheHitPct !== undefined ? `${Number(h.cacheHitPct).toFixed(1)}%` : '-';
      const healthHtml = `
        <div>
          <div class="sess-det-sec-title">${esc(t.sessDetHealth)}</div>
          <div class="sess-health-grid">
            <span>${esc(t.sessDetHealthRow(hitStr, fmtTok(h.avgPromptTok || 0), fmtTok(h.maxPromptTok || 0), h.compactions || 0, h.errorSteps || 0))}</span>
          </div>
        </div>
      `;

      const models = det.models || [];
      const modelsHtml = models.length ? `
        <div>
          <div class="sess-det-sec-title">${esc(t.sessDetModels)}</div>
          <div class="table-wrap">
            <table class="sess-mini-tbl">
              <thead>
                <tr>
                  <th>${esc(t.sessThModel)}</th>
                  <th class="num">${esc(t.sessThSteps)}</th>
                  <th class="num">${esc(t.sessThTok)}</th>
                  <th class="num">${esc(t.sessThQuota)}</th>
                </tr>
              </thead>
              <tbody>
                ${models.map(m => {
                  const qTxt = m.rateQuality === 'uncalibrated' ? t.pendingCal : fmtSpend(m.weeklyPct, 4);
                  const star = (m.rateQuality === 'sibling' || m.rateQuality === 'preset') ? '*' : '';
                  return `<tr>
                    <td>${esc(m.model)}</td>
                    <td class="num">${m.steps}</td>
                    <td class="num">${esc(fmtTok(m.totTok))}</td>
                    <td class="num">${esc(qTxt + star)}</td>
                  </tr>`;
                }).join('')}
              </tbody>
            </table>
          </div>
        </div>
      ` : '';

      const tools = (det.tools || []).slice(0, 8);
      const toolsHtml = tools.length ? `
        <div>
          <div class="sess-det-sec-title">${esc(t.sessDetTools)}</div>
          <div class="table-wrap">
            <table class="sess-mini-tbl">
              <thead>
                <tr>
                  <th>${esc(t.sessThTool)}</th>
                  <th class="num">${esc(t.sessThCalls)}</th>
                  <th class="num">${esc(t.sessThAttrTok)}</th>
                  <th class="num">${esc(t.sessThAttrQuota)}</th>
                </tr>
              </thead>
              <tbody>
                ${tools.map(tl => `<tr>
                  <td>${esc(tl.tool)}</td>
                  <td class="num">${tl.calls}(${tl.steps})</td>
                  <td class="num">${esc(fmtTok(tl.attrTok))}</td>
                  <td class="num">${esc(fmtSpend(tl.attrWeeklyPct, 4))}</td>
                </tr>`).join('')}
              </tbody>
            </table>
          </div>
        </div>
      ` : '';

      const steps = (det.expensiveSteps || []).slice(0, 5);
      const showNodeCol = steps.some(sr => sr.nodeLabel && !sr.isSelf) || (det.children && det.children.length > 0);
      const stepsHtml = steps.length ? `
        <div>
          <div class="sess-det-sec-title">${esc(t.sessDetSteps)}</div>
          <div class="table-wrap">
            <table class="sess-mini-tbl">
              <thead>
                <tr>
                  <th class="num">${esc(t.sessThStepNo)}</th>
                  <th>${esc(t.sessThStepTime)}</th>
                  ${showNodeCol ? `<th>${esc(t.sessThStepNode)}</th>` : ''}
                  <th>${esc(t.sessThModel)}</th>
                  <th class="num">${esc(t.sessThTok)}</th>
                  <th class="num">${esc(t.sessThQuota)}</th>
                  <th>${esc(t.sessThStepTools)}</th>
                </tr>
              </thead>
              <tbody>
                ${steps.map(sr => {
                  const flags = [];
                  if (sr.isCheckpoint) flags.push(`[${t.sessChkFlag}]`);
                  if (sr.isError) flags.push(`[${t.sessErrFlag}]`);
                  const tlTxt = [...(sr.tools || []), ...flags].join(', ') || '-';
                  const qTxt = sr.rateQuality === 'uncalibrated' ? t.pendingCal : fmtSpend(sr.weeklyPct, 4);
                  return `<tr>
                    <td class="num">#${sr.step}</td>
                    <td>${esc(sr.iso)}</td>
                    ${showNodeCol ? `<td>${esc(sr.nodeLabel || '-')}</td>` : ''}
                    <td>${esc(sr.model.replace(/^gemini-4-/, ''))}</td>
                    <td class="num">${esc(`${fmtTok(sr.inTok)}/${fmtTok(sr.crTok)}/${fmtTok(sr.outTok)}`)}</td>
                    <td class="num">${esc(qTxt)}</td>
                    <td>${esc(tlTxt)}</td>
                  </tr>`;
                }).join('')}
              </tbody>
            </table>
          </div>
        </div>
      ` : '';

      return `<div class="sess-detail-box">${healthHtml}${modelsHtml}${toolsHtml}${stepsHtml}</div>`;
    }

    function renderSessionChildrenHtml(children, depth, parentTreeWk) {
      const t = T();
      if (!children || !children.length) return '';
      const parentId = children[0].parentId || '';
      const showAll = sessShowAllChildren.has(parentId);
      const cap = showAll ? children.length : 15;
      const visible = children.slice(0, cap);

      let html = `<div class="sess-children">`;
      for (const ch of visible) {
        const tm = ch.tree || {};
        const hitStr = tm.cacheHitPct !== null && tm.cacheHitPct !== undefined ? `${Number(tm.cacheHitPct).toFixed(1)}%` : '-';
        const shareOfParent = parentTreeWk > 1e-9 ? `${(100 * (tm.weeklyPct || 0) / parentTreeWk).toFixed(1)}%` : '';
        const rolePill = ch.agentName ? `<span class="pill off">${esc(ch.agentName)}</span>` : '';
        const chainPill = ch.linkSource === 'transcript' ? `<span class="pill local">${esc(t.sessChainTag)}</span>` : '';
        const qSpend = tm.weeklyPct > 1e-6 ? fmtSpend(tm.weeklyPct, 4) : (tm.uncalibratedTok > 0 ? t.pendingCal : fmtSpend(0, 4));
        const hasGrandChildren = (ch.children || []).length > 0;
        const isExp = sessExpanded.has(ch.id);
        const isDetOpen = sessDetailOpen.has(ch.id);
        const detHtml = isDetOpen
          ? (sessDetailCache[ch.id] ? renderSessionDetailHtml(sessDetailCache[ch.id]) : `<div class="sess-detail-box"><span class="sess-sum-sub">${esc(t.sessLoading)}</span></div>`)
          : '';

        html += `
          <div class="sess-child-card">
            <div class="sess-head">
              <div class="sess-title-line">
                ${hasGrandChildren ? `<button class="btn btn-xs" data-toggle-expand="${esc(ch.id)}">${isExp ? '▾' : '▸'} ${(ch.children || []).length}</button>` : ''}
                ${rolePill}
                ${chainPill}
                <span class="sess-title">${esc(ch.title)}</span>
                <span class="sess-id">[${esc(ch.shortId)}]</span>
              </div>
              <div class="sess-right">
                <div class="sess-cost">
                  <div class="sess-cost-main">${esc(qSpend)}${shareOfParent ? ` <span class="sess-cost-sub">(${esc(shareOfParent)})</span>` : ''}</div>
                  <div class="sess-cost-sub">5h ${esc(fmtSpend(tm.fiveHPct || 0, 3))}</div>
                </div>
                <button class="btn btn-xs" data-toggle-detail="${esc(ch.id)}">${esc(isDetOpen ? t.sessDetailHideBtn : t.sessDetailBtn)}</button>
              </div>
            </div>
            <div class="sess-meta-line">
              <span>${esc(ch.mainModel || '-')} · ${esc(t.sessStepsHit(tm.steps || 0, fmtTok(tm.totTok || 0), hitStr))}</span>
              <span>${esc(ch.winLastIso || '-')}</span>
            </div>
            ${detHtml}
            ${(hasGrandChildren && isExp) ? renderSessionChildrenHtml(ch.children, depth + 1, tm.weeklyPct || 0) : ''}
          </div>
        `;
      }
      if (children.length > cap) {
        html += `<button class="btn btn-xs" data-show-all-children="${esc(parentId)}">${esc(t.sessShowMoreChildren(children.length - cap))}</button>`;
      }
      html += `</div>`;
      return html;
    }

    function renderSessionsTreeOnly(d) {
      const t = T();
      if (!d || !d.ok) return;
      const sum = d.summary || {};
      const sessions = Array.isArray(d.sessions) ? d.sessions : [];
      document.getElementById('sessCountSub').textContent = `${sessions.length} / ${sum.matchedTrees || sessions.length}`;

      const treeHost = document.getElementById('sessTreeList');
      treeHost.innerHTML = sessions.length ? sessions.map(s => {
        const tm = s.tree || {};
        const hitStr = tm.cacheHitPct !== null && tm.cacheHitPct !== undefined ? `${Number(tm.cacheHitPct).toFixed(1)}%` : '-';
        const chCount = (s.children || []).length;
        const isExp = sessExpanded.has(s.id);
        const isDetOpen = sessDetailOpen.has(s.id);
        const detHtml = isDetOpen
          ? (sessDetailCache[s.id] ? renderSessionDetailHtml(sessDetailCache[s.id]) : `<div class="sess-detail-box"><span class="sess-sum-sub">${esc(t.sessLoading)}</span></div>`)
          : '';
        const qSpend = tm.weeklyPct > 1e-6 ? fmtSpend(tm.weeklyPct, 4) : (tm.uncalibratedTok > 0 ? t.pendingCal : fmtSpend(0, 4));
        const uncalBadge = (tm.uncalibratedTok || 0) > 0
          ? `<span class="pill warn">${esc(t.sessUncalMark)}</span>`
          : '';
        const subShareBadge = (tm.subagentSharePct || 0) > 0.1
          ? `<span class="pill off">${esc(t.sessSubSharePill(Number(tm.subagentSharePct).toFixed(1)))}</span>`
          : '';

        return `
          <div class="sess-card">
            <div class="sess-head">
              <div class="sess-title-line">
                ${chCount > 0 ? `<button class="btn btn-xs" data-toggle-expand="${esc(s.id)}">${isExp ? '▾' : '▸'} ${esc(t.sessSubBadge(tm.activeDescendantCount || chCount))}</button>` : ''}
                ${s.isSyntheticGroup ? `<span class="pill off">${esc(t.sessBgGroupBadge)}</span>` : ''}
                <span class="pill local">${esc(fmtProjName(s.projectName))}</span>
                <span class="sess-title">${esc(s.isSyntheticGroup ? t.sessBgGroupTitle(fmtProjName(s.projectName)) : s.title)}</span>
                <span class="sess-id">[${esc(s.shortId)}]</span>
                ${subShareBadge}
                ${uncalBadge}
              </div>
              <div class="sess-right">
                <div class="sess-cost">
                  <div class="sess-cost-main">${esc(qSpend)}</div>
                  <div class="sess-cost-sub">5h ${esc(fmtSpend(tm.fiveHPct || 0, 2))}</div>
                </div>
                <button class="btn btn-xs" data-toggle-detail="${esc(s.id)}">${esc(isDetOpen ? t.sessDetailHideBtn : t.sessDetailBtn)}</button>
              </div>
            </div>
            <div class="sess-meta-line">
              <span>${esc(s.mainModel || '-')} · ${esc(t.sessStepsHit(tm.steps || 0, fmtTok(tm.totTok || 0), hitStr))}</span>
              <span>${esc(s.winLastIso || '-')}</span>
            </div>
            ${detHtml}
            ${(chCount > 0 && isExp) ? renderSessionChildrenHtml(s.children, 1, tm.weeklyPct || 0) : ''}
          </div>
        `;
      }).join('') : `<div class="card empty">${esc(t.sessNoData)}</div>`;
    }

    function renderSessionsPane(d) {
      const t = T();
      if (!d || !d.ok) return;

      document.getElementById('sessMetaLine').textContent = `${t.updatedAt((d.generatedAt || '').slice(11, 19))} · ${d.windowSinceIso || '-'}`;
      const sum = d.summary || {};
      const cal = d.calibration || {};
      const rec = d.reconciliation || {};

      const gemWk = Number(sum.gemWeeklyPct || 0);
      const cgWk = Number(sum.cgWeeklyPct || 0);
      const hasBothPools = gemWk > 1e-5 && cgWk > 1e-5;
      const spendMainHtml = hasBothPools
        ? `${esc(t.sessCardSplit(fmtSpend(gemWk, 2), fmtSpend(cgWk, 2)))}`
        : `${esc(fmtSpend(sum.weeklyPct || 0, 4))} <span class="sess-sum-sub">(5h ${esc(fmtSpend(sum.fiveHPct || 0, 2))})</span>`;
      const spendSub = (sum.uncalibratedTok || 0) > 0
        ? t.sessCardUncal(fmtTok(sum.uncalibratedTok))
        : (hasBothPools ? `5h ${fmtSpend(sum.fiveHPct || 0, 2)} · ${t.sessCardAllCal}` : t.sessCardAllCal);

      let recMain = '-';
      let recSub = t.sessCardRecNoLedger;
      if (rec.ledgerLocalEstGw !== null && rec.ledgerLocalEstGw !== undefined) {
        const diffG = Number(rec.diffGw || 0);
        const diffGStr = `${diffG >= 0 ? '+' : '-'}${Math.abs(diffG).toFixed(4)}%`;
        const hasCgRec = (rec.ledgerLocalEstCw !== null && rec.ledgerLocalEstCw !== undefined)
          && (Number(rec.ledgerLocalEstCw || 0) > 1e-5 || Number(rec.sessionsCgWeeklyPct || 0) > 1e-5);
        if (hasCgRec) {
          const diffC = rec.diffCw !== null && rec.diffCw !== undefined
            ? Number(rec.diffCw)
            : (Number(rec.sessionsCgWeeklyPct || 0) - Number(rec.ledgerLocalEstCw || 0));
          const diffCStr = `${diffC >= 0 ? '+' : '-'}${Math.abs(diffC).toFixed(2)}%`;
          recMain = `Gem ${diffG >= 0 ? '+' : '-'}${Math.abs(diffG).toFixed(2)}%`;
          recSub = `${t.sessCardRecGem(fmtSpend(rec.ledgerLocalEstGw, 2), diffGStr)} · ${t.sessCardRecCg(fmtSpend(rec.ledgerLocalEstCw, 2), diffCStr)}`;
        } else {
          recMain = diffGStr;
          recSub = `${t.sessCardRecDiff(fmtSpend(rec.ledgerLocalEstGw, 4), diffGStr)} · ${t.sessRecNote}`;
        }
      }

      document.getElementById('sessSummaryGrid').innerHTML = `
        <div class="card sess-sum-card">
          <div class="sess-sum-lbl">${esc(t.sessCardCount)}</div>
          <div class="sess-sum-val">${sum.rootSessions || 0} / ${sum.subagentNodes || 0}</div>
          <div class="sess-sum-sub">${esc(t.sessCardCountSub(sum.activeNodesTotal || 0, sum.rootSessions || 0, cal.calibratedModelCount || 0))}</div>
        </div>
        <div class="card sess-sum-card">
          <div class="sess-sum-lbl">${esc(t.sessCardSpend)}</div>
          <div class="sess-sum-val">${spendMainHtml}</div>
          <div class="sess-sum-sub">${esc(spendSub)}</div>
        </div>
        <div class="card sess-sum-card">
          <div class="sess-sum-lbl">${esc(t.sessCardSubShare)}</div>
          <div class="sess-sum-val">${Number(sum.subagentSharePct || 0).toFixed(1)}%</div>
          <div class="sess-sum-sub">${esc(t.sessCardSubSub(fmtSpend(sum.subagentWeeklyPct || 0, 4), fmtTok(sum.subagentTok || 0)))}</div>
        </div>
        <div class="card sess-sum-card">
          <div class="sess-sum-lbl">${esc(t.sessCardRec)}</div>
          <div class="sess-sum-val">${esc(recMain)}</div>
          <div class="sess-sum-sub">${esc(recSub)}</div>
        </div>
      `;

      // Populate project dropdown dynamically while preserving active selection
      const projects = Array.isArray(d.projects) ? d.projects : [];
      const projSel = document.getElementById('sessProjSelect');
      if (projSel) {
        const curVal = sessProject;
        projSel.innerHTML = `<option value="" id="optProjAll">${esc(t.optProjAll)} (${projects.length})</option>` + projects.map(p => (
          `<option value="${esc(p.project)}">${esc(fmtProjName(p.project))} (${p.weeklyPct > 1e-5 ? fmtSpend(p.weeklyPct, 3) : fmtTok(p.totTok)})</option>`
        )).join('');
        projSel.value = projects.some(p => p.project === curVal) ? curVal : '';
      }
      document.getElementById('sessProjClearHint').textContent = sessProject ? t.sessClickClear : '';

      const projHost = document.getElementById('sessProjectsCard');
      projHost.innerHTML = projects.length ? projects.slice(0, 8).map(p => {
        const isAct = sessProject === p.project;
        const pct = Math.max(0, Math.min(100, Number(p.sharePct || 0)));
        const rightTxt = p.weeklyPct > 1e-5
          ? `${fmtSpend(p.weeklyPct, 4)} (${pct.toFixed(1)}%)`
          : `${fmtTok(p.totTok)} (${pct.toFixed(1)}%)`;
        return `
          <div class="proj-chip-row${isAct ? ' active' : ''}" data-proj-filter="${esc(p.project)}">
            <div class="proj-top">
              <span style="font-weight:600">${esc(fmtProjName(p.project))}</span>
              <span style="font-family:var(--um-mono);font-weight:700">${esc(rightTxt)}</span>
            </div>
            <div class="proj-track"><div class="proj-fill" style="width:${(pct > 0 ? Math.max(1.5, pct) : 0).toFixed(1)}%"></div></div>
            <div class="sess-meta-line" style="margin-top:3px;">
              <span>${esc(t.sessProjMeta(p.sessions, p.subagents, p.steps, fmtTok(p.totTok)))}</span>
            </div>
          </div>
        `;
      }).join('') : `<div class="card empty">${esc(t.sessNoData)}</div>`;

      renderSessionsTreeOnly(d);
    }

    async function loadSessionsData(clearDetailCache = false) {
      const t = T();
      const seq = ++sessReqSeq;
      if (clearDetailCache) {
        Object.keys(sessDetailCache).forEach(k => delete sessDetailCache[k]);
      }
      const metaEl = document.getElementById('sessMetaLine');
      if (metaEl && !sessOverviewData) metaEl.textContent = t.sessLoading;
      try {
        const data = await postSessionApi('/api/sessions', 'sessions_overview', {
          window: sessWindow,
          project: sessProject,
          query: sessQuery,
          sortBy: sessSortBy,
          limit: 50,
          groupOrphans: sessGroupOrphans,
        });
        if (seq !== sessReqSeq) return;
        sessOverviewData = data;
        renderSessionsPane(data);
        // Refresh any currently expanded details after full reload
        for (const openId of Array.from(sessDetailOpen)) {
          if (!sessDetailCache[openId]) {
            loadSessionDetail(openId);
          }
        }
      } catch (err) {
        if (seq !== sessReqSeq) return;
        if (metaEl) metaEl.textContent = t.sessLoadFail(err.message);
      }
    }

    async function loadSessionDetail(convId) {
      const reqWin = sessWindow;
      const reqOrph = sessGroupOrphans;
      try {
        const det = await postSessionApi('/api/session_detail', 'session_detail', {
          id: convId,
          window: reqWin,
          topSteps: 5,
          topTools: 10,
          groupOrphans: reqOrph,
        });
        if (sessWindow !== reqWin || sessGroupOrphans !== reqOrph) return;
        sessDetailCache[convId] = det;
        if (sessOverviewData) renderSessionsTreeOnly(sessOverviewData);
      } catch (err) {
        if (sessWindow !== reqWin || sessGroupOrphans !== reqOrph) return;
        sessDetailCache[convId] = { ok: false, error: err.message };
        if (sessOverviewData) renderSessionsTreeOnly(sessOverviewData);
      }
    }

    async function refreshAll() {
      const t = T();
      const seq = ++dashReqSeq;
      const reqWin = currentWindow;
      const btn = document.getElementById('refreshBtn');
      btn.disabled = true;
      try {
        const data = await postApi('/api/dashboard', { window: reqWin, recent: 25 });
        if (seq !== dashReqSeq) return;
        if (data.uiVersion) {
          if (!bootUiVersion) bootUiVersion = data.uiVersion;
          else if (data.uiVersion !== bootUiVersion) {
            window.location.reload();
            return;
          }
        }
        latestData = data;
        renderAllFromLatest();
      } catch (err) {
        if (seq !== dashReqSeq) return;
        document.getElementById('metaLine').textContent = t.refreshFail(err.message);
      } finally {
        if (seq === dashReqSeq) btn.disabled = false;
      }
    }

    async function triggerAction(action, bodyParams = {}) {
      const t = T();
      const toast = document.getElementById('opsToast');
      toast.textContent = t.running;
      try {
        const res = await postApi('/api/action', { action, lang: effLang(), ...bodyParams });
        toast.textContent = res.message || (res.ok ? t.done : res.error);
        await refreshAll();
      } catch (err) {
        toast.textContent = t.opFailed(err.message);
      }
    }

    async function exportSummary(downloadFile) {
      const t = T();
      const toast = document.getElementById('opsToast');
      const pre = document.getElementById('summaryPreview');
      toast.textContent = t.running;
      try {
        const res = await postApi('/api/action', { action: 'export_summary', lang: effLang() });
        const content = res.content || '';
        pre.style.display = 'block';
        pre.textContent = content;
        if (downloadFile) {
          const fname = res.filename || 'agy-usage-summary.txt';
          const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = fname;
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
          toast.textContent = t.downloadedSummary(fname);
        } else {
          try {
            await navigator.clipboard.writeText(content);
            toast.textContent = t.copiedSummary;
          } catch (_e) {
            toast.textContent = t.copyFailed;
          }
        }
      } catch (err) {
        toast.textContent = t.opFailed(err.message);
      }
    }

    document.querySelectorAll('.tab').forEach(el => {
      el.addEventListener('click', () => {
        document.querySelectorAll('.tab').forEach(tb => tb.classList.remove('active'));
        document.querySelectorAll('.pane').forEach(p => p.classList.remove('active'));
        el.classList.add('active');
        activeTab = el.dataset.tab;
        document.getElementById('pane-' + activeTab).classList.add('active');
        if (activeTab === 'monitor' && latestData) renderMonitor(latestData);
        if (activeTab === 'sessions') loadSessionsData(false);
      });
    });

    document.querySelectorAll('#sessWinGroup button').forEach(el => {
      el.addEventListener('click', () => {
        document.querySelectorAll('#sessWinGroup button').forEach(b => b.classList.remove('active'));
        el.classList.add('active');
        sessWindow = el.dataset.swin;
        loadSessionsData(true);
      });
    });

    document.getElementById('sessSortSelect').addEventListener('change', e => {
      sessSortBy = e.target.value || 'tree_quota';
      loadSessionsData(false);
    });

    document.getElementById('sessProjSelect').addEventListener('change', e => {
      sessProject = e.target.value || '';
      loadSessionsData(false);
    });

    let _sessSearchTimer = null;
    document.getElementById('sessSearchInput').addEventListener('input', e => {
      sessQuery = String(e.target.value || '');
      if (_sessSearchTimer) clearTimeout(_sessSearchTimer);
      _sessSearchTimer = setTimeout(() => loadSessionsData(false), 250);
    });

    document.getElementById('chkGroupOrphans').addEventListener('change', e => {
      sessGroupOrphans = Boolean(e.target.checked);
      loadSessionsData(true);
    });

    document.getElementById('sessProjectsCard').addEventListener('click', e => {
      const card = e.target.closest('[data-proj-filter]');
      if (!card) return;
      const pName = card.dataset.projFilter || '';
      sessProject = (sessProject === pName) ? '' : pName;
      loadSessionsData(false);
    });

    document.getElementById('sessTreeList').addEventListener('click', e => {
      const expBtn = e.target.closest('[data-toggle-expand]');
      if (expBtn) {
        const cid = expBtn.dataset.toggleExpand;
        if (sessExpanded.has(cid)) sessExpanded.delete(cid);
        else sessExpanded.add(cid);
        if (sessOverviewData) renderSessionsTreeOnly(sessOverviewData);
        return;
      }
      const detBtn = e.target.closest('[data-toggle-detail]');
      if (detBtn) {
        const cid = detBtn.dataset.toggleDetail;
        if (sessDetailOpen.has(cid)) {
          sessDetailOpen.delete(cid);
        } else {
          sessDetailOpen.add(cid);
          if (!sessDetailCache[cid]) loadSessionDetail(cid);
        }
        if (sessOverviewData) renderSessionsTreeOnly(sessOverviewData);
        return;
      }
      const moreBtn = e.target.closest('[data-show-all-children]');
      if (moreBtn) {
        sessShowAllChildren.add(moreBtn.dataset.showAllChildren);
        if (sessOverviewData) renderSessionsTreeOnly(sessOverviewData);
      }
    });

    document.querySelectorAll('#overviewBurstGroup button').forEach(el => {
      el.addEventListener('click', () => {
        document.querySelectorAll('#overviewBurstGroup button').forEach(b => b.classList.remove('active'));
        el.classList.add('active');
        overviewBurstWindow = el.dataset.obw;
        if (latestData) renderBurstsFeed(latestData);
      });
    });

    document.querySelectorAll('#winGroup button').forEach(el => {
      el.addEventListener('click', () => {
        document.querySelectorAll('#winGroup button').forEach(b => b.classList.remove('active'));
        el.classList.add('active');
        currentWindow = el.dataset.win;
        refreshAll();
      });
    });

    document.querySelectorAll('#poolGroup button').forEach(el => {
      el.addEventListener('click', () => {
        document.querySelectorAll('#poolGroup button').forEach(b => b.classList.remove('active'));
        el.classList.add('active');
        linePoolMode = el.dataset.pool;
        if (latestData) renderLineChart((latestData.monitor || {}).series || []);
      });
    });

    document.querySelectorAll('#barPoolGroup button').forEach(el => {
      el.addEventListener('click', () => {
        document.querySelectorAll('#barPoolGroup button').forEach(b => b.classList.remove('active'));
        el.classList.add('active');
        barPoolMode = el.dataset.bpool;
        if (latestData) renderBarChart((latestData.monitor || {}).buckets || []);
      });
    });

    document.querySelectorAll('#chgFilterGroup button').forEach(el => {
      el.addEventListener('click', () => {
        document.querySelectorAll('#chgFilterGroup button').forEach(b => b.classList.remove('active'));
        el.classList.add('active');
        chgFilter = el.dataset.cfilter;
        if (latestData) renderChangesTable(latestData);
      });
    });

    document.querySelectorAll('#modelSortGroup button').forEach(el => {
      el.addEventListener('click', () => {
        document.querySelectorAll('#modelSortGroup button').forEach(b => b.classList.remove('active'));
        el.classList.add('active');
        modelSortMode = el.dataset.msort === 'token' ? 'token' : 'quota';
        safeSetStorage('um_model_sort', modelSortMode);
        if (latestData) renderLedger(latestData);
      });
    });

    document.getElementById('chkRawNoise').addEventListener('change', e => {
      showRawNoise = Boolean(e.target.checked);
      if (latestData) renderLineChart((latestData.monitor || {}).series || []);
    });

    document.getElementById('langToggleBtn').addEventListener('click', () => {
      langPref = effLang() === 'zh-CN' ? 'en' : 'zh-CN';
      safeSetStorage('um_lang', langPref);
      applyStaticI18n();
      renderAllFromLatest();
    });

    document.getElementById('langSelect').addEventListener('change', e => {
      langPref = e.target.value || 'auto';
      safeSetStorage('um_lang', langPref);
      applyStaticI18n();
      renderAllFromLatest();
    });

    document.getElementById('refreshBtn').addEventListener('click', () => {
      refreshAll();
      if (activeTab === 'sessions') loadSessionsData(true);
    });
    document.getElementById('btnToggleHook').addEventListener('click', () => triggerAction('toggle_hook'));
    document.getElementById('btnBackfill').addEventListener('click', () => triggerAction('backfill'));
    document.getElementById('btnCopySummary').addEventListener('click', () => exportSummary(false));
    document.getElementById('btnDownloadSummary').addEventListener('click', () => exportSummary(true));
    document.getElementById('presetSelect').addEventListener('change', async e => {
      const t = T();
      const val = e.target.value || 'none';
      await triggerAction('set_preset', { preset: val });
      const toast = document.getElementById('opsToast');
      if (toast && !toast.textContent.startsWith('Action failed') && !toast.textContent.startsWith('操作失败')) {
        toast.textContent = t.presetSaved(val);
      }
    });

    if (typeof ResizeObserver !== 'undefined') {
      let _roTimer = null;
      const ro = new ResizeObserver(() => {
        if (activeTab !== 'monitor' || !latestData) return;
        if (_roTimer) clearTimeout(_roTimer);
        _roTimer = setTimeout(() => {
          _roTimer = null;
          requestAnimationFrame(() => {
            if (activeTab === 'monitor' && latestData) {
              const m = latestData.monitor || {};
              renderLineChart(m.series || []);
              renderBarChart(m.buckets || []);
            }
          });
        }, 120);
      });
      ro.observe(document.getElementById('pane-monitor'));
    }

    applyStaticI18n();
    refreshAll();
    setInterval(() => {
      if (!document.hidden) refreshAll();
    }, 30000);
  </script>
</body>
</html>
"""

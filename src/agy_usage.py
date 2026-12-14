#!/usr/bin/env python3
"""Antigravity Usage Monitor v2 CLI entrypoint & compatibility export layer."""
import argparse, contextlib, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collector, store
from engine import *  # noqa: F401,F403
_pj = lambda o: print(json.dumps(o, ensure_ascii=False, indent=2))
def _print_report(p, show_models=False):
    wk, lp, g, c = (w := p["reconciliation"]["week"]), p["live"]["pools"], w["gemini"], w["claude_gpt"]
    ls = [f"=== Agy Usage v{p['diagnostics']['version']} ({p['generatedAt']}) {'ON' if p['hookEnabled'] else 'OFF'} "
          f"{p['ratePreset']} since={p['trackingSince'] or 'all'} app=v{p['cacheFilterVersion'] or '-'} ==="]
    lp and ls.append(f"Live({p['live']['source']},{p['live']['ms']}ms): " + " | ".join(
        f"{lp[k]['label']} {lp[k]['remaining']:.3f}%({lp[k]['resetShort']})" for k in p["live"]["poolOrder"]))
    ls += ["\n[Periods]"] + [f"  {lb} {x['turns']:4d}/{x['steps']:5d} {fmt_tok(x['inTok'])}/{fmt_tok(x['crTok'])}/{fmt_tok(x['outTok'])} "
        f"Est -{x['localEst']:.4f}% (C/G -{x['localEstCg']:.4f}%) Act -{x['active']:.4f}%"
        for k, lb in (("today", "Today"), ("week", "Week "), ("days30", "30d  "), ("all", "All  ")) for x in (p["periods"][k],)]
    ls += [f"\n[Weekly] Gem({wk['geminiSince']}): Pool -{g['poolTotal']:.4f}% Loc -{g['localEst']:.4f}%({g['localSharePct']:.1f}%) "
        f"Ext -{g['externalTotal']:.4f}%({g['externalSharePct']:.1f}% {g['monIdleOnline']:.2f}/{g['monOffline']:.2f}/{g['externalConcurrent']:.2f})",
        f"         C/G({wk['claudeGptSince']}): Pool -{c['poolTotal']:.4f}% Loc -{c['localEst']:.4f}% Ext -{c['externalTotal']:.4f}%"]
    (show_models or p["models"]) and ls.extend(["\n[Models]" + (" (all)" if show_models else " (top 8)")] + [
        f"  {m['model']:26s} {m['turns']:4d}/{m['steps']:5d} Hit {hp:5s} Rate {rt:12s} ({m['rateKind']:10s} n={m['samples']:2d}) {eg}"
        for m in (p["models"] if show_models else p["models"][:8]) for hp, rt, eg in ((f"{m['hitPct']:.1f}%" if m["hitPct"] is not None else "-",
            f"{m['rateWeekly']:.4f}%/1M" if m["rateWeekly"] is not None else "pending", f"-{m['estGw']:.4f}%" if m["estGw"] is not None else "-"),)])
    not show_models and p["recentTurns"] and ls.extend([f"\n[Recent ({len(p['recentTurns'])})]"] + [
        f"  {t['endIso'][5:16]} {t['workspace'][:9]:9s} {t['model']:16s} {t['steps']:3d} {t['tokens']:17s} {t['est']:8s} {t['obs']:8s} {t['status']}"
        for t in p["recentTurns"]])
    print("\n".join(ls))
def main(argv=None):
    ap = argparse.ArgumentParser(description="Antigravity Usage Monitor v2 CLI")
    [ap.add_argument(f, action="store_true") for f in ("--live", "--models", "--monitor", "--monitor-changes",
        "--backfill", "--migrate", "--on", "--off", "--status", "--json", "--expand-subagents")]
    [ap.add_argument(*f, **kw) for f, kw in ((("--steps",), {"type": int}), (("--preset",), {"choices": VALID_RATE_PRESETS}),
        (("--since",), {}), (("-n", "--recent"), {"type": int, "default": 25}))]
    a = ap.parse_args(argv)
    if a.migrate:
        return (_pj if a.json else lambda r: print(f"Migrate skip={r['skipped']} {r['turns']}t/{r['monitor']}m/{r['cursors']}c"))(store.migrate_legacy_jsonl())
    if hit := next(((act, prm) for cond, act, prm in ((a.on or a.off, "toggle_hook", {"enabled": bool(a.on)}),
            (a.preset is not None, "set_preset", {"preset": a.preset}), (a.backfill, "backfill", {}),
            (a.since is not None, "set_tracking_since", {"since": "" if str(a.since).lower() in ("clear", "none", "all") else a.since})) if cond), None):
        return (_pj if a.json else lambda r: print(r.get("message") or r.get("error")))(perform_action(*hit))
    if a.status or a.steps is not None or a.monitor or a.monitor_changes:
        with contextlib.closing(store.open_db()) as conn:
            if a.status:
                v, c, hk = store.get_db_version(conn), store.load_config(), store.get_hook_enabled()
                return (_pj({"ok": True, "version": VERSION, "hookEnabled": hk, **c, "dbPath": store.get_db_path(), "turns": v[0], "monitorTicks": v[2]})
                    if a.json else print(f"v{VERSION} {'ON' if hk else 'OFF'} {c['ratePreset']} {c['trackingSince'] or 'all'} T={v[0]} M={v[2]}"))
            if a.steps is not None:
                out = [{**{k: r[k] for k in ("endIso", "workspace", "model", "conv_uuid")}, "steps": collector.read_turn_steps(
                    r["conv_uuid"], r.get("stepStart"), r.get("stepEnd"))} for r in reversed(store.query_turns(conn)[-max(1, a.steps):])]
                return _pj(out) if a.json else [print(f"\n[{t['endIso'][:19]}] {t['workspace']} | {t['model']} ({len(t['steps'])})" + "".join(
                    f"\n  #{s.get('step', '-')} {s.get('model') or '-':22s} {fmt_tok(s.get('in'))}/{fmt_tok(s.get('cache'))}/{fmt_tok(s.get('out'))}"
                    for s in t["steps"])) for t in out]
            tail = [m for m in store.query_monitor(conn) if (not a.monitor_changes) or m["changed"] or m["events"]][-max(1, a.recent):]
            return _pj(tail) if a.json else [print(f"{m['iso'][:19]} ok={int(m['ok'])} g5={m['g5']:.3f} gw={m['gw']:.3f} c5={m['c5']:.3f} "
                f"cw={m['cw']:.3f} dgw={m['dgw']:+.4f} {' '.join(m['events'])}") for m in tail]
    p = build_dashboard_payload(window="all", recent_n=max(1, a.recent), live=bool(a.live), expand_subagents=bool(a.expand_subagents))
    _pj(p) if a.json else _print_report(p, show_models=bool(a.models))
if __name__ == "__main__":
    (hasattr(sys.stdout, "reconfigure") and sys.stdout.reconfigure(encoding="utf-8", errors="replace")), main()

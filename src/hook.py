#!/usr/bin/env python3
"""Thin fail-open Hook entrypoint for Antigravity PreInvocation / Stop events."""
import contextlib, json, os, sys
(d := os.path.dirname(os.path.realpath(__file__))) not in sys.path and sys.path.insert(0, d)
import collector
def main() -> None:
    with contextlib.suppress(Exception):
        [s.reconfigure(encoding="utf-8", errors="replace") for s in (sys.stdin, sys.stdout)]
    ev = ""
    with contextlib.suppress(Exception):
        p = json.loads(raw) if (raw := sys.stdin.read()).strip() else {}
        ev, es = str(p.get("hookEventName") or ""), os.environ.get("AGY_HOOK_SETTLE_SEC")
        collector.handle_hook_event(p, settle_sec=float(es) if es is not None else 1.2)
    print(json.dumps({"decision": "stop"} if ev == "Stop" else {}), flush=True)
if __name__ == "__main__":
    main()

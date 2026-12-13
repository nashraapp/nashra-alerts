"""One run: read the sources, apply the rules, push what is new, remember what was sent.

State lives in state/state.json (the workflow keeps it on the `state` branch): the forecast taken once an hour,
the keys already pushed (until they expire) and a health record for each source.
"""

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import reports, rules, sources
from .cells import CELLS
from .push import Push

STATE = Path("state/state.json")
FORECAST_EVERY = 60 * 60
HOUR_S = 60 * 60


def parse_time(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def load() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"sent": {}, "forecast": {"fetched": 0, "cells": {}}, "health": {}}


def save(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True))


def episode(event: rules.Event) -> str:
    """Weather keys move with the hour as rain goes on; one push per kind and area until the last one expires.
    Quakes and official warnings are separate events and keep their own keys."""
    if event.kind in ("earthquake", "official"):
        return ""
    return f"episode:{event.key.split(':')[0]}:{event.cell}"  # people's rain reports don't wait for forecast rain


def run(now: int) -> int:
    state = load()
    health = state.setdefault("health", {})
    events: list[rules.Event] = []

    def checked(name: str, fn):
        try:
            result = fn()
            health[name] = {"ok": now, "error": None, "last_error_at": health.get(name, {}).get("last_error_at")}
            return result
        except Exception as e:  # noqa: BLE001 - one source down must not stop the others
            print(f"{name} failed: {e}")
            health[name] = {**health.get(name, {}), "error": str(e)[:200], "last_error_at": now}
            return None

    if now - state["forecast"]["fetched"] >= FORECAST_EVERY:
        cells = checked("open-meteo", lambda: sources.forecast(CELLS))
        if cells is not None:
            state["forecast"] = {"fetched": now, "cells": cells}
    for cell in CELLS:
        hours = state["forecast"]["cells"].get(cell.id, {}).get("hours", [])
        events += rules.weather_events(cell, hours, now)

    quakes = checked("earthquakes", lambda: sources.earthquakes(datetime.fromtimestamp(now, timezone.utc)))
    if quakes:
        events += rules.quake_events(CELLS, quakes, now, parse_time)

    warnings = checked("ema", sources.ema_warnings)
    if warnings:
        events += rules.warning_events(warnings, CELLS, now, parse_time)

    push = Push()
    if not push.dry_run:
        crowd = checked("rain-reports", lambda: reports.recent(push.token, now))
        if crowd:
            events += rules.crowd_events(crowd, now)
        tests = checked("push-tests", lambda: reports.take_push_tests(push.token, now))
        for t in tests or []:
            push.send_to_device(test_event("device", now), t["token"])
        if now - state.get("reports_cleaned", 0) >= HOUR_S:
            if checked("rain-reports-clean", lambda: reports.clean(push.token, now)) is not None:
                state["reports_cleaned"] = now

    sent = {k: v for k, v in state["sent"].items() if v > now}
    new = [e for e in events if e.key not in sent and episode(e) not in sent]
    for event in new:
        # A dry run sends nothing, so it must not mark anything as sent.
        if push.send(event) and not push.dry_run:
            sent[event.key] = event.expires
            if episode(event):
                sent[episode(event)] = event.expires
    state["sent"] = sent
    state["last_run"] = {"at": now, "events": len(events), "pushed": len(new), "dry_run": push.dry_run}
    save(state)
    print(f"{len(events)} events, {len(new)} new, dry_run={push.dry_run}")
    return 0


def test_event(cell: str, now: int) -> rules.Event:
    """A clearly labelled test alert for one area, to check delivery and the app's alert screen end to end."""
    return rules.Event(
        key=f"test:{cell}:{now}",
        cell=cell,
        kind="rain",
        level="alert",
        title_ar="تجربة من نشرة",
        body_ar="ده تنبيه تجريبي للتأكد إن التنبيهات بتوصل؛ مفيش خطر.",
        title_en="Nashra test",
        body_en="This is a test alert to check delivery; there is no hazard.",
        expires=now + 30 * 60,
        source="Nashra test",
    )


if __name__ == "__main__":
    now = int(time.time())
    cell = os.environ.get("TEST_CELL", "").strip()
    if cell:
        ok = Push().send(test_event(cell, now))
        print(f"test alert to {cell}: {'sent' if ok else 'failed'}")
        sys.exit(0 if ok else 1)
    sys.exit(run(now))

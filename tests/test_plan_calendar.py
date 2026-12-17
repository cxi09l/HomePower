"""The plan as calendar events (core/plan_calendar.py, #290)."""
from datetime import datetime, timedelta, timezone

from core.plan_calendar import CHEAP, EVENT, between, current, plan_events

T = datetime(2026, 12, 5, 23, 30, tzinfo=timezone.utc)


def iso(h):
    return (T + timedelta(minutes=30 * h)).isoformat()


PREVIEW = {
    "prices": [{"start": iso(i), "end": iso(i + 1), "cheap": i < 4} for i in range(6)] + [{"start": "junk", "end": iso(9), "cheap": True}],
    # as coord_reports.preview_view gives them: source names the schedule (or a goal), via a charge's energy
    "segments": {"a": [{"start": iso(0), "end": iso(1), "mode": "charge", "power_w": 900, "source": "goal plan", "via": "grid"},
                       {"start": iso(1), "end": iso(2), "mode": "charge", "power_w": 900, "source": "goal plan", "via": "grid"},
                       {"start": iso(2), "end": iso(3), "mode": "auto", "power_w": None, "source": ""},
                       {"start": iso(3), "end": iso(4), "mode": "hold", "power_w": None, "source": ""},
                       {"start": iso(4), "end": "x", "mode": "charge"}],
                 "b": [{"start": iso(0), "end": iso(2), "mode": "charge", "power_w": 0, "source": "schedule Sunny", "via": "solar"},
                       {"start": iso(2), "end": iso(3), "mode": "discharge", "power_w": None, "shared_w": 1500, "source": "schedule Evening", "via": ""},
                       {"start": iso(3), "end": iso(4), "mode": "charge", "power_w": 700, "source": "schedule Top-up", "via": "both"}]},
    "events": [{"start": iso(5), "end": iso(6)}, {"start": iso(6), "end": iso(7)}, {"start": "?", "end": iso(7)}],
}


def test_events():
    ev = plan_events(PREVIEW, {"a": "A"})
    got = [(e.summary, e.start, e.end) for e in ev]
    assert (CHEAP, T, T + timedelta(hours=2)) in got
    assert ("A: charge", T, T + timedelta(hours=1)) in got and ("A: hold", T + timedelta(hours=1.5), T + timedelta(hours=2)) in got
    assert (EVENT, T + timedelta(hours=2.5), T + timedelta(hours=3.5)) in got
    d = {e.summary: e.description for e in ev}
    assert d["A: charge"] == "A is planned to charge at 900 W (for a goal)"
    assert d["b: discharge"] == "b is planned to discharge (its share of 1500 W) (schedule Evening)"
    b_charges = sorted(e.description for e in ev if e.summary == "b: charge")
    assert b_charges == ["b is planned to charge at 700 W from solar and the grid (schedule Top-up)",
                         "b is planned to charge from spare solar only (schedule Sunny)"], b_charges
    assert len({e.uid for e in ev}) == len(ev) and ev == sorted(ev, key=lambda e: (e.start, e.summary))
    assert plan_events({}, {}) == []


def test_between_and_current():
    ev = plan_events(PREVIEW, {})
    assert {e.summary for e in between(ev, T + timedelta(hours=2.5), T + timedelta(hours=3))} == {EVENT}
    assert current(ev, T + timedelta(minutes=10)).summary == "a: charge"          # the soonest to end of those running
    assert current(ev, T + timedelta(hours=2.2)).summary == EVENT                  # nothing running: the next one
    assert current(ev, T + timedelta(hours=9)) is None


def test_cheap_window_without_prices():
    # a "price now" sensor: one priced half-hour, but the cheap window's half-hours are known (#584); both run together
    pv = {"prices": [{"start": iso(0), "end": iso(1), "cheap": True}],
          "cheap": [{"start": iso(i), "end": iso(i + 1)} for i in range(0, 16)] + [{"start": "bad", "end": iso(1)}]}
    ev = [(e.summary, e.start, e.end) for e in plan_events(pv, {})]
    assert ev == [(CHEAP, T, T + timedelta(hours=8))], ev
    assert plan_events({"cheap": None}, {}) == []

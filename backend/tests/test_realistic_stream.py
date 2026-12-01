"""
The simulated stream must move at physical rates: traffic follows the clock,
temperatures drift instead of jumping, health only creeps, and every lift's
car position is available live.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

from elevcare_ml import simulator as S
from elevcare_ml import traffic as T

from app.services.ingestion import smooth_prediction
from app.services.lift_motion import Car, LiftMotion, run_position_m, run_time_s
from app.services.simulated_source import SimulatedSource

# 2026-11-30 is a Monday. 04:00 UTC = 09:30 IST (office up-peak), 21:30 UTC = 03:00 IST.
PEAK = datetime(2026, 11, 30, 4, 0, tzinfo=timezone.utc)
NIGHT = datetime(2026, 11, 30, 21, 30, tzinfo=timezone.utc)


def test_traffic_profile_keeps_the_weekly_average_and_follows_the_clock():
    for kind in T.USAGE_KINDS:
        week = T.expected_trips(700, kind, datetime(2026, 11, 30, tzinfo=timezone.utc) - T.LOCAL_UTC_OFFSET, 24 * 7)
        assert abs(week / 7 - 700) < 700 * 0.02, kind
    assert T.demand("office", PEAK) > 20 * T.demand("office", NIGHT)
    saturday = PEAK + timedelta(days=5)
    assert T.demand("office", saturday) < 0.5 * T.demand("office", PEAK)


def test_run_profile_is_continuous_and_ends_at_the_target():
    dist, v = 10 * 3.2, 1.75
    total = run_time_s(dist, v)
    xs = [run_position_m(t, dist, v) for t in np.linspace(0, total, 400)]
    assert xs[0] == 0 and abs(xs[-1] - dist) < 1e-9
    assert all(b >= a - 1e-9 for a, b in zip(xs, xs[1:]))
    # max step between frames stays below what the rated speed allows
    assert max(b - a for a, b in zip(xs, xs[1:])) <= v * total / 399 + 1e-6


def _simulate(motion: LiftMotion, start: datetime, seconds: float) -> list[dict]:
    clock = [0.0]
    motion.clock = lambda: clock[0]
    for c in motion.cars.values():
        c.since = 0.0
    events = []
    dt = 0.5
    for i in range(int(seconds / dt)):
        clock[0] += dt
        events += motion.step(dt, clock[0], start + timedelta(seconds=clock[0]))
    return events


def test_cars_are_busy_at_the_peak_and_parked_at_night():
    def fleet(seed):
        m = LiftMotion(seed=seed)
        m.cars = {"a": Car("a", 14, 1.75, 620, "office")}
        return m

    busy = fleet(1)
    events = _simulate(busy, PEAK, 1800)
    trips = busy.cars["a"].total_trips
    expected = T.expected_trips(620, "office", PEAK, 0.5)
    assert 0.5 * expected < trips < 1.5 * expected
    for ev in events:
        assert 0 <= ev["floor"] <= 13 and 0 <= ev["target"] <= 13
        assert ev["state"] in ("idle", "moving", "doors")

    quiet = fleet(2)
    _simulate(quiet, NIGHT, 1800)
    assert quiet.cars["a"].total_trips < 4


def _source(seed=5):
    rng = np.random.default_rng(seed)
    src = SimulatedSource(db=None, seed=seed)
    for ctype in ("rope", "traction"):
        prof = S.random_profiles(ctype, 1, rng, trips_per_day=600)
        src.units[f"elv-x-{ctype}"] = (prof, S.initial_state(prof, rng, damage=0.3))
    src.usage["elv-x"] = "office"
    return src


def test_live_readings_drift_instead_of_jumping():
    src = _source()
    t = PEAK
    temps, tensions = [], []
    for _ in range(120):  # ten minutes at a 5 s cadence
        rs = src.generate(t, 5 / 3600, 5 / 60, "real-time")
        t += timedelta(seconds=5)
        trac = next(r for r in rs if r.component_id.endswith("traction"))
        temps.append(trac.temperature)
        tensions.append(trac.tension)
    steps = np.abs(np.diff(temps))
    assert steps.max() < 0.3          # was +/-0.6 C of fresh noise per sample
    assert np.ptp(temps) < 2.0        # ten minutes cannot move a motor's temperature much
    assert np.abs(np.diff(tensions)).mean() < 0.15


def test_wear_only_accrues_with_trips():
    src = _source()
    _, state = src.units["elv-x-rope"]
    d0 = float(state.damage[0])
    src.generate(NIGHT, 5 / 3600, 5 / 60, "real-time", live_trips={"elv-x": 0})
    assert float(state.damage[0]) == d0
    src.generate(NIGHT, 5 / 3600, 5 / 60, "real-time", live_trips={"elv-x": 3})
    assert float(state.damage[0]) > d0


def test_health_is_smoothed_unless_the_status_changes():
    ts = PEAK
    comp = {"last_reading_at": ts - timedelta(seconds=5), "status": "good",
            "health_score": 90.0, "failure_probability": 2.0, "rul_days": 900.0}
    pred = {"status": "good", "health_score": 80.0, "failure_probability": 6.0, "rul_days": 700.0}
    smooth_prediction(pred, comp, ts)
    assert 89.9 < pred["health_score"] < 90.0
    assert 2.0 < pred["failure_probability"] < 2.01

    pred = {"status": "medium", "health_score": 60.0, "failure_probability": 20.0, "rul_days": 120.0}
    smooth_prediction(pred, comp, ts)
    assert pred["health_score"] == 60.0


def test_motion_endpoint_lists_every_lift(client, admin):
    r = client.get("/elevators/motion", headers=admin)
    assert r.status_code == 200
    body = r.json()
    assert body["live"] is True
    ids = {e["id"] for e in client.get("/elevators", headers=admin).json()}
    assert {m["elevator_id"] for m in body["lifts"]} == ids
    for m in body["lifts"]:
        assert m["state"] in ("idle", "moving", "doors")
        assert 0 <= m["position"] <= m["floors"] - 1

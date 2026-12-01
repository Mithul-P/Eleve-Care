"""
Live car motion for every lift: where the car is, which way it is going and
how full it is - driven by the building's time-of-day traffic.

Each lift is a small state machine running on the wall clock:

    idle  --call-->  moving (trapezoidal speed profile)  -->  doors (open, dwell, close)  --> next call or idle

Calls arrive as a Poisson process at the traffic model's hourly rate, so a
lift is busy at the morning peak and stands idle at 3 AM. Every run is one
trip on the trip counter, and the passenger load of the run feeds the rope
tension and motor current the simulator reports.

Only state *changes* are broadcast (`lift_motion` events, a few per minute per
lift); dashboards interpolate the car's position between them with the same
speed profile, so the animation is smooth and cheap.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from elevcare_ml import traffic as T

from ..db import utcnow
from .broadcaster import broadcaster

log = logging.getLogger(__name__)

FLOOR_HEIGHT_M = 3.2
ACCEL_MPS2 = 0.8          # typical comfortable acceleration/deceleration for passenger lifts
DOOR_CYCLE_S = 8.0        # open ~2.5 s, passengers ~3 s, close ~2.5 s
MAX_QUEUED_CALLS = 6
TICK_S = 0.5


def run_time_s(distance_m: float, vmax: float, accel: float = ACCEL_MPS2) -> float:
    """Travel time over `distance_m` with a trapezoidal (or triangular) speed profile."""
    if distance_m <= 0:
        return 0.0
    if distance_m >= vmax * vmax / accel:
        return distance_m / vmax + vmax / accel
    return 2.0 * math.sqrt(distance_m / accel)


def run_position_m(t: float, distance_m: float, vmax: float, accel: float = ACCEL_MPS2) -> float:
    """Distance covered `t` seconds into a run (same profile the dashboard uses)."""
    total = run_time_s(distance_m, vmax, accel)
    if t <= 0:
        return 0.0
    if t >= total:
        return distance_m
    v = min(vmax, math.sqrt(distance_m * accel))   # peak speed reached
    ta = v / accel
    if t < ta:
        return 0.5 * accel * t * t
    if t > total - ta:
        r = total - t
        return distance_m - 0.5 * accel * r * r
    return 0.5 * accel * ta * ta + v * (t - ta)


@dataclass
class Car:
    elevator_id: str
    floors: int
    speed_mps: float
    trips_per_day: float
    usage: str
    state: str = "idle"           # idle | moving | doors
    floor: int = 0                # current floor (departure floor while moving)
    target: int = 0
    since: float = 0.0            # monotonic time the current state began
    duration: float = 0.0         # seconds the current state lasts (0 = open-ended)
    load_pct: float = 0.0         # passenger load, % of rated capacity
    queued: int = 0
    trips: int = 0                # runs completed since the last take_trips()
    total_trips: int = 0
    last_load_pct: float = 30.0   # load of the most recent run (what the sensors last saw)
    extra: dict = field(default_factory=dict)

    def snapshot(self, now: float) -> dict:
        elapsed = max(0.0, now - self.since)
        moving = self.state == "moving"
        return {
            "elevator_id": self.elevator_id,
            "state": self.state,
            "floor": self.floor,
            "target": self.target,
            "direction": ("up" if self.target > self.floor else "down") if moving else "idle",
            "elapsed_s": round(elapsed, 2),
            "duration_s": round(self.duration, 2),
            "floors": self.floors,
            "speed_mps": self.speed_mps,
            "accel_mps2": ACCEL_MPS2,
            "floor_height_m": FLOOR_HEIGHT_M,
            "load_pct": round(self.load_pct, 0) if moving else 0,
            "queued": self.queued,
            "position": round(self.position(now), 3),
        }

    def position(self, now: float) -> float:
        """Car position in floors (fractional while moving)."""
        if self.state != "moving":
            return float(self.floor)
        dist = abs(self.target - self.floor) * FLOOR_HEIGHT_M
        s = run_position_m(now - self.since, dist, self.speed_mps)
        return self.floor + math.copysign(s / FLOOR_HEIGHT_M, self.target - self.floor)


def infer_usage(elevator: dict) -> str:
    """Traffic pattern of a lift: the stored `usage`, else a guess from the building name."""
    if elevator.get("usage") in T.USAGE_KINDS:
        return elevator["usage"]
    b = f"{elevator.get('building', '')} {elevator.get('name', '')}".lower()
    if any(w in b for w in ("mall", "market", "shopping", "plaza")):
        return "mall"
    if any(w in b for w in ("residen", "apartment", "homes", "flats", "villa")):
        return "residential"
    return "office"


class LiftMotion:
    """Runs every lift's car on the wall clock and broadcasts state changes."""

    def __init__(self, seed: int | None = None, clock=time.monotonic, wall=utcnow) -> None:
        self.cars: dict[str, Car] = {}
        self.rng = np.random.default_rng(seed)
        self.clock = clock
        self.wall = wall
        self._task: asyncio.Task | None = None
        self.running = False

    # ------------------------------------------------------------------ setup
    async def load(self, db) -> None:
        cars = {}
        async for e in db.elevators.find({}):
            eid = e["_id"]
            old = self.cars.get(eid)
            floors = max(2, int(e.get("floors") or 10))
            car = Car(eid, floors, float(e.get("speed_mps") or 1.0), float(e.get("trips_per_day") or 400),
                      infer_usage(e))
            if old:  # keep the car where it is across reloads
                car.state, car.floor, car.target, car.since, car.duration = old.state, min(old.floor, floors - 1), min(old.target, floors - 1), old.since, old.duration
                car.load_pct, car.last_load_pct, car.total_trips = old.load_pct, old.last_load_pct, old.total_trips
            else:
                car.floor = car.target = int(self.rng.integers(0, floors)) if self.rng.random() < 0.6 else 0
                car.since = self.clock()
            cars[eid] = car
        self.cars = cars

    async def start(self, db) -> None:
        await self.load(db)
        self.running = True
        self._task = asyncio.create_task(self._loop(), name="lift-motion")
        log.info("Lift motion started for %d lifts", len(self.cars))

    async def stop(self) -> None:
        self.running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    # ------------------------------------------------------------------ API
    def snapshot(self) -> list[dict]:
        now = self.clock()
        return [c.snapshot(now) for c in self.cars.values()]

    def take_trips(self) -> dict[str, int]:
        """Runs completed per lift since the last call (feeds the simulator's trip counters)."""
        out = {eid: c.trips for eid, c in self.cars.items()}
        for c in self.cars.values():
            c.trips = 0
        return out

    def car_load(self, elevator_id: str) -> float | None:
        """Passenger load (% of capacity) the load cells currently see; None if the lift is unknown."""
        c = self.cars.get(elevator_id)
        if c is None:
            return None
        return c.load_pct if c.state == "moving" else c.last_load_pct

    def car_speed(self, elevator_id: str) -> float | None:
        c = self.cars.get(elevator_id)
        if c is None:
            return None
        if c.state != "moving":
            return 0.0
        now = self.clock()
        dt = 0.25
        return round(abs(c.position(now + dt) - c.position(now - dt)) * FLOOR_HEIGHT_M / (2 * dt), 2)

    # ------------------------------------------------------------------ simulation
    async def _loop(self) -> None:
        prev = self.clock()
        while self.running:
            await asyncio.sleep(TICK_S)
            now = self.clock()
            try:
                for ev in self.step(now - prev, now, self.wall()):
                    await broadcaster.publish("lift_motion", ev)
            except Exception:  # never let the animation feed take the server down
                log.exception("lift motion step failed")
            prev = now

    def step(self, dt: float, now: float, wall: datetime) -> list[dict]:
        """Advance every car by dt seconds. Returns the state-change events."""
        events = []
        for c in self.cars.values():
            rate_per_s = T.trips_rate_per_hour(c.trips_per_day, c.usage, wall) / 3600.0
            if dt > 0 and rate_per_s > 0:
                c.queued = min(MAX_QUEUED_CALLS, c.queued + int(self.rng.poisson(rate_per_s * dt)))
            changed = False
            # a long dt (e.g. the event loop was busy) may finish several states
            for _ in range(4):
                if c.state == "moving" and now - c.since >= c.duration:
                    c.since += c.duration
                    c.floor = c.target
                    c.state, c.duration = "doors", DOOR_CYCLE_S
                    c.trips += 1
                    c.total_trips += 1
                    c.last_load_pct = c.load_pct
                    changed = True
                elif c.state == "doors" and now - c.since >= c.duration:
                    c.since += c.duration
                    c.state, c.duration = "idle", 0.0
                    changed = True
                elif c.state == "idle" and c.queued > 0:
                    self._depart(c, now, wall)
                    changed = True
                else:
                    break
            if changed:
                events.append(c.snapshot(now))
        return events

    def _depart(self, c: Car, now: float, wall: datetime) -> None:
        c.queued -= 1
        dest = self._destination(c, wall)
        c.state, c.target, c.since = "moving", dest, now
        c.duration = run_time_s(abs(dest - c.floor) * FLOOR_HEIGHT_M, c.speed_mps)
        busy = T.busyness(c.usage, wall)
        # fuller cars at the peaks; Beta keeps it within 0-100 %
        mean = 0.12 + 0.5 * busy
        k = 6.0
        c.load_pct = float(np.clip(self.rng.beta(mean * k, (1 - mean) * k) * 100.0, 0.0, 100.0))

    def _destination(self, c: Car, wall: datetime) -> int:
        top = c.floors - 1
        if c.floor == 0:
            return int(self.rng.integers(1, top + 1))
        if self.rng.random() < T.to_lobby_share(c.usage, wall):
            return 0
        d = int(self.rng.integers(0, top))   # any other floor
        return d if d < c.floor else d + 1


def load_factor_from_pct(load_pct: float) -> float:
    """Map car load (% of capacity) to the simulator's load factor around nominal.

    The ML models were trained on loads within a few percent of nominal, so the
    live stream keeps that band: an empty car reads ~4 % below nominal and a
    full one ~5 % above.
    """
    z = (load_pct - 40.0) / 20.0
    return 1.0 + 0.02 * max(-2.0, min(2.5, z))

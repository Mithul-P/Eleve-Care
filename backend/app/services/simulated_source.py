"""
Simulated sensor source. Holds each component's hidden degradation state
(persisted in `simulator_state`) and emits SensorReadings via the physics
simulator in /ml. Replace with a real gateway source later - it only has to
produce `SensorReading` objects.

The readings follow physical rates rather than fresh random numbers each time:

* trips follow the building's time-of-day traffic (or, live, the real runs of
  the car-motion model), so wear only builds up while the lift is used;
* temperature has thermal mass - it drifts towards its target with a time
  constant of tens of minutes instead of jumping every sample;
* passenger load (which moves rope tension and motor current) changes per run,
  not per sample, and sensor noise is that of a real transducer.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

import math

import numpy as np

from elevcare_ml import simulator as S
from elevcare_ml import traffic as T

from ..db import as_utc
from .ingestion import SensorReading

log = logging.getLogger(__name__)


# Thermal time constant (minutes) of each component's temperature sensor + mass.
THERMAL_TAU_MIN = {"rope": 40.0, "sheave": 30.0, "bearing": 25.0, "traction": 20.0}
TEMP_SENSOR_NOISE_C = 0.05      # RTD / thermocouple resolution-level noise
CURRENT_SENSOR_NOISE_A = 0.05   # current transducer noise (averaged over a run)
LOAD_TAU_MIN = 10.0             # how long a "typical load" persists when no car model is attached


def elevator_of(component_id: str) -> str:
    return component_id.rsplit("-", 1)[0]


class SimulatedSource:
    name = "simulator"

    def __init__(self, db, seed: int | None = None) -> None:
        self.db = db
        self.rng = np.random.default_rng(seed)
        self.units: dict[str, tuple[S.Profile, S.State]] = {}
        self.usage: dict[str, str] = {}          # elevator_id -> office | residential | mall
        self.motion = None                       # LiftMotion (live car positions), when running
        self._temp: dict[str, float] = {}        # filtered temperature per component
        self._load_z: dict[str, float] = {}      # slowly varying load (standard units) per elevator
        self._live_trips: dict[str, int] | None = None

    async def load(self) -> None:
        self.units = {}
        async for doc in self.db.simulator_state.find({}):
            self.units[doc["_id"]] = S.from_doc(doc)
        from .lift_motion import infer_usage
        async for e in self.db.elevators.find({}, {"usage": 1, "building": 1, "name": 1}):
            self.usage[e["_id"]] = infer_usage(e)
        log.info("Simulator loaded %d component states", len(self.units))

    def _trips(self, cid: str, prof: S.Profile, ts_end: datetime, dt_h: float) -> float:
        eid = elevator_of(cid)
        if self._live_trips is not None and eid in self._live_trips:
            return float(self._live_trips[eid])
        expected = T.expected_trips(float(prof.trips_per_day[0]), self.usage.get(eid, "office"),
                                    ts_end - timedelta(hours=dt_h), dt_h)
        if expected < 20:  # short intervals: whole runs, Poisson distributed
            return float(self.rng.poisson(expected))
        return max(0.0, expected * self.rng.normal(1.0, 0.1))

    def _load(self, eid: str, dt_h: float) -> float:
        if self.motion is not None:
            pct = self.motion.car_load(eid)
            if pct is not None:
                from .lift_motion import load_factor_from_pct
                return load_factor_from_pct(pct)
        # Ornstein-Uhlenbeck: correlated over ~LOAD_TAU_MIN, independent across hours
        a = math.exp(-dt_h * 60.0 / LOAD_TAU_MIN)
        z = self._load_z.get(eid)
        z = float(self.rng.normal()) if z is None else a * z + math.sqrt(1 - a * a) * float(self.rng.normal())
        self._load_z[eid] = z
        return 1.0 + 0.02 * z

    async def save(self) -> None:
        for cid, (prof, state) in self.units.items():
            await self.db.simulator_state.update_one({"_id": cid}, {"$set": S.to_doc(prof, state)}, upsert=True)

    def _reading(self, cid: str, ts: datetime, mode: str, dt_h: float, load: float) -> SensorReading:
        prof, state = self.units[cid]
        obs = S.observe(prof, state, T.local_hour(ts), self.rng, load=load,
                        temp_noise=0.0, current_noise=CURRENT_SENSOR_NOISE_A)
        # first-order thermal lag towards the physical target temperature
        target = float(obs["temperature"][0])
        prev = self._temp.get(cid)
        a = 1.0 - math.exp(-dt_h * 60.0 / THERMAL_TAU_MIN.get(prof.component_type, 30.0))
        temp = target if prev is None else prev + a * (target - prev)
        self._temp[cid] = temp
        return SensorReading(
            component_id=cid,
            timestamp=ts,
            tension=float(obs["tension"][0]),
            rope_tensions=[float(x) for x in obs["rope_tensions"][0]] if prof.component_type == "rope" else None,
            vibration_waveform=[float(x) for x in obs["vibration_waveform"][0]],
            motor_current=float(obs["motor_current"][0]),
            temperature=temp + float(self.rng.normal(0.0, TEMP_SENSOR_NOISE_C)),
            cycle_count=float(obs["cycle_count"][0]),
            mode=mode,
        )

    def generate(self, start: datetime, hours: float, step_minutes: float, mode: str,
                 live_trips: dict[str, int] | None = None) -> list[SensorReading]:
        """
        Advance every unit over (start, start+hours], one reading per step.
        `live_trips` (runs per elevator from the car-motion model) replaces the
        traffic-model trip count; only meaningful for a single step.
        """
        start = as_utc(start)
        steps = max(1, int(round(hours * 60 / step_minutes)))
        dt_h = hours / steps
        self._live_trips = live_trips if steps == 1 else None
        out: list[SensorReading] = []
        try:
            for i in range(1, steps + 1):
                ts = start + timedelta(hours=dt_h * i)
                loads: dict[str, float] = {}
                trips: dict[str, float] = {}
                for cid, (prof, state) in self.units.items():
                    eid = elevator_of(cid)
                    if eid not in loads:
                        loads[eid] = self._load(eid, dt_h)
                        # all four components of a lift see the same runs
                        trips[eid] = self._trips(cid, prof, ts, dt_h)
                    S.advance(prof, state, dt_h, self.rng, trips=trips[eid])
                    out.append(self._reading(cid, ts, mode, dt_h, loads[eid]))
        finally:
            self._live_trips = None
        return out

    def advance_silently(self, hours: float, end: datetime | None = None) -> None:
        """Degrade units over a period with no readings (e.g. server downtime)."""
        step = 6.0
        remaining = hours
        t = as_utc(end) - timedelta(hours=hours) if end else None
        while remaining > 1e-6:
            dt = min(step, remaining)
            if t is not None:
                t += timedelta(hours=dt)
            for cid, (prof, state) in self.units.items():
                trips = None
                if t is not None:
                    trips = T.expected_trips(float(prof.trips_per_day[0]), self.usage.get(elevator_of(cid), "office"),
                                             t - timedelta(hours=dt), dt)
                S.advance(prof, state, dt, self.rng, trips=trips)
            remaining -= dt
        self._temp.clear()

    async def on_maintenance(self, component_id: str, kind: str) -> None:
        if kind != "replacement" or component_id not in self.units:
            return
        prof, state = self.units[component_id]
        S.apply_maintenance(prof, state, 0)
        await self.db.simulator_state.update_one(
            {"_id": component_id}, {"$set": S.to_doc(prof, state)}, upsert=True)

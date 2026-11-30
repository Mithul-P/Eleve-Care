"""
Building traffic: how busy a lift is at each hour of the local day.

Real lifts are not used at a constant rate. An office tower has a morning
up-peak, a lunch peak and an evening down-peak and is nearly empty at night
and at weekends; a residential block peaks before work and in the evening; a
mall is busiest in the late afternoon and evening. The simulator uses these
profiles so trip counts, wear and passenger load follow the clock.

Profiles are normalised so that a lift's *average* day (over a whole week)
makes exactly its `trips_per_day`. That keeps wear rates, which are calibrated
on trips per day, unchanged on average.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

# The demo fleet is in India: local time is IST (UTC+05:30).
LOCAL_UTC_OFFSET = timedelta(hours=5, minutes=30)

# Relative demand for each local hour 0..23 (weekday).
_RAW = {
    "office": [0.03, 0.02, 0.02, 0.02, 0.03, 0.05, 0.12, 0.5, 2.2, 3.2, 1.8, 1.2,
               1.6, 2.4, 1.5, 1.1, 1.2, 1.9, 2.6, 1.5, 0.6, 0.3, 0.15, 0.08],
    "residential": [0.08, 0.05, 0.04, 0.04, 0.06, 0.25, 0.9, 1.8, 2.2, 1.5, 0.9, 0.8,
                    0.9, 0.9, 0.7, 0.8, 1.0, 1.4, 1.9, 2.2, 2.0, 1.4, 0.7, 0.3],
    "mall": [0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.04, 0.08, 0.12, 0.3, 0.7, 1.3,
             1.8, 2.0, 1.8, 1.7, 1.9, 2.3, 2.8, 2.9, 2.5, 1.4, 0.4, 0.1],
}
# Saturday/Sunday demand relative to a weekday.
_WEEKEND = {"office": 0.3, "residential": 1.1, "mall": 1.4}
# Share of runs from an upper floor that head back to the lobby, by local hour
# (offices empty towards the lobby in the evening, homes in the morning).
_TO_LOBBY = {
    "office": [0.5] * 7 + [0.2, 0.15, 0.2, 0.4, 0.5, 0.65, 0.5, 0.45, 0.5, 0.6, 0.8, 0.85, 0.8, 0.7, 0.6, 0.5, 0.5],
    "residential": [0.4] * 6 + [0.7, 0.85, 0.85, 0.7, 0.55, 0.5, 0.5, 0.5, 0.5, 0.45, 0.4, 0.3, 0.25, 0.3, 0.35, 0.4, 0.4, 0.4],
    "mall": [0.5] * 24,
}

USAGE_KINDS = tuple(_RAW)


def _normalised(kind: str) -> tuple[np.ndarray, float, float]:
    raw = np.asarray(_RAW[kind], dtype=float)
    weekday_mean = raw.mean()
    weekend = _WEEKEND[kind]
    # scale so the mean over a 7-day week is 1.0
    week_mean = weekday_mean * (5 + 2 * weekend) / 7.0
    return raw / week_mean, 1.0, weekend


_PROFILES = {k: _normalised(k) for k in _RAW}


def local_time(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc) + LOCAL_UTC_OFFSET


def local_hour(ts: datetime) -> float:
    lt = local_time(ts)
    return lt.hour + lt.minute / 60.0 + lt.second / 3600.0


def demand(kind: str, ts: datetime) -> float:
    """Relative demand at `ts` (1.0 = the lift's weekly average rate). Smooth between hours."""
    prof, weekday, weekend = _PROFILES.get(kind, _PROFILES["office"])
    lt = local_time(ts)
    h = lt.hour + lt.minute / 60.0 - 0.5          # value of hour k sits at k:30
    k0 = int(np.floor(h)) % 24
    frac = h - np.floor(h)
    v = prof[k0] * (1 - frac) + prof[(k0 + 1) % 24] * frac
    return float(v * (weekend if lt.weekday() >= 5 else weekday))


def peak_demand(kind: str) -> float:
    return float(_PROFILES.get(kind, _PROFILES["office"])[0].max())


def trips_rate_per_hour(trips_per_day: float, kind: str, ts: datetime) -> float:
    return trips_per_day / 24.0 * demand(kind, ts)


def expected_trips(trips_per_day: float, kind: str, start: datetime, hours: float) -> float:
    """Trips expected in (start, start+hours], integrating the daily profile."""
    if hours <= 0:
        return 0.0
    n = max(1, int(np.ceil(hours * 4)))  # 15-minute midpoints
    dt = hours / n
    total = 0.0
    for i in range(n):
        total += trips_rate_per_hour(trips_per_day, kind, start + timedelta(hours=dt * (i + 0.5))) * dt
    return total


def to_lobby_share(kind: str, ts: datetime) -> float:
    return float(_TO_LOBBY.get(kind, _TO_LOBBY["office"])[local_time(ts).hour])


def busyness(kind: str, ts: datetime) -> float:
    """0 (empty building) .. 1 (peak hour)."""
    return float(np.clip(demand(kind, ts) / peak_demand(kind), 0.0, 1.0))

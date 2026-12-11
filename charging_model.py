from __future__ import annotations

import math

import config
from models import ChargingPoint, Station, Vehicle


def energy_needed(v: Vehicle) -> float:
    """Return energy (kWh) required to charge vehicle v to soc_target, never negative."""
    return max(0.0, v.battery_kwh * (v.soc_target - v.soc_now))


def effective_kw(point: ChargingPoint, v: Vehicle, share_kw: float) -> float:
    """Return effective charging power (kW) capped by point, vehicle, and allocated share."""
    return max(0.0, min(point.max_kw, v.max_kw, share_kw))


def charge_time(v: Vehicle, power_kw: float) -> float:
    """Return charging duration (minutes) using the two-stage SoC taper curve."""
    if power_kw <= 0.0:
        return float("inf")
    if v.soc_target <= v.soc_now:
        return 0.0

    taper_soc = config.TAPER_START_SOC
    fast_soc = max(0.0, min(v.soc_target, taper_soc) - v.soc_now)
    slow_soc = max(0.0, v.soc_target - max(v.soc_now, taper_soc))

    fast_kwh = v.battery_kwh * fast_soc
    slow_kwh = v.battery_kwh * slow_soc

    fast_minutes = (fast_kwh / power_kw) * 60.0
    if slow_kwh > 0.0:
        taper_kw = power_kw * config.TAPER_POWER_FACTOR
        if taper_kw <= 0.0:
            return float("inf")
        slow_minutes = (slow_kwh / taper_kw) * 60.0
    else:
        slow_minutes = 0.0

    return fast_minutes + slow_minutes


def eta(v: Vehicle, station: Station) -> float:
    """Return travel time (minutes) from vehicle v's current position to station."""
    dist_km = math.hypot(station.x - v.x, station.y - v.y)
    return (dist_km / config.AVG_SPEED_KMH) * 60.0


if __name__ == "__main__":
    v_linear = Vehicle(
        vid="V1",
        battery_kwh=50.0,
        soc_now=0.2,
        soc_target=0.6,
        max_kw=22.0,
        connector="AC",
        arrival=100.0,
        deadline=300.0,
        x=0.0,
        y=0.0,
    )
    assert math.isclose(energy_needed(v_linear), 20.0, rel_tol=1e-9)

    v_full = Vehicle(
        vid="V2",
        battery_kwh=50.0,
        soc_now=0.9,
        soc_target=0.8,
        max_kw=22.0,
        connector="AC",
        arrival=100.0,
        deadline=300.0,
    )
    assert energy_needed(v_full) == 0.0
    assert charge_time(v_full, 22.0) == 0.0

    point = ChargingPoint(pid="S1P1", max_kw=22.0, connector="AC")
    assert effective_kw(point, v_linear, 15.0) == 15.0
    assert effective_kw(point, v_linear, 30.0) == 22.0

    # Linear vs taper charge_time comparison
    t_linear = charge_time(v_linear, 20.0)
    assert math.isclose(t_linear, 60.0, rel_tol=1e-9)

    v_taper = Vehicle(
        vid="V3",
        battery_kwh=50.0,
        soc_now=0.2,
        soc_target=0.9,
        max_kw=50.0,
        connector="DC",
        arrival=100.0,
        deadline=300.0,
    )
    # 30 kWh @ 25 kW (72 min) + 5 kWh @ 12.5 kW (24 min) = 96 min (> 84 min linear)
    t_taper = charge_time(v_taper, 25.0)
    t_no_taper = (energy_needed(v_taper) / 25.0) * 60.0
    assert math.isclose(t_taper, 96.0, rel_tol=1e-9)
    assert t_taper > t_no_taper

    # Already above taper start (0.85 -> 0.95): 5 kWh @ 12.5 kW = 24 min
    v_high = Vehicle(
        vid="V4",
        battery_kwh=50.0,
        soc_now=0.85,
        soc_target=0.95,
        max_kw=50.0,
        connector="DC",
        arrival=100.0,
        deadline=300.0,
    )
    assert math.isclose(charge_time(v_high, 25.0), 24.0, rel_tol=1e-9)
    assert charge_time(v_taper, 0.0) == float("inf")
    assert charge_time(v_taper, -5.0) == float("inf")

    station = Station(sid="S1", x=3.0, y=4.0, site_cap_kw=30.0, points=[point])
    assert math.isclose(eta(v_linear, station), 7.5, rel_tol=1e-9)

    print("charging_model.py self-tests passed.")
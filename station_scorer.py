from __future__ import annotations

import heapq
import os
import sys
from typing import Optional

_STUBS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_stubs")
if __name__ == "__main__" and os.path.isdir(_STUBS) and _STUBS not in sys.path:
    sys.path.insert(0, _STUBS)

import charging_model
import tariff
from config import SCORE_WEIGHTS, TAPER_POWER_FACTOR, TAPER_START_SOC, URGENT_BONUS
from models import ChargingPoint, Reservation, ScoreResult, Station, Vehicle
from queue_policies import order_queue


def _estimate_duration(
    r: Reservation,
    station: Station,
    point: ChargingPoint,
    vehicles_by_id: dict[str, Vehicle],
) -> float:
    """Return expected charging duration in minutes for a queued reservation."""
    if r.expected_end > r.expected_start:
        return r.expected_end - r.expected_start
    rv = vehicles_by_id[r.vid]
    online_count = max(1, sum(1 for p in station.points if p.online))
    share_kw = min(station.site_cap_kw / online_count, point.max_kw)
    eff_kw = charging_model.effective_kw(point, rv, share_kw)
    return charging_model.charge_time(rv, eff_kw)


def _unmet_energy(
    v: Vehicle,
    start: float,
    finish: float,
    eff_kw: float,
    needed_kwh: float,
) -> float:
    """Return kWh not deliverable before the vehicle's deadline."""
    if finish <= v.deadline or needed_kwh <= 0.0:
        return 0.0
    avail_min = max(0.0, v.deadline - start)
    if avail_min <= 0.0 or eff_kw <= 0.0:
        return needed_kwh

    if v.soc_now >= TAPER_START_SOC:
        delivered = avail_min * (eff_kw * TAPER_POWER_FACTOR / 60.0)
    else:
        taper_soc = min(v.soc_target, TAPER_START_SOC)
        e_fast = max(0.0, (taper_soc - v.soc_now) * v.battery_kwh)
        t_fast = (e_fast / eff_kw) * 60.0
        if avail_min <= t_fast:
            delivered = avail_min * (eff_kw / 60.0)
        else:
            delivered = e_fast + (avail_min - t_fast) * (eff_kw * TAPER_POWER_FACTOR / 60.0)

    return max(0.0, needed_kwh - min(needed_kwh, delivered))


def _current_station_load(
    station: Station,
    vehicles_by_id: dict[str, Vehicle],
) -> float:
    """Estimate current active load in kW at the station."""
    raw_load = 0.0
    for pt in station.points:
        if not pt.online or pt.current_vid is None:
            continue
        active_v = vehicles_by_id.get(pt.current_vid)
        if active_v is not None:
            raw_load += min(pt.max_kw, active_v.max_kw)
        else:
            raw_load += pt.max_kw
    return min(station.site_cap_kw, raw_load)


def predict_wait(
    station: Station,
    v: Vehicle,
    arrival_time: float,
    vehicles_by_id: dict[str, Vehicle],
    policy: str,
) -> float:
    """Predict waiting time in minutes at station for vehicle v arriving at arrival_time."""
    compat = [p for p in station.points if p.is_compatible(v)]
    if not compat:
        return float("inf")

    heap: list[tuple[float, int, ChargingPoint]] = [
        (max(p.busy_until, arrival_time), idx, p)
        for idx, p in enumerate(compat)
    ]
    heapq.heapify(heap)

    queued = [
        r for r in station.queue
        if r.vid != v.vid
        and r.status in ("PENDING", "ACTIVE")
        and r.vid in vehicles_by_id
        and vehicles_by_id[r.vid].connector == v.connector
    ]
    ordered = order_queue(queued, vehicles_by_id, policy, arrival_time)

    for r in ordered:
        free_t, idx, pt = heapq.heappop(heap)
        dur = _estimate_duration(r, station, pt, vehicles_by_id)
        heapq.heappush(heap, (free_t + dur, idx, pt))

    start_of_v = heap[0][0]
    return max(0.0, start_of_v - arrival_time)


def score_station(
    v: Vehicle,
    station: Station,
    now: float,
    vehicles_by_id: dict[str, Vehicle],
    policy: str,
) -> Optional[ScoreResult]:
    """Score a candidate station for vehicle v at time now, or None if incompatible."""
    compat = [p for p in station.points if p.is_compatible(v)]
    if not compat:
        return None

    t_travel = charging_model.eta(v, station)
    arrival = now + t_travel
    t_wait = predict_wait(station, v, arrival, vehicles_by_id, policy)

    n_online = max(1, sum(1 for p in station.points if p.online))
    best_point = max(compat, key=lambda p: p.max_kw)
    raw_share = min(station.site_cap_kw / n_online, best_point.max_kw)
    eff_kw = charging_model.effective_kw(best_point, v, raw_share)
    if eff_kw <= 0.0:
        return None

    t_charge = charging_model.charge_time(v, eff_kw)
    start = arrival + t_wait
    finish = start + t_charge
    cost = tariff.session_cost(start, finish, eff_kw)

    needed_kwh = charging_model.energy_needed(v)
    unmet_kwh = _unmet_energy(v, start, finish, eff_kw, needed_kwh)
    current_load = _current_station_load(station, vehicles_by_id)
    peak_ratio = (current_load + eff_kw) / station.site_cap_kw if station.site_cap_kw > 0.0 else 1.0
    feasible = finish <= v.deadline

    norm_time = min(1.0, (t_travel + t_wait + t_charge) / 240.0)
    norm_cost = min(1.0, cost / 500.0)
    norm_peak = min(1.0, peak_ratio)
    norm_unmet = min(1.0, max(0.0, unmet_kwh / needed_kwh)) if needed_kwh > 0.0 else 0.0

    score = (
        SCORE_WEIGHTS["time"] * norm_time
        + SCORE_WEIGHTS["cost"] * norm_cost
        + SCORE_WEIGHTS["peak"] * norm_peak
        + SCORE_WEIGHTS["unmet"] * norm_unmet
    )
    if v.priority >= 2:
        score -= URGENT_BONUS

    return ScoreResult(
        sid=station.sid,
        score=score,
        t_travel=t_travel,
        t_wait=t_wait,
        t_charge=t_charge,
        cost=cost,
        unmet_kwh=unmet_kwh,
        peak_ratio=peak_ratio,
        feasible=feasible,
    )


if __name__ == "__main__":
    s1 = Station("S1", 2.0, 3.0, 30.0, [ChargingPoint("S1P1", 22.0, "AC", busy_until=40.0)])
    s2 = Station("S2", 8.0, 1.0, 22.0, [ChargingPoint("S2P1", 22.0, "AC")])
    s3 = Station("S3", 5.0, 9.0, 50.0, [ChargingPoint("S3P1", 50.0, "DC")])

    v_ac = Vehicle("V1", 50.0, 0.3, 0.8, 22.0, "AC", arrival=10.0, deadline=200.0, x=1.0, y=1.0)
    v_q = Vehicle("V0", 40.0, 0.4, 0.8, 22.0, "AC", arrival=5.0, deadline=180.0, x=2.0, y=2.0)
    s1.queue.append(Reservation("V0", "S1", expected_arrival=12.0, expected_start=40.0, expected_end=84.0))
    vmap = {"V1": v_ac, "V0": v_q}

    w1 = predict_wait(s1, v_ac, arrival_time=13.0, vehicles_by_id=vmap, policy="FCFS")
    assert w1 > 0.0
    assert score_station(v_ac, s3, now=10.0, vehicles_by_id=vmap, policy="FCFS") is None
    r1 = score_station(v_ac, s1, now=10.0, vehicles_by_id=vmap, policy="FCFS")
    r2 = score_station(v_ac, s2, now=10.0, vehicles_by_id=vmap, policy="FCFS")
    assert r1 is not None and r2 is not None
    print("S1 score:", r1)
    print("S2 score:", r2)
    print("station_scorer.py self-test passed.")
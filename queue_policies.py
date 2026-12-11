from __future__ import annotations

import os
import sys

_STUBS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_stubs")
if __name__ == "__main__" and os.path.isdir(_STUBS) and _STUBS not in sys.path:
    sys.path.insert(0, _STUBS)

import charging_model
from config import AGING_PER_MIN, POLICIES
from models import Reservation, Vehicle


def _priority_key(
    r: Reservation,
    vehicles_by_id: dict[str, Vehicle],
    policy: str,
    now: float,
) -> tuple:
    """Build a sort key tuple for a reservation under the selected policy."""
    v = vehicles_by_id[r.vid]
    tier = 0 if v.priority >= 2 else 1

    if policy == "FCFS":
        return (tier, r.expected_arrival, r.vid)

    if policy == "SJF":
        waited = max(0.0, now - r.expected_arrival)
        effective_energy = charging_model.energy_needed(v) - AGING_PER_MIN * waited
        return (tier, effective_energy, r.expected_arrival, r.vid)

    if policy == "EDF":
        return (tier, v.deadline, r.expected_arrival, r.vid)

    if policy == "COST_PEAK":
        duration = (
            max(0.0, r.expected_end - r.expected_start)
            if r.expected_end > r.expected_start
            else 0.0
        )
        slack = v.deadline - (max(now, r.expected_arrival) + duration)
        return (tier, slack, r.est_cost, r.expected_arrival, r.vid)

    raise ValueError(f"Unknown policy: {policy!r}")


def order_queue(
    reservations: list[Reservation],
    vehicles_by_id: dict[str, Vehicle],
    policy: str,
    now: float,
) -> list[Reservation]:
    """Return a new list of reservations sorted best-first by policy."""
    if policy not in POLICIES:
        raise ValueError(f"Unknown policy: {policy!r}")
    return sorted(
        reservations,
        key=lambda r: _priority_key(r, vehicles_by_id, policy, now),
    )


if __name__ == "__main__":
    v1 = Vehicle("V1", 60.0, 0.2, 0.8, 22.0, "AC", arrival=10.0, deadline=180.0, priority=1)
    v2 = Vehicle("V2", 40.0, 0.5, 0.8, 22.0, "AC", arrival=15.0, deadline=120.0, priority=1)
    v3 = Vehicle("V3", 50.0, 0.3, 0.8, 22.0, "AC", arrival=20.0, deadline=240.0, priority=2)
    vmap = {v.vid: v for v in (v1, v2, v3)}
    res_list = [
        Reservation("V1", "S1", expected_arrival=10.0, expected_start=10.0, expected_end=108.0, est_cost=280.0),
        Reservation("V2", "S1", expected_arrival=15.0, expected_start=15.0, expected_end=48.0, est_cost=96.0),
        Reservation("V3", "S1", expected_arrival=20.0, expected_start=20.0, expected_end=88.0, est_cost=200.0),
    ]

    for pol in POLICIES:
        ordered = [r.vid for r in order_queue(res_list, vmap, pol, now=30.0)]
        print(f"{pol}: {ordered}")
        assert ordered[0] == "V3", f"Urgent vehicle V3 must be first under {pol}"

    assert [r.vid for r in order_queue(res_list, vmap, "FCFS", now=30.0)] == ["V3", "V1", "V2"]
    assert [r.vid for r in order_queue(res_list, vmap, "SJF", now=30.0)] == ["V3", "V2", "V1"]
    assert [r.vid for r in order_queue(res_list, vmap, "EDF", now=30.0)] == ["V3", "V2", "V1"]
    assert [r.vid for r in order_queue(res_list, vmap, "COST_PEAK", now=30.0)] == ["V3", "V1", "V2"]

    try:
        order_queue(res_list, vmap, "BAD_POLICY", now=30.0)
        raise AssertionError("Expected ValueError for unknown policy")
    except ValueError:
        pass
    print("queue_policies.py self-test passed.")
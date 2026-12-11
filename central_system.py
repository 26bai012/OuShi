from __future__ import annotations

import os
import sys
from typing import Optional

_STUBS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_stubs")
if __name__ == "__main__" and os.path.isdir(_STUBS) and _STUBS not in sys.path:
    sys.path.insert(0, _STUBS)

import charging_model
import power_allocator
import validator
from config import POLICIES
from models import (
    ChargingPoint,
    Guidance,
    Reservation,
    ScoreResult,
    Session,
    Station,
    VState,
    Vehicle,
)
from queue_policies import order_queue
from station_scorer import score_station


class CentralSystem:
    """Centralized coordinator for EV station selection, queueing, power allocation, and replanning."""

    def __init__(
        self,
        stations: list[Station],
        vehicles: list[Vehicle],
        policy: str = "FCFS",
    ) -> None:
        """Initialize the central system with stations, vehicles, and scheduling policy."""
        if policy not in POLICIES:
            raise ValueError(f"Unknown policy: {policy!r}")
        self.stations: list[Station] = stations
        self.stations_by_id: dict[str, Station] = {s.sid: s for s in stations}
        self.vehicles: list[Vehicle] = vehicles
        self.vehicles_by_id: dict[str, Vehicle] = {v.vid: v for v in vehicles}
        self.policy: str = policy
        self.reservations: dict[str, str] = {}  # vid -> sid

    def handle_request(self, v: Vehicle, now: float) -> Optional[Guidance]:
        """Validate request, score stations, reserve best station, and return Guidance."""
        self.vehicles_by_id[v.vid] = v
        ok, _reason = validator.validate(v, now)
        if not ok:
            v.state = VState.REJECTED
            return None

        if v.vid in self.reservations:
            self.release_reservation(v.vid)

        scores: list[ScoreResult] = []
        for st in self.stations:
            res = score_station(v, st, now, self.vehicles_by_id, self.policy)
            if res is not None:
                scores.append(res)

        if not scores:
            v.state = VState.REJECTED
            return None

        feasible = [s for s in scores if s.feasible]
        if feasible:
            best = min(feasible, key=lambda s: (s.score, s.t_wait, s.sid))
        else:
            best = min(scores, key=lambda s: (s.unmet_kwh, s.score, s.sid))

        expected_arrival = now + best.t_travel
        expected_start = expected_arrival + best.t_wait
        expected_end = expected_start + best.t_charge

        reservation = Reservation(
            vid=v.vid,
            sid=best.sid,
            expected_arrival=expected_arrival,
            expected_start=expected_start,
            expected_end=expected_end,
            est_cost=best.cost,
            status="PENDING",
        )
        self.stations_by_id[best.sid].queue.append(reservation)
        self.reservations[v.vid] = best.sid
        v.state = VState.ASSIGNED

        return Guidance(
            vid=v.vid,
            sid=best.sid,
            eta=expected_arrival,
            expected_wait=best.t_wait,
            expected_cost=best.cost,
            expected_start=expected_start,
            expected_end=expected_end,
        )

    def release_reservation(self, vid: str) -> None:
        """Remove any active or pending reservation for vid from its station queue."""
        sid = self.reservations.pop(vid, None)
        if sid is not None and sid in self.stations_by_id:
            st = self.stations_by_id[sid]
            st.queue = [r for r in st.queue if r.vid != vid]
            return
        for st in self.stations:
            st.queue = [r for r in st.queue if r.vid != vid]

    def find_free_point(self, sid: str, v: Vehicle) -> Optional[ChargingPoint]:
        """Return the first free compatible charging point at station sid, or None."""
        st = self.stations_by_id.get(sid)
        if st is None:
            return None
        for pt in st.points:
            if pt.is_free() and pt.is_compatible(v):
                return pt
        return None

    def next_in_queue(self, sid: str, now: float) -> Optional[Reservation]:
        """Order station sid's queue by policy, pop and return the first reservation, or None."""
        st = self.stations_by_id.get(sid)
        if st is None or not st.queue:
            return None
        ordered = order_queue(st.queue, self.vehicles_by_id, self.policy, now)
        chosen = ordered[0]
        st.queue = ordered[1:]
        chosen.status = "ACTIVE"
        self.reservations.pop(chosen.vid, None)
        return chosen

    def allocate_station_power(
        self,
        sid: str,
        active: list[Session],
        now: float,
    ) -> dict[str, float]:
        """Allocate station site capacity across active charging sessions."""
        st = self.stations_by_id.get(sid)
        if st is None or not active:
            return {}

        points_by_id = {p.pid: p for p in st.points}
        demands: dict[str, float] = {}
        sessions_by_vid: dict[str, Session] = {}
        for sess in active:
            v = self.vehicles_by_id.get(sess.vid)
            pt = points_by_id.get(sess.pid)
            if v is None or pt is None:
                continue
            demands[sess.vid] = charging_model.effective_kw(pt, v, pt.max_kw)
            sessions_by_vid[sess.vid] = sess

        if not demands:
            return {}

        weights: Optional[dict[str, float]] = None
        if self.policy in ("COST_PEAK", "EDF"):
            slacks: dict[str, float] = {}
            for vid, demand_kw in demands.items():
                v = self.vehicles_by_id[vid]
                sess = sessions_by_vid[vid]
                rem_kwh = (
                    max(0.0, sess.energy_needed - sess.energy_delivered)
                    if sess.energy_needed > 0.0
                    else charging_model.energy_needed(v)
                )
                rem_time = (rem_kwh / demand_kw) * 60.0 if demand_kw > 0.0 else 0.0
                slacks[vid] = v.deadline - now - rem_time
            weights = power_allocator.weights_from_slack(slacks)

        return power_allocator.allocate_power(demands, st.site_cap_kw, weights)

    def on_point_fault(self, sid: str, pid: str, now: float) -> list[str]:
        """Mark charging point pid offline and return vids of queued reservations not yet charging."""
        st = self.stations_by_id.get(sid)
        if st is None:
            return []
        for pt in st.points:
            if pt.pid == pid:
                pt.online = False
                break

        affected: list[str] = []
        for r in st.queue:
            if r.status in ("DONE", "CANCELLED"):
                continue
            v = self.vehicles_by_id.get(r.vid)
            if v is None or v.state != VState.CHARGING:
                affected.append(r.vid)
        return affected

    def replan(self, affected_vids: list[str], now: float) -> list[Guidance]:
        """Release existing reservations for affected vehicles and re-assign them."""
        for vid in affected_vids:
            self.release_reservation(vid)

        guidances: list[Guidance] = []
        for vid in affected_vids:
            v = self.vehicles_by_id.get(vid)
            if v is None:
                continue
            g = self.handle_request(v, now)
            if g is not None:
                guidances.append(g)
        return guidances


if __name__ == "__main__":
    stations = [
        Station("S1", 2.0, 3.0, 30.0, [ChargingPoint("S1P1", 22.0, "AC"), ChargingPoint("S1P2", 22.0, "AC")]),
        Station("S2", 8.0, 1.0, 22.0, [ChargingPoint("S2P1", 22.0, "AC")]),
        Station("S3", 5.0, 9.0, 50.0, [ChargingPoint("S3P1", 50.0, "DC")]),
    ]
    vehicles = [
        Vehicle("V1", 50.0, 0.2, 0.8, 22.0, "AC", arrival=10.0, deadline=200.0, x=1.5, y=2.5),
        Vehicle("V2", 60.0, 0.25, 0.85, 50.0, "DC", arrival=12.0, deadline=150.0, x=4.5, y=8.0, priority=2),
        Vehicle("V3", 45.0, 0.4, 0.9, 22.0, "AC", arrival=15.0, deadline=240.0, x=7.5, y=1.5),
    ]

    cs = CentralSystem(stations, vehicles, policy="EDF")
    for veh in vehicles:
        g = cs.handle_request(veh, now=veh.arrival)
        print(f"{veh.vid} -> {g.sid if g else 'REJECTED'} (guidance={g})")

    # Exercise point lookup, queue pop, power split, fault, and replan
    pt = cs.find_free_point("S1", vehicles[0])
    assert pt is not None
    popped = cs.next_in_queue("S1", now=15.0)
    assert popped is not None and popped.vid == "V1"
    alloc = cs.allocate_station_power(
        "S1",
        [Session("V1", "S1", "S1P1", start=15.0, energy_needed=30.0)],
        now=20.0,
    )
    assert abs(sum(alloc.values()) - 22.0) < 1e-6 and sum(alloc.values()) <= 30.0
    affected = cs.on_point_fault("S1", "S1P1", now=20.0)
    assert affected == ["V3"]
    replanned = cs.replan(affected, now=20.0)
    assert len(replanned) == 1 and replanned[0].vid == "V3"
    print("central_system.py self-test passed.")
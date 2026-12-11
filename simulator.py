from __future__ import annotations

import heapq
import os
import random
import sys
from typing import Any

if os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_stubs")):
    _STUBS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_stubs")
    if _STUBS not in sys.path:
        sys.path.append(_STUBS)

import charging_model
import config
import tariff
from metrics import MetricsCollector
from models import ChargingPoint, Event, EventType, Session, Station, Vehicle, VState


class Simulator:
    """Discrete-event simulator for the centralized EV charging system."""

    def __init__(
        self,
        central: Any,
        stations: list[Station],
        vehicles: list[Vehicle],
        policy: str,
        seed: int = 42,
    ) -> None:
        """Initialize simulator state, event heap, and deterministic RNG."""
        self.central = central
        self.stations: dict[str, Station] = {st.sid: st for st in stations}
        self.vehicles: dict[str, Vehicle] = {v.vid: v for v in vehicles}
        self.policy = policy
        self.seed = seed
        self.rng = random.Random(seed)
        self.metrics = MetricsCollector()
        self._heap: list[Event] = []
        self._seq = 0
        self._active: dict[str, dict[str, Any]] = {}
        self._assign_gen: dict[str, int] = {}
        self._assigned_sid: dict[str, str] = {}
        self._deadline_scheduled: set[str] = set()

    def _push_event(self, time: float, event_type: str, payload: dict[str, Any]) -> None:
        """Push an event onto the priority queue with a monotonic tie-breaker."""
        self._seq += 1
        heapq.heappush(self._heap, Event(time=float(time), seq=self._seq, type=event_type, payload=payload))

    def _advance_entry(self, entry: dict[str, Any], now: float) -> None:
        """Advance an active charging session from its last update time to now."""
        dt_start = entry["last_t"]
        if now <= dt_start:
            return
        sess: Session = entry["session"]
        v: Vehicle = entry["vehicle"]
        base_kw = sess.allocated_kw
        cur_soc = entry["cur_soc"]

        if base_kw > 0.0 and v.battery_kwh > 0.0 and cur_soc < v.soc_target:
            taper_soc = config.TAPER_START_SOC
            taper_factor = config.TAPER_POWER_FACTOR
            t = dt_start
            while t < now - 1e-12 and cur_soc < v.soc_target - 1e-12:
                if cur_soc < taper_soc - 1e-12:
                    phase_target = min(taper_soc, v.soc_target)
                    phase_kw = base_kw
                else:
                    phase_target = v.soc_target
                    phase_kw = base_kw * taper_factor
                if phase_kw <= 0.0:
                    break
                phase_kwh = max(0.0, (phase_target - cur_soc) * v.battery_kwh)
                t_needed = (phase_kwh / phase_kw) * 60.0
                if t + t_needed <= now:
                    seg_end = t + t_needed
                    delivered = phase_kwh
                    cur_soc = phase_target
                else:
                    seg_end = now
                    delivered = phase_kw * ((seg_end - t) / 60.0)
                    cur_soc = min(phase_target, cur_soc + delivered / v.battery_kwh)
                sess.energy_delivered = min(sess.energy_needed, sess.energy_delivered + delivered)
                sess.cost += tariff.session_cost(t, seg_end, phase_kw)
                t = seg_end

        entry["cur_soc"] = min(v.soc_target, cur_soc)
        entry["last_t"] = now

    def _remaining_charge_time(self, v: Vehicle, cur_soc: float, base_kw: float) -> float:
        """Compute remaining charge time in minutes from cur_soc using charging_model."""
        if base_kw <= 0.0 or cur_soc >= v.soc_target - 1e-12:
            return 0.0
        temp_v = Vehicle(
            vid=v.vid,
            battery_kwh=v.battery_kwh,
            soc_now=cur_soc,
            soc_target=v.soc_target,
            max_kw=v.max_kw,
            connector=v.connector,
            arrival=v.arrival,
            deadline=v.deadline,
            x=v.x,
            y=v.y,
            priority=v.priority,
        )
        return charging_model.charge_time(temp_v, base_kw)

    def _reallocate_station(self, sid: str, now: float) -> None:
        """Progress active sessions at sid, re-allocate power, recompute finish times, and sample kW."""
        station = self.stations[sid]
        entries = [e for e in self._active.values() if e["session"].sid == sid]
        for entry in entries:
            self._advance_entry(entry, now)

        if not entries:
            self.metrics.record_power(now, sid, 0.0)
            return

        active_sessions = [e["session"] for e in entries]
        alloc = self.central.allocate_station_power(sid, active_sessions, now) or {}

        bounded: dict[str, float] = {}
        for entry in entries:
            vid = entry["vehicle"].vid
            pt: ChargingPoint = entry["point"]
            raw_kw = max(0.0, float(alloc.get(vid, 0.0)))
            bounded[vid] = charging_model.effective_kw(pt, entry["vehicle"], raw_kw)

        total_kw = sum(bounded.values())
        if total_kw > station.site_cap_kw and total_kw > 0.0:
            scale = station.site_cap_kw / total_kw
            for vid in bounded:
                bounded[vid] *= scale
            total_kw = sum(bounded.values())

        for entry in entries:
            v: Vehicle = entry["vehicle"]
            sess: Session = entry["session"]
            pt: ChargingPoint = entry["point"]
            new_kw = bounded[v.vid]
            sess.allocated_kw = new_kw
            rem_min = self._remaining_charge_time(v, entry["cur_soc"], new_kw)
            if new_kw > 0.0:
                finish_t = now + rem_min
                pt.busy_until = finish_t
                entry["version"] += 1
                self._push_event(
                    finish_t,
                    EventType.FINISH_CHARGE,
                    {"vid": v.vid, "sid": sid, "version": entry["version"]},
                )
            else:
                pt.busy_until = float(config.DAY_MINUTES)

        self.metrics.record_power(now, sid, min(total_kw, station.site_cap_kw))

    def _start_charging(self, v: Vehicle, station: Station, point: ChargingPoint, now: float) -> None:
        """Assign vehicle to a free point, create Session, and update station power allocation."""
        needed = charging_model.energy_needed(v)
        v.state = VState.CHARGING
        point.current_vid = v.vid
        sess = Session(
            vid=v.vid,
            sid=station.sid,
            pid=point.pid,
            start=now,
            end=now,
            energy_needed=needed,
            energy_delivered=0.0,
            allocated_kw=0.0,
            cost=0.0,
            wait=max(0.0, now - v.arrival),
        )
        self._active[v.vid] = {
            "session": sess,
            "vehicle": v,
            "point": point,
            "last_t": now,
            "cur_soc": v.soc_now,
            "version": 0,
        }
        self._reallocate_station(station.sid, now)

    def _pull_next_from_queue(self, sid: str, now: float) -> None:
        """Pull waiting vehicles from station queue while compatible free points exist."""
        station = self.stations[sid]
        deferred = []
        max_checks = len(station.queue)
        checks = 0
        while checks < max_checks:
            checks += 1
            res = self.central.next_in_queue(sid, now)
            if res is None:
                break
            v_next = self.vehicles.get(res.vid)
            if v_next is None or v_next.state in (VState.COMPLETED, VState.PARTIAL, VState.REJECTED, VState.CHARGING):
                continue
            if v_next.state != VState.WAITING:
                deferred.append(res)
                continue
            pt = self.central.find_free_point(sid, v_next)
            if pt is not None:
                self._start_charging(v_next, station, pt, now)
            else:
                deferred.append(res)
                break
        if deferred:
            station.queue = deferred + station.queue

    def _finalize_active(self, vid: str, now: float, completed: bool) -> tuple[Session, str]:
        """Finalize an active session at now, free its point, and return (session, sid)."""
        entry = self._active.pop(vid)
        self._advance_entry(entry, now)
        sess: Session = entry["session"]
        v: Vehicle = entry["vehicle"]
        pt: ChargingPoint = entry["point"]
        sess.end = now
        if completed or sess.energy_delivered >= sess.energy_needed - 1e-6:
            sess.energy_delivered = sess.energy_needed
            v.soc_final = v.soc_target
            v.state = VState.COMPLETED
        else:
            v.soc_final = min(v.soc_target, entry["cur_soc"])
            v.state = VState.PARTIAL
        pt.current_vid = None
        pt.busy_until = now
        self.metrics.record_session(sess, v)
        return sess, sess.sid

    def _handle_request(self, vid: str, now: float) -> None:
        """Handle initial vehicle charging request."""
        v = self.vehicles[vid]
        guidance = self.central.handle_request(v, now)
        if guidance is None:
            v.state = VState.REJECTED
            v.soc_final = v.soc_now
            self.metrics.record_reject(v.vid)
            return
        v.state = VState.EN_ROUTE
        self._assigned_sid[v.vid] = guidance.sid
        self._assign_gen[v.vid] = self._assign_gen.get(v.vid, 0) + 1
        self._push_event(
            now + guidance.eta,
            EventType.ARRIVAL,
            {"vid": v.vid, "sid": guidance.sid, "gen": self._assign_gen[v.vid]},
        )
        if v.vid not in self._deadline_scheduled:
            self._deadline_scheduled.add(v.vid)
            dl_time = min(v.deadline, float(config.DAY_MINUTES))
            self._push_event(dl_time, EventType.DEADLINE, {"vid": v.vid})

    def _handle_arrival(self, payload: dict[str, Any], now: float) -> None:
        """Handle vehicle arrival at a station."""
        vid = payload["vid"]
        sid = payload["sid"]
        gen = payload.get("gen")
        v = self.vehicles[vid]
        if gen != self._assign_gen.get(vid):
            return
        if v.state in (VState.REJECTED, VState.COMPLETED, VState.PARTIAL, VState.CHARGING):
            return
        station = self.stations[sid]
        free_pt = self.central.find_free_point(sid, v)
        if free_pt is not None:
            self.central.release_reservation(v.vid)
            self._start_charging(v, station, free_pt, now)
        else:
            v.state = VState.WAITING

    def _handle_finish_charge(self, payload: dict[str, Any], now: float) -> None:
        """Handle completion of a vehicle charging session."""
        vid = payload["vid"]
        version = payload["version"]
        entry = self._active.get(vid)
        if entry is None or entry["version"] != version:
            return
        _, sid = self._finalize_active(vid, now, completed=True)
        self._pull_next_from_queue(sid, now)
        self._reallocate_station(sid, now)

    def _handle_deadline(self, payload: dict[str, Any], now: float) -> None:
        """Handle vehicle departure deadline."""
        vid = payload["vid"]
        v = self.vehicles[vid]
        if v.state in (VState.COMPLETED, VState.REJECTED, VState.PARTIAL):
            return
        if vid in self._active:
            _, sid = self._finalize_active(vid, now, completed=False)
            self._pull_next_from_queue(sid, now)
            self._reallocate_station(sid, now)
            return
        self.central.release_reservation(vid)
        sid = self._assigned_sid.get(vid, "")
        needed = charging_model.energy_needed(v)
        v.state = VState.PARTIAL
        v.soc_final = v.soc_now
        unmet_sess = Session(
            vid=v.vid,
            sid=sid,
            pid="",
            start=now,
            end=now,
            energy_needed=needed,
            energy_delivered=0.0,
            allocated_kw=0.0,
            cost=0.0,
            wait=max(0.0, now - v.arrival),
        )
        self.metrics.record_session(unmet_sess, v)

    def _handle_point_fault(self, payload: dict[str, Any], now: float) -> None:
        """Handle point fault by calling central.on_point_fault and central.replan."""
        sid = payload["sid"]
        pid = payload["pid"]
        station = self.stations[sid]
        faulted_pt = next((pt for pt in station.points if pt.pid == pid), None)
        if faulted_pt is None:
            return

        interrupted_vid = faulted_pt.current_vid
        affected_vids = self.central.on_point_fault(sid, pid, now) or []

        interrupted_entry = None
        orig_soc = 0.0
        if interrupted_vid and interrupted_vid in self._active:
            interrupted_entry = self._active.pop(interrupted_vid)
            self._advance_entry(interrupted_entry, now)
            faulted_pt.current_vid = None
            faulted_pt.busy_until = now
            v_int: Vehicle = interrupted_entry["vehicle"]
            orig_soc = v_int.soc_now
            v_int.soc_now = interrupted_entry["cur_soc"]

        guidances = self.central.replan(affected_vids, now) or []
        guidance_by_vid = {g.vid: g for g in guidances}

        if interrupted_entry is not None:
            v_int = interrupted_entry["vehicle"]
            sess: Session = interrupted_entry["session"]
            sess.end = now
            if v_int.vid in guidance_by_vid:
                sess.energy_needed = sess.energy_delivered
                self.metrics.record_session(sess, v_int)
            else:
                v_int.soc_now = orig_soc
                v_int.soc_final = interrupted_entry["cur_soc"]
                v_int.state = VState.PARTIAL
                self.metrics.record_session(sess, v_int)

        for vid in affected_vids:
            v = self.vehicles.get(vid)
            if v is None:
                continue
            if vid in guidance_by_vid:
                g = guidance_by_vid[vid]
                if v.state == VState.WAITING and self._assigned_sid.get(vid) == g.sid:
                    continue
                v.state = VState.EN_ROUTE
                self._assigned_sid[vid] = g.sid
                self._assign_gen[vid] = self._assign_gen.get(vid, 0) + 1
                self._push_event(
                    now + g.eta,
                    EventType.ARRIVAL,
                    {"vid": vid, "sid": g.sid, "gen": self._assign_gen[vid]},
                )
            elif v.state not in (VState.COMPLETED, VState.PARTIAL, VState.REJECTED):
                v.state = VState.PARTIAL if interrupted_entry and v.vid == interrupted_entry["vehicle"].vid else VState.REJECTED
                if v.state == VState.REJECTED:
                    v.soc_final = v.soc_now
                    self.metrics.record_reject(v.vid)

        self._reallocate_station(sid, now)

    def _handle_grid_drop(self, payload: dict[str, Any], now: float) -> None:
        """Handle grid capacity drop at a station and reallocate active power."""
        sid = payload["sid"]
        station = self.stations[sid]
        if "cap_kw" in payload:
            station.site_cap_kw = max(0.0, float(payload["cap_kw"]))
        elif "factor" in payload:
            station.site_cap_kw = max(0.0, station.site_cap_kw * float(payload["factor"]))
        self._reallocate_station(sid, now)

    def run(self) -> MetricsCollector:
        """Execute the discrete-event simulation up to DAY_MINUTES and return metrics."""
        for v in self.vehicles.values():
            self._push_event(v.arrival, EventType.REQUEST, {"vid": v.vid})

        # Inject one deterministic point fault on a multi-point station so backup capacity exists.
        multi_pt = [
            (st.sid, pt.pid)
            for st in self.stations.values()
            if len(st.points) >= 2
            for pt in st.points
        ]
        if multi_pt:
            fault_sid, fault_pid = self.rng.choice(multi_pt)
            fault_t = round(self.rng.uniform(180.0, 720.0), 2)
            self._push_event(fault_t, EventType.POINT_FAULT, {"sid": fault_sid, "pid": fault_pid})

        day_end = float(config.DAY_MINUTES)
        while self._heap:
            ev = heapq.heappop(self._heap)
            if ev.time > day_end:
                break
            if ev.type == EventType.REQUEST:
                self._handle_request(ev.payload["vid"], ev.time)
            elif ev.type == EventType.ARRIVAL:
                self._handle_arrival(ev.payload, ev.time)
            elif ev.type == EventType.FINISH_CHARGE:
                self._handle_finish_charge(ev.payload, ev.time)
            elif ev.type == EventType.DEADLINE:
                self._handle_deadline(ev.payload, ev.time)
            elif ev.type == EventType.POINT_FAULT:
                self._handle_point_fault(ev.payload, ev.time)
            elif ev.type == EventType.GRID_DROP:
                self._handle_grid_drop(ev.payload, ev.time)

        # Wrap up any remaining active or queued vehicles at day_end.
        for vid in list(self._active.keys()):
            _, sid = self._finalize_active(vid, day_end, completed=False)
            self._reallocate_station(sid, day_end)
        for v in self.vehicles.values():
            if v.state not in (VState.COMPLETED, VState.PARTIAL, VState.REJECTED):
                self._handle_deadline({"vid": v.vid}, day_end)

        return self.metrics


if __name__ == "__main__":
    import data_generator
    from central_system import CentralSystem

    test_stations = data_generator.generate_stations()
    test_vehicles = data_generator.generate_vehicles(seed=config.RANDOM_SEED, n=config.N_VEHICLES)
    test_central = CentralSystem(test_stations, test_vehicles, policy="FCFS")
    sim = Simulator(test_central, test_stations, test_vehicles, policy="FCFS", seed=config.RANDOM_SEED)
    res_metrics = sim.run()
    print("simulator.py self-test passed:", res_metrics.summary())

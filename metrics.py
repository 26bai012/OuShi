from __future__ import annotations

from models import Session, Vehicle


class MetricsCollector:
    """Collects charging sessions, rejections, and station power samples."""

    def __init__(self) -> None:
        """Initialize empty containers for metrics."""
        self.sessions: list[Session] = []
        self.waits: list[float] = []
        self.power_samples: list[tuple[float, str, float]] = []
        self.rejected_vids: list[str] = []

    def record_session(self, session: Session, vehicle: Vehicle) -> None:
        """Record a finalized charging (or timed-out) session and its wait time."""
        wait = max(0.0, session.start - vehicle.arrival)
        session.wait = wait
        self.sessions.append(session)
        self.waits.append(wait)

    def record_power(self, t: float, sid: str, kw: float) -> None:
        """Record instantaneous power (kW) for station sid at time t."""
        self.power_samples.append((float(t), sid, float(kw)))

    def record_reject(self, vid: str) -> None:
        """Record a rejected vehicle ID."""
        if vid not in self.rejected_vids:
            self.rejected_vids.append(vid)

    def avg_wait(self) -> float:
        """Return mean waiting time in minutes across recorded sessions."""
        if not self.waits:
            return 0.0
        return sum(self.waits) / len(self.waits)

    def max_wait(self) -> float:
        """Return maximum waiting time in minutes across recorded sessions."""
        if not self.waits:
            return 0.0
        return max(self.waits)

    def peak_kw(self) -> float:
        """Return peak simultaneous total power (kW) across all stations."""
        if not self.power_samples:
            return 0.0
        ordered = sorted(self.power_samples, key=lambda item: item[0])
        latest_by_station: dict[str, float] = {}
        peak = 0.0
        idx = 0
        n = len(ordered)
        while idx < n:
            cur_t = ordered[idx][0]
            while idx < n and ordered[idx][0] == cur_t:
                _, sid, kw = ordered[idx]
                latest_by_station[sid] = kw
                idx += 1
            total = sum(latest_by_station.values())
            if total > peak:
                peak = total
        return peak

    def total_cost(self) -> float:
        """Return total charging cost (INR) across recorded sessions."""
        return sum(s.cost for s in self.sessions)

    def unmet_kwh(self) -> float:
        """Return total unmet energy (kWh) across recorded sessions."""
        return sum(max(0.0, s.energy_needed - s.energy_delivered) for s in self.sessions)

    def summary(self) -> dict[str, float | int]:
        """Return a summary dictionary including fairness wait spread."""
        min_wait = min(self.waits) if self.waits else 0.0
        max_w = self.max_wait()
        delivered = sum(s.energy_delivered for s in self.sessions)
        return {
            "sessions": len(self.sessions),
            "rejected": len(self.rejected_vids),
            "avg_wait": round(self.avg_wait(), 3),
            "max_wait": round(max_w, 3),
            "min_wait": round(min_wait, 3),
            "wait_spread": round(max_w - min_wait, 3),
            "peak_kw": round(self.peak_kw(), 3),
            "total_cost": round(self.total_cost(), 3),
            "unmet_kwh": round(self.unmet_kwh(), 3),
            "delivered_kwh": round(delivered, 3),
        }


if __name__ == "__main__":
    mc = MetricsCollector()
    v1 = Vehicle("V1", 40.0, 0.2, 0.8, 22.0, "AC", arrival=10.0, deadline=120.0)
    v2 = Vehicle("V2", 50.0, 0.3, 0.9, 50.0, "DC", arrival=20.0, deadline=150.0)
    s1 = Session("V1", "S1", "S1P1", start=15.0, end=80.0, energy_needed=24.0, energy_delivered=24.0, allocated_kw=22.0, cost=192.0)
    s2 = Session("V2", "S3", "S3P1", start=35.0, end=90.0, energy_needed=30.0, energy_delivered=25.0, allocated_kw=50.0, cost=200.0)
    mc.record_session(s1, v1)
    mc.record_session(s2, v2)
    mc.record_power(15.0, "S1", 22.0)
    mc.record_power(35.0, "S3", 50.0)
    mc.record_power(80.0, "S1", 0.0)
    mc.record_reject("V3")
    assert mc.avg_wait() == 10.0
    assert mc.max_wait() == 15.0
    assert mc.peak_kw() == 72.0
    assert mc.total_cost() == 392.0
    assert mc.unmet_kwh() == 5.0
    assert mc.summary()["wait_spread"] == 10.0
    print("metrics.py self-test passed:", mc.summary())

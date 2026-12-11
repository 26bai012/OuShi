from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
_STUBS = os.path.join(_ROOT, "_stubs")
if os.path.isdir(_STUBS) and _STUBS not in sys.path:
    sys.path.append(_STUBS)

import config
import data_generator
import validator
from central_system import CentralSystem
from models import VState
from simulator import Simulator


def check_policy_invariants(policy: str) -> None:
    """Run simulation for a policy and assert all physical and system invariants."""
    stations = data_generator.generate_stations()
    vehicles = data_generator.generate_vehicles(seed=config.RANDOM_SEED, n=config.N_VEHICLES)

    invalid_vids = [v.vid for v in vehicles if not validator.validate(v, v.arrival)[0]]
    assert len(invalid_vids) == 2, f"Expected 2 invalid vehicles, found {len(invalid_vids)}"

    central = CentralSystem(stations, vehicles, policy=policy)
    sim = Simulator(central, stations, vehicles, policy=policy, seed=config.RANDOM_SEED)
    mc = sim.run()

    cap_by_station = {st.sid: st.site_cap_kw for st in stations}

    # 1. Energy delivered <= energy needed
    for sess in mc.sessions:
        assert -1e-9 <= sess.energy_delivered <= sess.energy_needed + 1e-9, (
            f"{policy}: {sess.vid} delivered {sess.energy_delivered} > needed {sess.energy_needed}"
        )

    # 2. Per-station kW <= site cap at every sample
    for t, sid, kw in mc.power_samples:
        assert -1e-9 <= kw <= cap_by_station[sid] + 1e-9, (
            f"{policy}: station {sid} at t={t} exceeded cap: {kw} > {cap_by_station[sid]}"
        )

    # 3. No point holds two vehicles at once
    sessions_by_pid: dict[str, list] = {}
    for sess in mc.sessions:
        if sess.pid and sess.end > sess.start:
            sessions_by_pid.setdefault(sess.pid, []).append(sess)
    for pid, pt_sessions in sessions_by_pid.items():
        ordered = sorted(pt_sessions, key=lambda s: (s.start, s.end))
        for prev, curr in zip(ordered, ordered[1:]):
            assert curr.start >= prev.end - 1e-9, (
                f"{policy}: overlap on point {pid}: {prev.vid} ({prev.start}-{prev.end}) "
                f"vs {curr.vid} ({curr.start}-{curr.end})"
            )

    # 4. Every vehicle ends COMPLETED, PARTIALLY_CHARGED or REJECTED
    allowed_states = {VState.COMPLETED, VState.PARTIAL, VState.REJECTED}
    v_by_id = {v.vid: v for v in vehicles}
    for v in vehicles:
        assert v.state in allowed_states, f"{policy}: vehicle {v.vid} ended in invalid state {v.state}"

    # 5. The two invalid vehicles are REJECTED
    for vid in invalid_vids:
        assert v_by_id[vid].state == VState.REJECTED, (
            f"{policy}: invalid vehicle {vid} ended in {v_by_id[vid].state}, expected REJECTED"
        )
        assert vid in mc.rejected_vids, f"{policy}: invalid vehicle {vid} missing from metrics.rejected_vids"


def run_all_tests() -> None:
    """Execute sanity assertions across all configured policies."""
    for policy in config.POLICIES:
        check_policy_invariants(policy)


if __name__ == "__main__":
    run_all_tests()
    print("ALL TESTS PASSED")

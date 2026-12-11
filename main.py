from __future__ import annotations

import argparse
import copy
import os
import sys

if os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_stubs")):
    _STUBS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_stubs")
    if _STUBS not in sys.path:
        sys.path.append(_STUBS)

import config
import data_generator
import report
from central_system import CentralSystem
from metrics import MetricsCollector
from simulator import Simulator


def run_policies(policies: list[str], seed: int = config.RANDOM_SEED, results_dir: str = "results") -> dict[str, MetricsCollector]:
    """Generate identical data, run each policy with seed, and save charts to results_dir."""
    os.makedirs(results_dir, exist_ok=True)
    stations_tpl = data_generator.generate_stations()
    vehicles_tpl = data_generator.generate_vehicles(seed=seed, n=config.N_VEHICLES)
    data_generator.save_csv(stations_tpl, vehicles_tpl)

    cap_by_station = {st.sid: st.site_cap_kw for st in stations_tpl}
    results: dict[str, MetricsCollector] = {}

    for policy in policies:
        stations = copy.deepcopy(stations_tpl)
        vehicles = copy.deepcopy(vehicles_tpl)
        central = CentralSystem(stations, vehicles, policy=policy)
        sim = Simulator(central, stations, vehicles, policy=policy, seed=seed)
        mc = sim.run()
        results[policy] = mc

        report.plot_gantt(mc, os.path.join(results_dir, f"gantt_{policy}.png"))
        report.plot_power(mc, cap_by_station, os.path.join(results_dir, f"power_{policy}.png"))

    report.compare_policies(results, os.path.join(results_dir, "policy_comparison.png"))
    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for optional single-policy execution."""
    parser = argparse.ArgumentParser(description="PS14 Centralized EV Charging Management Simulation")
    parser.add_argument(
        "--policy",
        choices=config.POLICIES,
        default=None,
        help="Run a single scheduling policy instead of all policies.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = parse_args()
    selected = [args.policy] if args.policy else list(config.POLICIES)
    all_results = run_policies(selected, seed=config.RANDOM_SEED, results_dir="results")

    header = (
        f"{'Policy':<10} {'Sess':>5} {'Rej':>4} {'AvgWait':>8} {'MaxWait':>8} "
        f"{'Spread':>8} {'PeakKW':>8} {'Cost(INR)':>10} {'Unmet(kWh)':>10}"
    )
    print(header)
    print("-" * len(header))
    for pol, mc in all_results.items():
        s = mc.summary()
        print(
            f"{pol:<10} {s['sessions']:>5} {s['rejected']:>4} {s['avg_wait']:>8.2f} "
            f"{s['max_wait']:>8.2f} {s['wait_spread']:>8.2f} {s['peak_kw']:>8.2f} "
            f"{s['total_cost']:>10.2f} {s['unmet_kwh']:>10.2f}"
        )

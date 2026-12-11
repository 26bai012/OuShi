from __future__ import annotations

import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from metrics import MetricsCollector


def _ensure_parent(path: str) -> None:
    """Create parent directory for output file if needed."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def print_summary(metrics: MetricsCollector) -> None:
    """Print a formatted single-run summary of simulation metrics."""
    s = metrics.summary()
    print(
        f"Sessions: {s['sessions']} | Rejected: {s['rejected']} | "
        f"AvgWait: {s['avg_wait']:.2f} min | MaxWait: {s['max_wait']:.2f} min | "
        f"Spread: {s['wait_spread']:.2f} min | Peak: {s['peak_kw']:.2f} kW | "
        f"Cost: {s['total_cost']:.2f} INR | Unmet: {s['unmet_kwh']:.2f} kWh"
    )


def plot_gantt(metrics: MetricsCollector, path: str) -> None:
    """Plot vehicle charging intervals per charging point and save to PNG."""
    _ensure_parent(path)
    valid_sessions = [s for s in metrics.sessions if s.pid and s.end > s.start]
    fig, ax = plt.subplots(figsize=(10, 5))

    if not valid_sessions:
        ax.text(0.5, 0.5, "No charging sessions recorded", ha="center", va="center", transform=ax.transAxes)
        ax.set_title("Charging Schedule (Gantt)")
        fig.tight_layout()
        fig.savefig(path, dpi=150)
        plt.close(fig)
        return

    pids = sorted({s.pid for s in valid_sessions})
    pid_to_y = {pid: idx for idx, pid in enumerate(pids)}
    station_colors = {"S1": "#1f77b4", "S2": "#2ca02c", "S3": "#ff7f0e"}
    fallback_colors = ["#9467bd", "#8c564b", "#e377c2", "#7f7f7f"]

    for sess in valid_sessions:
        y = pid_to_y[sess.pid]
        duration = sess.end - sess.start
        color = station_colors.get(sess.sid, fallback_colors[hash(sess.sid) % len(fallback_colors)])
        ax.barh(y, duration, left=sess.start, height=0.55, color=color, edgecolor="black", alpha=0.88)
        if duration >= 15.0:
            ax.text(
                sess.start + duration / 2.0,
                y,
                sess.vid,
                ha="center",
                va="center",
                color="white",
                fontsize=7.5,
                fontweight="bold",
            )

    ax.set_yticks(list(range(len(pids))))
    ax.set_yticklabels(pids)
    ax.set_xlabel("Time (minutes from midnight)")
    ax.set_ylabel("Charging Point")
    ax.set_title("EV Charging Schedule by Point")
    ax.grid(axis="x", linestyle=":", alpha=0.6)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_power(metrics: MetricsCollector, cap_by_station: dict[str, float], path: str) -> None:
    """Plot station power draw (kW) vs time with site capacity lines and save to PNG."""
    _ensure_parent(path)
    sids = sorted(set(cap_by_station.keys()) | {sid for _, sid, _ in metrics.power_samples})
    if not sids:
        sids = ["NONE"]

    n_stations = len(sids)
    fig, axes = plt.subplots(n_stations, 1, figsize=(10, 3.0 * n_stations), sharex=True)
    if n_stations == 1:
        axes = [axes]

    samples_by_sid: dict[str, list[tuple[float, float]]] = {sid: [] for sid in sids}
    for t, sid, kw in sorted(metrics.power_samples, key=lambda item: item[0]):
        samples_by_sid.setdefault(sid, []).append((t, kw))

    for ax, sid in zip(axes, sids):
        pts = samples_by_sid.get(sid, [])
        if pts:
            ts = [p[0] for p in pts]
            kws = [p[1] for p in pts]
            ax.step(ts, kws, where="post", linewidth=1.8, label=f"{sid} Power (kW)", color="#1f77b4")
        else:
            ax.plot([], [], label=f"{sid} Power (kW)")
        if sid in cap_by_station:
            cap = cap_by_station[sid]
            ax.axhline(cap, linestyle="--", color="#d62728", linewidth=1.3, label=f"Site Cap ({cap:.1f} kW)")
            ax.set_ylim(0.0, max(cap * 1.15, 1.0))
        ax.set_ylabel("Power (kW)")
        ax.set_title(f"Station {sid} Power Profile")
        ax.grid(True, linestyle=":", alpha=0.6)
        ax.legend(loc="upper right", fontsize=8)

    axes[-1].set_xlabel("Time (minutes from midnight)")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def compare_policies(results: dict[str, MetricsCollector], path: str) -> None:
    """Plot multi-metric comparison bar charts across policies and save to PNG."""
    _ensure_parent(path)
    if not results:
        fig, ax = plt.subplots(figsize=(6, 4))
        ax.text(0.5, 0.5, "No policy results to compare", ha="center", va="center", transform=ax.transAxes)
        fig.tight_layout()
        fig.savefig(path, dpi=150)
        plt.close(fig)
        return

    policies = list(results.keys())
    summaries = {p: results[p].summary() for p in policies}

    metric_specs = [
        ("avg_wait", "Avg Wait (min)"),
        ("max_wait", "Max Wait (min)"),
        ("peak_kw", "Peak Power (kW)"),
        ("total_cost", "Total Cost (INR)"),
        ("unmet_kwh", "Unmet Energy (kWh)"),
    ]

    fig, axes = plt.subplots(2, 3, figsize=(13, 7.5))
    flat_axes = [ax for row in axes for ax in row]
    colors = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd"]

    for idx, (key, title) in enumerate(metric_specs):
        ax = flat_axes[idx]
        vals = [float(summaries[p][key]) for p in policies]
        bars = ax.bar(policies, vals, color=[colors[i % len(colors)] for i in range(len(policies))], edgecolor="black")
        ax.set_title(title)
        ax.grid(axis="y", linestyle=":", alpha=0.6)
        top = max(vals) if vals else 0.0
        ax.set_ylim(0.0, max(top * 1.2, 1.0))
        for bar, val in zip(bars, vals):
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                bar.get_height() + max(top * 0.02, 0.02),
                f"{val:.1f}",
                ha="center",
                va="bottom",
                fontsize=8,
            )

    # Use the 6th subplot for fairness wait spread.
    ax_spread = flat_axes[5]
    spreads = [float(summaries[p]["wait_spread"]) for p in policies]
    bars = ax_spread.bar(policies, spreads, color="#17becf", edgecolor="black")
    ax_spread.set_title("Wait Spread (Max - Min min)")
    ax_spread.grid(axis="y", linestyle=":", alpha=0.6)
    top_s = max(spreads) if spreads else 0.0
    ax_spread.set_ylim(0.0, max(top_s * 1.2, 1.0))
    for bar, val in zip(bars, spreads):
        ax_spread.text(
            bar.get_x() + bar.get_width() / 2.0,
            bar.get_height() + max(top_s * 0.02, 0.02),
            f"{val:.1f}",
            ha="center",
            va="bottom",
            fontsize=8,
        )

    fig.suptitle("Centralized EV Charging Policy Comparison", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    import tempfile
    from models import Session, Vehicle

    mc = MetricsCollector()
    v1 = Vehicle("V1", 40.0, 0.2, 0.8, 22.0, "AC", 50.0, 200.0)
    s1 = Session("V1", "S1", "S1P1", start=60.0, end=120.0, energy_needed=24.0, energy_delivered=24.0, allocated_kw=22.0, cost=192.0)
    mc.record_session(s1, v1)
    mc.record_power(60.0, "S1", 22.0)
    mc.record_power(120.0, "S1", 0.0)
    print_summary(mc)

    with tempfile.TemporaryDirectory() as tmp:
        g_path = os.path.join(tmp, "gantt.png")
        p_path = os.path.join(tmp, "power.png")
        c_path = os.path.join(tmp, "compare.png")
        plot_gantt(mc, g_path)
        plot_power(mc, {"S1": 30.0}, p_path)
        compare_policies({"FCFS": mc}, c_path)
        assert os.path.isfile(g_path) and os.path.getsize(g_path) > 0
        assert os.path.isfile(p_path) and os.path.getsize(p_path) > 0
        assert os.path.isfile(c_path) and os.path.getsize(c_path) > 0
    print("report.py self-test passed")

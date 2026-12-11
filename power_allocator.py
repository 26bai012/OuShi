from __future__ import annotations

import math


def weights_from_slack(slacks: dict[str, float]) -> dict[str, float]:
    """Convert vehicle slacks (minutes) into normalized urgency weights summing to 1."""
    if not slacks:
        return {}
    raw = {vid: 1.0 / max(float(slack), 1.0) for vid, slack in slacks.items()}
    total = sum(raw.values())
    return {vid: val / total for vid, val in raw.items()}


def allocate_power(
    demands: dict[str, float],
    cap_kw: float,
    weights: dict[str, float] | None = None,
) -> dict[str, float]:
    """Allocate station power (kW) across vehicles via weighted water-filling."""
    if not demands:
        return {}

    clean_demands = {vid: max(0.0, float(d)) for vid, d in demands.items()}
    if cap_kw <= 0.0:
        return {vid: 0.0 for vid in clean_demands}

    if sum(clean_demands.values()) <= cap_kw:
        return dict(clean_demands)

    alloc = {vid: 0.0 for vid in clean_demands}
    active = {vid for vid, d in clean_demands.items() if d > 0.0}

    if weights is None:
        w = {vid: 1.0 for vid in active}
    else:
        w = {vid: max(0.0, float(weights.get(vid, 0.0))) for vid in active}

    remaining_cap = float(cap_kw)

    while active and remaining_cap > 1e-12:
        total_w = sum(w[vid] for vid in active)
        if total_w <= 0.0:
            shares = {vid: remaining_cap / len(active) for vid in active}
        else:
            shares = {vid: remaining_cap * (w[vid] / total_w) for vid in active}

        capped = [vid for vid in active if shares[vid] >= clean_demands[vid] - 1e-12]
        if capped:
            for vid in capped:
                alloc[vid] = clean_demands[vid]
                remaining_cap = max(0.0, remaining_cap - clean_demands[vid])
                active.remove(vid)
        else:
            for vid in active:
                alloc[vid] = shares[vid]
            remaining_cap = 0.0
            break

    return alloc


if __name__ == "__main__":
    # 1. Cap not binding
    d_unconstrained = {"V1": 10.0, "V2": 15.0}
    res_unconstrained = allocate_power(d_unconstrained, cap_kw=30.0)
    assert res_unconstrained == d_unconstrained
    assert res_unconstrained is not d_unconstrained

    # 2. Cap binding with equal weights (symmetric)
    d_eq = {"V1": 22.0, "V2": 22.0}
    res_eq = allocate_power(d_eq, cap_kw=30.0)
    assert math.isclose(res_eq["V1"], 15.0, rel_tol=1e-9)
    assert math.isclose(res_eq["V2"], 15.0, rel_tol=1e-9)
    assert sum(res_eq.values()) <= 30.0 + 1e-9

    # 3. Cap binding with equal weights + water-filling redistribution
    d_wf = {"V1": 8.0, "V2": 22.0, "V3": 22.0}
    res_wf = allocate_power(d_wf, cap_kw=30.0)
    assert math.isclose(res_wf["V1"], 8.0, rel_tol=1e-9)
    assert math.isclose(res_wf["V2"], 11.0, rel_tol=1e-9)
    assert math.isclose(res_wf["V3"], 11.0, rel_tol=1e-9)
    assert sum(res_wf.values()) <= 30.0 + 1e-9
    assert all(res_wf[k] <= d_wf[k] + 1e-12 for k in d_wf)

    # 4. Cap binding with deadline (slack) weights
    slacks = {"V1": 10.0, "V2": 40.0}
    w_deadline = weights_from_slack(slacks)
    assert math.isclose(sum(w_deadline.values()), 1.0, rel_tol=1e-9)
    assert math.isclose(w_deadline["V1"], 0.8, rel_tol=1e-9)
    assert math.isclose(w_deadline["V2"], 0.2, rel_tol=1e-9)

    # Uncapped weighted split: 24 kW vs 6 kW
    d_weighted_open = {"V1": 30.0, "V2": 30.0}
    res_w_open = allocate_power(d_weighted_open, cap_kw=30.0, weights=w_deadline)
    assert math.isclose(res_w_open["V1"], 24.0, rel_tol=1e-9)
    assert math.isclose(res_w_open["V2"], 6.0, rel_tol=1e-9)

    # Weighted split where urgent vehicle hits its demand cap and spills over to V2
    d_weighted_cap = {"V1": 22.0, "V2": 22.0}
    res_w_cap = allocate_power(d_weighted_cap, cap_kw=30.0, weights=w_deadline)
    assert math.isclose(res_w_cap["V1"], 22.0, rel_tol=1e-9)
    assert math.isclose(res_w_cap["V2"], 8.0, rel_tol=1e-9)
    assert sum(res_w_cap.values()) <= 30.0 + 1e-9
    assert all(res_w_cap[k] <= d_weighted_cap[k] + 1e-12 for k in d_weighted_cap)

    # Slack floor check (< 1.0 clamped to 1.0)
    w_tight = weights_from_slack({"V1": -5.0, "V2": 0.5, "V3": 2.0})
    assert math.isclose(w_tight["V1"], 0.4, rel_tol=1e-9)
    assert math.isclose(w_tight["V2"], 0.4, rel_tol=1e-9)
    assert math.isclose(w_tight["V3"], 0.2, rel_tol=1e-9)

    print("power_allocator.py self-tests passed.")
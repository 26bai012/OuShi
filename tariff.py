from __future__ import annotations

import math

import config


def price_at(t: float) -> float:
    """Return electricity tariff (INR/kWh) at minute t using modulo-day windows."""
    minute_of_day = t % config.DAY_MINUTES
    for w_start, w_end, price in config.TARIFF_WINDOWS:
        if w_start <= minute_of_day < w_end:
            return float(price)
    return float(config.TARIFF_WINDOWS[-1][2])


def session_cost(start: float, end: float, kw: float) -> float:
    """Return total charging cost (INR) for constant power kw over [start, end)."""
    if end <= start or kw <= 0.0:
        return 0.0

    day_len = float(config.DAY_MINUTES)
    start_day = math.floor(start / day_len)
    end_day = math.ceil(end / day_len) - 1

    total_cost = 0.0
    for day_idx in range(start_day, end_day + 1):
        day_offset = day_idx * day_len
        for w_start, w_end, price in config.TARIFF_WINDOWS:
            seg_start = max(start, day_offset + w_start)
            seg_end = min(end, day_offset + w_end)
            if seg_end > seg_start:
                overlap_hours = (seg_end - seg_start) / 60.0
                total_cost += kw * overlap_hours * price

    return total_cost


if __name__ == "__main__":
    assert price_at(0.0) == 6.0
    assert price_at(359.9) == 6.0
    assert price_at(360.0) == 8.0
    assert price_at(1020.0) == 12.0
    assert price_at(1320.0) == 6.0
    assert price_at(1440.0) == 6.0
    assert price_at(1800.0) == 8.0

    # Invalid / zero-length intervals
    assert session_cost(400.0, 400.0, 22.0) == 0.0
    assert session_cost(420.0, 400.0, 22.0) == 0.0

    # Single window: 60 min at 10 kW @ 6 INR/kWh = 60 INR
    assert math.isclose(session_cost(60.0, 120.0, 10.0), 60.0, rel_tol=1e-9)

    # Across a price boundary: 340..380 min at 22 kW
    # 20 min @ 6 INR/kWh + 20 min @ 8 INR/kWh = 44.0 + 58.666666... = 102.666666...
    expected_boundary = (20.0 / 60.0) * 22.0 * 6.0 + (20.0 / 60.0) * 22.0 * 8.0
    assert math.isclose(session_cost(340.0, 380.0, 22.0), expected_boundary, rel_tol=1e-9)

    # Crossing midnight: 1410..1470 min at 12 kW (both sides @ 6 INR/kWh)
    assert math.isclose(session_cost(1410.0, 1470.0, 12.0), 72.0, rel_tol=1e-9)

    print("tariff.py self-tests passed.")
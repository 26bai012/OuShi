from __future__ import annotations

from models import Vehicle


def validate(v: Vehicle, now: float) -> tuple[bool, str]:
    """Validate an incoming vehicle charging request against basic constraints."""
    if not (0.0 <= v.soc_now < v.soc_target <= 1.0):
        return (False, "bad charge levels")
    if v.deadline <= now:
        return (False, "deadline passed")
    if v.connector not in ("AC", "DC"):
        return (False, "unknown connector")
    if v.battery_kwh <= 0 or v.max_kw <= 0:
        return (False, "bad battery")
    return (True, "OK")


if __name__ == "__main__":
    valid_v = Vehicle(
        vid="V01",
        battery_kwh=60.0,
        soc_now=0.25,
        soc_target=0.85,
        max_kw=22.0,
        connector="AC",
        arrival=490.0,
        deadline=620.0,
    )
    assert validate(valid_v, 490.0) == (True, "OK")

    bad_soc_order = Vehicle("V02", 60.0, 0.80, 0.50, 22.0, "AC", 490.0, 620.0)
    assert validate(bad_soc_order, 490.0) == (False, "bad charge levels")

    bad_soc_equal = Vehicle("V03", 60.0, 0.50, 0.50, 22.0, "AC", 490.0, 620.0)
    assert validate(bad_soc_equal, 490.0) == (False, "bad charge levels")

    bad_soc_range = Vehicle("V04", 60.0, -0.1, 0.90, 22.0, "AC", 490.0, 620.0)
    assert validate(bad_soc_range, 490.0) == (False, "bad charge levels")

    bad_deadline = Vehicle("V05", 60.0, 0.20, 0.90, 22.0, "AC", 490.0, 480.0)
    assert validate(bad_deadline, 490.0) == (False, "deadline passed")

    bad_deadline_eq = Vehicle("V06", 60.0, 0.20, 0.90, 22.0, "AC", 490.0, 490.0)
    assert validate(bad_deadline_eq, 490.0) == (False, "deadline passed")

    bad_conn = Vehicle("V07", 60.0, 0.20, 0.90, 22.0, "CHAdeMO", 490.0, 620.0)
    assert validate(bad_conn, 490.0) == (False, "unknown connector")

    bad_batt = Vehicle("V08", 0.0, 0.20, 0.90, 22.0, "DC", 490.0, 620.0)
    assert validate(bad_batt, 490.0) == (False, "bad battery")

    bad_kw = Vehicle("V09", 60.0, 0.20, 0.90, -5.0, "DC", 490.0, 620.0)
    assert validate(bad_kw, 490.0) == (False, "bad battery")

    print("validator.py self-test passed (9/9 assertions).")

    

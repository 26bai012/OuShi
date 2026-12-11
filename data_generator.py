from __future__ import annotations

import csv
import os
import random
from dataclasses import fields

import config
from models import ChargingPoint, Station, Vehicle


def generate_stations() -> list[Station]:
    """Build Station and ChargingPoint instances from config.STATION_SPECS."""
    stations: list[Station] = []
    for spec in config.STATION_SPECS:
        points = [
            ChargingPoint(pid=pid, max_kw=float(max_kw), connector=conn)
            for pid, max_kw, conn in spec["points"]
        ]
        stations.append(
            Station(
                sid=spec["sid"],
                x=float(spec["x"]),
                y=float(spec["y"]),
                site_cap_kw=float(spec["cap"]),
                points=points,
            )
        )
    return stations


def generate_vehicles(seed: int = 42, n: int = 15) -> list[Vehicle]:
    """Generate deterministic rush-hour EV requests including 2 invalid test cases."""
    rng = random.Random(seed)
    vehicles: list[Vehicle] = []

    for idx in range(1, n + 1):
        vid = f"V{idx:02d}"
        arrival = round(rng.uniform(480.0, 540.0), 2)
        battery_kwh = round(rng.uniform(40.0, 80.0), 1)
        soc_now = round(rng.uniform(0.10, 0.45), 2)
        soc_target = round(rng.uniform(0.80, 1.00), 2)
        max_kw = round(rng.uniform(7.0, 50.0), 1)
        connector = "AC" if rng.random() < 0.8 else "DC"
        x = round(rng.uniform(0.0, 10.0), 2)
        y = round(rng.uniform(0.0, 10.0), 2)
        deadline = round(arrival + rng.uniform(90.0, 240.0), 2)

        if vid == "V13":
            soc_target = round(soc_now * 0.5, 2)
        elif vid == "V14":
            deadline = round(arrival - rng.uniform(10.0, 60.0), 2)

        vehicles.append(
            Vehicle(
                vid=vid,
                battery_kwh=battery_kwh,
                soc_now=soc_now,
                soc_target=soc_target,
                max_kw=max_kw,
                connector=connector,
                arrival=arrival,
                deadline=deadline,
                x=x,
                y=y,
                priority=1,
            )
        )

    valid_indices = [i for i, v in enumerate(vehicles) if v.vid not in ("V13", "V14")]
    urgent_count = min(2, len(valid_indices))
    for i in rng.sample(valid_indices, k=urgent_count):
        vehicles[i].priority = 2

    vehicles.sort(key=lambda v: (v.arrival, v.vid))
    return vehicles


def save_csv(stations: list[Station], vehicles: list[Vehicle]) -> None:
    """Write generated station points and vehicles to data/stations.csv and data/vehicles.csv."""
    os.makedirs("data", exist_ok=True)

    stations_path = os.path.join("data", "stations.csv")
    with open(stations_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["sid", "x", "y", "cap", "pid", "max_kw", "connector"])
        for s in stations:
            for p in s.points:
                writer.writerow([s.sid, s.x, s.y, s.site_cap_kw, p.pid, p.max_kw, p.connector])

    vehicles_path = os.path.join("data", "vehicles.csv")
    vehicle_fields = [fld.name for fld in fields(Vehicle)]
    with open(vehicles_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(vehicle_fields)
        for v in vehicles:
            writer.writerow([getattr(v, name) for name in vehicle_fields])


if __name__ == "__main__":
    from validator import validate

    stations = generate_stations()
    vehicles = generate_vehicles(seed=config.RANDOM_SEED, n=config.N_VEHICLES)

    print("Stations:")
    for s in stations:
        pts = ", ".join(f"{p.pid}({p.connector},{p.max_kw}kW)" for p in s.points)
        print(f"  {s.sid} at ({s.x}, {s.y}) cap={s.site_cap_kw}kW -> {pts}")

    print("\nVehicles:")
    print(f"{'VID':<4} {'Arr':>6} {'Dead':>6} {'Conn':<4} {'SoC':>11} {'kWh':>5} {'kW':>5} {'Pri':>3}  Validation")
    for v in vehicles:
        ok, reason = validate(v, v.arrival)
        soc_str = f"{v.soc_now:.2f}->{v.soc_target:.2f}"
        status = "OK" if ok else f"REJECT ({reason})"
        print(
            f"{v.vid:<4} {v.arrival:>6.1f} {v.deadline:>6.1f} {v.connector:<4} "
            f"{soc_str:>11} {v.battery_kwh:>5.1f} {v.max_kw:>5.1f} {v.priority:>3}  {status}"
        )

    save_csv(stations, vehicles)
    print("\nSaved data/stations.csv and data/vehicles.csv")


    

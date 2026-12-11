from __future__ import annotations

DAY_MINUTES = 1440
AVG_SPEED_KMH = 40.0
TAPER_START_SOC = 0.8          # full power up to 80%
TAPER_POWER_FACTOR = 0.5       # half power above 80%
TARIFF_WINDOWS = [(0, 360, 6.0), (360, 1020, 8.0), (1020, 1320, 12.0), (1320, 1440, 6.0)]  # (start_min, end_min, INR/kWh)
POLICIES = ["FCFS", "SJF", "EDF", "COST_PEAK"]
SCORE_WEIGHTS = {"time": 0.4, "cost": 0.25, "peak": 0.2, "unmet": 0.15}
URGENT_BONUS = 0.2
AGING_PER_MIN = 0.002
RANDOM_SEED = 42
N_VEHICLES = 15
STATION_SPECS = [
    {"sid": "S1", "x": 2.0, "y": 3.0, "cap": 30.0, "points": [("S1P1", 22.0, "AC"), ("S1P2", 22.0, "AC")]},
    {"sid": "S2", "x": 8.0, "y": 1.0, "cap": 22.0, "points": [("S2P1", 22.0, "AC")]},
    {"sid": "S3", "x": 5.0, "y": 9.0, "cap": 50.0, "points": [("S3P1", 50.0, "DC")]},
]

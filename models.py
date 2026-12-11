from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional

class EventType:
    REQUEST = "REQUEST"; ARRIVAL = "ARRIVAL"; START_CHARGE = "START_CHARGE"
    FINISH_CHARGE = "FINISH_CHARGE"; DEADLINE = "DEADLINE"
    POINT_FAULT = "POINT_FAULT"; GRID_DROP = "GRID_DROP"; VEHICLE_DELAY = "VEHICLE_DELAY"

class VState:
    REQUESTED = "REQUESTED"; REJECTED = "REJECTED"; ASSIGNED = "ASSIGNED"; EN_ROUTE = "EN_ROUTE"
    WAITING = "WAITING"; CHARGING = "CHARGING"; COMPLETED = "COMPLETED"; PARTIAL = "PARTIALLY_CHARGED"

@dataclass
class Vehicle:
    vid: str
    battery_kwh: float
    soc_now: float
    soc_target: float
    max_kw: float
    connector: str              # "AC" or "DC"
    arrival: float              # minute the request is sent
    deadline: float             # latest departure minute
    x: float = 0.0
    y: float = 0.0
    priority: int = 1           # 1 normal, 2 urgent
    state: str = VState.REQUESTED
    soc_final: float = 0.0

@dataclass
class ChargingPoint:
    pid: str
    max_kw: float
    connector: str
    online: bool = True
    busy_until: float = 0.0
    current_vid: Optional[str] = None
    def is_free(self) -> bool: return self.online and self.current_vid is None
    def is_compatible(self, v: "Vehicle") -> bool: return self.online and self.connector == v.connector

@dataclass
class Reservation:
    vid: str
    sid: str
    expected_arrival: float
    expected_start: float = 0.0
    expected_end: float = 0.0
    est_cost: float = 0.0
    status: str = "PENDING"     # PENDING, ACTIVE, DONE, CANCELLED

@dataclass
class Station:
    sid: str
    x: float
    y: float
    site_cap_kw: float
    points: list = field(default_factory=list)   # list[ChargingPoint]
    queue: list = field(default_factory=list)    # list[Reservation]

@dataclass
class ScoreResult:
    sid: str
    score: float
    t_travel: float
    t_wait: float
    t_charge: float
    cost: float
    unmet_kwh: float
    peak_ratio: float
    feasible: bool

@dataclass
class Guidance:
    vid: str
    sid: str
    eta: float
    expected_wait: float
    expected_cost: float
    expected_start: float
    expected_end: float

@dataclass
class Session:
    vid: str
    sid: str
    pid: str
    start: float
    end: float = 0.0
    energy_needed: float = 0.0
    energy_delivered: float = 0.0
    allocated_kw: float = 0.0
    cost: float = 0.0
    wait: float = 0.0

@dataclass(order=True)
class Event:
    time: float
    seq: int
    type: str = field(compare=False)
    payload: dict = field(compare=False, default_factory=dict)

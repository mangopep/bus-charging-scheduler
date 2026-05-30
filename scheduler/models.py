from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any


class SchedulerError(Exception):
    """Base exception for user-facing scheduler failures."""


class ValidationError(SchedulerError):
    """Raised when a scenario or schedule violates required constraints."""


@dataclass(frozen=True)
class Battery:
    range_km: int
    reserve_km: int = 0

    @property
    def usable_range_km(self) -> int:
        return self.range_km - self.reserve_km


@dataclass(frozen=True)
class ChargingPolicy:
    mode: str
    default_charge_minutes: int


@dataclass(frozen=True)
class Segment:
    start: str
    end: str
    distance_km: int


@dataclass(frozen=True)
class Route:
    nodes: tuple[str, ...]
    segments: tuple[Segment, ...]


@dataclass(frozen=True)
class Station:
    id: str
    charger_count: int
    charge_minutes: int | None = None


@dataclass(frozen=True)
class Weights:
    individual: float = 1.0
    operator: float = 1.0
    overall: float = 1.0

    def get(self, key: str, default: float = 0.0) -> float:
        return float(getattr(self, key, default))


@dataclass(frozen=True)
class SchedulerConfig:
    max_charging_stops_per_bus: int = 4
    local_search_passes: int = 8


@dataclass(frozen=True)
class Bus:
    id: str
    operator: str
    origin: str
    destination: str
    departure_time: str
    departure_minute: int


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    description: str
    speed_kmph: int
    battery: Battery
    charging_policy: ChargingPolicy
    route: Route
    stations: tuple[Station, ...]
    weights: Weights
    scheduler_config: SchedulerConfig
    buses: tuple[Bus, ...]

    @property
    def stations_by_id(self) -> dict[str, Station]:
        return {station.id: station for station in self.stations}


@dataclass(frozen=True)
class ChargingPlan:
    stations: tuple[str, ...]


@dataclass(frozen=True)
class TimelineEvent:
    event_type: str
    node: str
    time_minute: int | None = None
    arrival_minute: int | None = None
    wait_minutes: int = 0
    charge_start_minute: int | None = None
    charge_end_minute: int | None = None


@dataclass(frozen=True)
class ChargeSession:
    station_id: str
    charger_index: int
    bus_id: str
    operator: str
    arrival_minute: int
    charge_start_minute: int
    charge_end_minute: int
    wait_minutes: int


@dataclass(frozen=True)
class BusSchedule:
    bus: Bus
    selected_plan: ChargingPlan
    timeline: tuple[TimelineEvent, ...]
    charge_sessions: tuple[ChargeSession, ...]
    total_wait_minutes: int
    final_arrival_minute: int
    ideal_arrival_minute: int

    @property
    def final_delay_minutes(self) -> int:
        return self.final_arrival_minute - self.ideal_arrival_minute


@dataclass(frozen=True)
class ScheduleMetrics:
    objective_score: float
    individual_penalty: float
    operator_penalty: float
    overall_penalty: float
    total_wait_minutes: int
    max_wait_minutes: int
    average_wait_minutes: float
    operator_average_waits: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class ScheduleResult:
    scenario_id: str
    status: str
    metrics: ScheduleMetrics
    bus_schedules: tuple[BusSchedule, ...]
    station_schedules: dict[str, tuple[ChargeSession, ...]]
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


def parse_time_to_minute(value: str) -> int:
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time '{value}'. Expected HH:MM.")
    hour = int(parts[0])
    minute = int(parts[1])
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError(f"Invalid time '{value}'. Expected HH:MM in 24-hour time.")
    return hour * 60 + minute


def format_minute(value: int) -> str:
    day = value // 1440
    minute_of_day = value % 1440
    hour = minute_of_day // 60
    minute = minute_of_day % 60
    suffix = f" (+{day}d)" if day else ""
    return f"{hour:02d}:{minute:02d}{suffix}"


def scenario_from_dict(raw: dict[str, Any]) -> Scenario:
    battery = Battery(
        range_km=int(raw["battery"]["range_km"]),
        reserve_km=int(raw["battery"].get("reserve_km", 0)),
    )
    charging_policy = ChargingPolicy(
        mode=str(raw["charging_policy"]["mode"]),
        default_charge_minutes=int(raw["charging_policy"]["default_charge_minutes"]),
    )
    route = Route(
        nodes=tuple(str(node) for node in raw["route"]["nodes"]),
        segments=tuple(
            Segment(
                start=str(segment["from"]),
                end=str(segment["to"]),
                distance_km=int(segment["distance_km"]),
            )
            for segment in raw["route"]["segments"]
        ),
    )
    stations = tuple(
        Station(
            id=str(station["id"]),
            charger_count=int(station["charger_count"]),
            charge_minutes=(
                int(station["charge_minutes"])
                if station.get("charge_minutes") is not None
                else None
            ),
        )
        for station in raw["stations"]
    )
    weights_raw = raw.get("weights", {})
    weights = Weights(
        individual=float(weights_raw.get("individual", 1.0)),
        operator=float(weights_raw.get("operator", 1.0)),
        overall=float(weights_raw.get("overall", 1.0)),
    )
    config_raw = raw.get("scheduler_config", {})
    config = SchedulerConfig(
        max_charging_stops_per_bus=int(config_raw.get("max_charging_stops_per_bus", 4)),
        local_search_passes=int(config_raw.get("local_search_passes", 8)),
    )
    buses = tuple(
        Bus(
            id=str(bus["id"]),
            operator=str(bus["operator"]),
            origin=str(bus["origin"]),
            destination=str(bus["destination"]),
            departure_time=str(bus["departure_time"]),
            departure_minute=parse_time_to_minute(str(bus["departure_time"])),
        )
        for bus in raw["buses"]
    )
    return Scenario(
        id=str(raw["id"]),
        name=str(raw["name"]),
        description=str(raw.get("description", "")),
        speed_kmph=int(raw["speed_kmph"]),
        battery=battery,
        charging_policy=charging_policy,
        route=route,
        stations=stations,
        weights=weights,
        scheduler_config=config,
        buses=buses,
    )


def load_scenario(path: str | Path) -> Scenario:
    with Path(path).open("r", encoding="utf-8") as handle:
        raw = json.load(handle)
    return scenario_from_dict(raw)


def scenario_to_input_rows(scenario: Scenario) -> list[dict[str, str]]:
    return [
        {
            "Bus ID": bus.id,
            "Operator": bus.operator,
            "Direction": f"{bus.origin} -> {bus.destination}",
            "Departure": bus.departure_time,
        }
        for bus in scenario.buses
    ]

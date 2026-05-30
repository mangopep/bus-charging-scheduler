from __future__ import annotations

from collections import Counter

from .models import Scenario, ScheduleResult, ValidationError
from .options import (
    distance_between_on_path,
    generate_feasible_plans_for_bus,
    path_nodes,
    station_charge_minutes,
)


def _duplicates(values: list[str]) -> list[str]:
    counts = Counter(values)
    return sorted(value for value, count in counts.items() if count > 1)


def validate_scenario(scenario: Scenario) -> None:
    errors: list[str] = []
    if not scenario.id:
        errors.append("Scenario id is required.")
    if scenario.speed_kmph <= 0:
        errors.append("speed_kmph must be positive.")
    if scenario.battery.range_km <= 0:
        errors.append("battery.range_km must be positive.")
    if scenario.battery.reserve_km < 0:
        errors.append("battery.reserve_km cannot be negative.")
    if scenario.battery.reserve_km >= scenario.battery.range_km:
        errors.append("battery.reserve_km must be lower than battery.range_km.")
    if scenario.charging_policy.default_charge_minutes <= 0:
        errors.append("charging_policy.default_charge_minutes must be positive.")
    if scenario.scheduler_config.max_charging_stops_per_bus < 0:
        errors.append("max_charging_stops_per_bus cannot be negative.")
    if scenario.scheduler_config.local_search_passes < 0:
        errors.append("local_search_passes cannot be negative.")
    for name, value in vars(scenario.weights).items():
        if value < 0:
            errors.append(f"Weight '{name}' cannot be negative.")

    nodes = list(scenario.route.nodes)
    duplicate_nodes = _duplicates(nodes)
    if duplicate_nodes:
        errors.append(f"Duplicate route nodes: {', '.join(duplicate_nodes)}.")
    if len(scenario.route.segments) != max(0, len(nodes) - 1):
        errors.append("Route must have exactly one segment between each adjacent node.")
    for index, segment in enumerate(scenario.route.segments):
        if segment.distance_km <= 0:
            errors.append(f"Segment {segment.start}->{segment.end} distance must be positive.")
        if index < len(nodes) - 1:
            expected = (nodes[index], nodes[index + 1])
            if (segment.start, segment.end) != expected:
                errors.append(
                    f"Segment {index} must connect {expected[0]} to {expected[1]}."
                )

    station_ids = [station.id for station in scenario.stations]
    duplicate_stations = _duplicates(station_ids)
    if duplicate_stations:
        errors.append(f"Duplicate station ids: {', '.join(duplicate_stations)}.")
    endpoints = {nodes[0], nodes[-1]} if nodes else set()
    for station in scenario.stations:
        if station.id not in nodes:
            errors.append(f"Station {station.id} is not on the route.")
        if station.id in endpoints:
            errors.append(f"Station {station.id} cannot be a scheduled endpoint.")
        if station.charger_count <= 0:
            errors.append(f"Station {station.id} charger_count must be positive.")
        if station.charge_minutes is not None and station.charge_minutes <= 0:
            errors.append(f"Station {station.id} charge_minutes must be positive.")

    bus_ids = [bus.id for bus in scenario.buses]
    duplicate_buses = _duplicates(bus_ids)
    if duplicate_buses:
        errors.append(f"Duplicate bus ids: {', '.join(duplicate_buses)}.")
    for bus in scenario.buses:
        if bus.origin not in nodes:
            errors.append(f"Bus {bus.id} origin {bus.origin} is not on the route.")
        if bus.destination not in nodes:
            errors.append(f"Bus {bus.id} destination {bus.destination} is not on the route.")
        if bus.origin == bus.destination:
            errors.append(f"Bus {bus.id} origin and destination must differ.")
        if not bus.operator:
            errors.append(f"Bus {bus.id} operator is required.")

    if errors:
        raise ValidationError("\n".join(errors))

    infeasible: list[str] = []
    for bus in scenario.buses:
        if not generate_feasible_plans_for_bus(scenario, bus):
            infeasible.append(bus.id)
    if infeasible:
        raise ValidationError(
            "No feasible charging plan for buses: " + ", ".join(infeasible)
        )


def validate_schedule(scenario: Scenario, result: ScheduleResult) -> None:
    errors: list[str] = []
    schedules_by_bus = {schedule.bus.id: schedule for schedule in result.bus_schedules}
    if set(schedules_by_bus) != {bus.id for bus in scenario.buses}:
        errors.append("Schedule does not contain exactly one schedule per bus.")

    for bus in scenario.buses:
        schedule = schedules_by_bus.get(bus.id)
        if not schedule:
            continue
        path = path_nodes(scenario, bus.origin, bus.destination)
        previous = bus.origin
        for station_id in schedule.selected_plan.stations:
            gap = distance_between_on_path(scenario, path, previous, station_id)
            if gap > scenario.battery.usable_range_km:
                errors.append(
                    f"Bus {bus.id} exceeds range from {previous} to {station_id}: {gap} km."
                )
            previous = station_id
        final_gap = distance_between_on_path(scenario, path, previous, bus.destination)
        if final_gap > scenario.battery.usable_range_km:
            errors.append(
                f"Bus {bus.id} exceeds range from {previous} to {bus.destination}: {final_gap} km."
            )
        if schedule.final_arrival_minute < bus.departure_minute:
            errors.append(f"Bus {bus.id} arrives before it departs.")
        if schedule.timeline[-1].node != bus.destination:
            errors.append(f"Bus {bus.id} does not end at destination {bus.destination}.")
        for session in schedule.charge_sessions:
            expected_duration = station_charge_minutes(scenario, session.station_id)
            actual_duration = session.charge_end_minute - session.charge_start_minute
            if actual_duration != expected_duration:
                errors.append(
                    f"Bus {bus.id} charge at {session.station_id} lasts {actual_duration}, expected {expected_duration}."
                )

    for station in scenario.stations:
        sessions = result.station_schedules.get(station.id, ())
        by_charger: dict[int, list] = {}
        for session in sessions:
            if session.charger_index < 0 or session.charger_index >= station.charger_count:
                errors.append(
                    f"Station {station.id} has invalid charger index {session.charger_index}."
                )
            by_charger.setdefault(session.charger_index, []).append(session)
        for charger_index, charger_sessions in by_charger.items():
            ordered = sorted(charger_sessions, key=lambda item: item.charge_start_minute)
            for previous, current in zip(ordered, ordered[1:]):
                if current.charge_start_minute < previous.charge_end_minute:
                    errors.append(
                        f"Station {station.id} charger {charger_index} overlaps "
                        f"{previous.bus_id} and {current.bus_id}."
                    )

    if errors:
        raise ValidationError("\n".join(errors))

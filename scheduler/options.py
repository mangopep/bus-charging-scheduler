from __future__ import annotations

from functools import lru_cache

from .models import Bus, ChargingPlan, Scenario, Station


def node_indices(scenario: Scenario) -> dict[str, int]:
    return {node: index for index, node in enumerate(scenario.route.nodes)}


def path_nodes(scenario: Scenario, origin: str, destination: str) -> tuple[str, ...]:
    indices = node_indices(scenario)
    start = indices[origin]
    end = indices[destination]
    if start <= end:
        return scenario.route.nodes[start : end + 1]
    return tuple(reversed(scenario.route.nodes[end : start + 1]))


def segment_distance_map(scenario: Scenario) -> dict[frozenset[str], int]:
    return {
        frozenset((segment.start, segment.end)): segment.distance_km
        for segment in scenario.route.segments
    }


def distance_between_on_path(
    scenario: Scenario,
    path: tuple[str, ...],
    start_node: str,
    end_node: str,
) -> int:
    start_index = path.index(start_node)
    end_index = path.index(end_node)
    if start_index > end_index:
        raise ValueError(f"{end_node} is not ahead of {start_node} on path {path}.")
    distances = segment_distance_map(scenario)
    total = 0
    for index in range(start_index, end_index):
        total += distances[frozenset((path[index], path[index + 1]))]
    return total


def route_distance(scenario: Scenario, origin: str, destination: str) -> int:
    path = path_nodes(scenario, origin, destination)
    return distance_between_on_path(scenario, path, origin, destination)


def station_charge_minutes(scenario: Scenario, station_id: str) -> int:
    station = scenario.stations_by_id[station_id]
    return station.charge_minutes or scenario.charging_policy.default_charge_minutes


def path_station_ids(scenario: Scenario, bus: Bus) -> tuple[str, ...]:
    station_ids = set(scenario.stations_by_id)
    path = path_nodes(scenario, bus.origin, bus.destination)
    return tuple(node for node in path[1:-1] if node in station_ids)


def generate_feasible_plans_for_bus(scenario: Scenario, bus: Bus) -> tuple[ChargingPlan, ...]:
    path = path_nodes(scenario, bus.origin, bus.destination)
    stations_on_path = path_station_ids(scenario, bus)
    usable_range = scenario.battery.usable_range_km
    max_stops = scenario.scheduler_config.max_charging_stops_per_bus
    plans: set[tuple[str, ...]] = set()

    @lru_cache(maxsize=None)
    def distance(start: str, end: str) -> int:
        return distance_between_on_path(scenario, path, start, end)

    def dfs(current_node: str, selected: tuple[str, ...]) -> None:
        if distance(current_node, bus.destination) <= usable_range:
            plans.add(selected)
            return
        if len(selected) >= max_stops:
            return

        current_index = path.index(current_node)
        for station_id in stations_on_path:
            station_index = path.index(station_id)
            if station_index <= current_index:
                continue
            if distance(current_node, station_id) <= usable_range:
                dfs(station_id, selected + (station_id,))

    dfs(bus.origin, ())
    return tuple(ChargingPlan(stations=plan) for plan in sorted(plans, key=lambda p: (len(p), p)))


def generate_feasible_plans(scenario: Scenario) -> dict[str, tuple[ChargingPlan, ...]]:
    return {
        bus.id: generate_feasible_plans_for_bus(scenario, bus)
        for bus in scenario.buses
    }


def minimum_required_charge_minutes(
    scenario: Scenario,
    plans: tuple[ChargingPlan, ...],
) -> int:
    if not plans:
        return 0
    return min(
        sum(station_charge_minutes(scenario, station_id) for station_id in plan.stations)
        for plan in plans
    )


def charger_count_for_station(scenario: Scenario, station_id: str) -> int:
    station: Station = scenario.stations_by_id[station_id]
    return station.charger_count

from __future__ import annotations

from collections import defaultdict

from .models import (
    Bus,
    BusSchedule,
    ChargeSession,
    ChargingPlan,
    ScheduleMetrics,
    ScheduleResult,
    Scenario,
    TimelineEvent,
)
from .options import (
    distance_between_on_path,
    generate_feasible_plans,
    minimum_required_charge_minutes,
    path_nodes,
    route_distance,
    station_charge_minutes,
)
from .rules import score_schedule
from .validation import validate_scenario, validate_schedule


StationCalendars = dict[str, list[list[ChargeSession]]]


def solve_scenario(scenario: Scenario) -> ScheduleResult:
    validate_scenario(scenario)
    options_by_bus = generate_feasible_plans(scenario)
    initial_result, plan_choices = _build_initial_schedule(scenario, options_by_bus)

    best_result = initial_result
    best_choices = dict(plan_choices)

    ordered_buses = _ordered_buses(scenario)
    for _ in range(scenario.scheduler_config.local_search_passes):
        improved = False
        for bus in ordered_buses:
            current_plan = best_choices[bus.id]
            for candidate_plan in options_by_bus[bus.id]:
                if candidate_plan == current_plan:
                    continue
                trial_choices = dict(best_choices)
                trial_choices[bus.id] = candidate_plan
                trial_result = _replay_schedule(scenario, options_by_bus, trial_choices)
                if (
                    trial_result.metrics.objective_score
                    < best_result.metrics.objective_score - 1e-9
                ):
                    best_result = trial_result
                    best_choices = trial_choices
                    improved = True
                    break
            if improved:
                continue
        if not improved:
            break

    validate_schedule(scenario, best_result)
    return best_result


def _ordered_buses(scenario: Scenario) -> tuple[Bus, ...]:
    return tuple(sorted(scenario.buses, key=lambda bus: (bus.departure_minute, bus.id)))


def _empty_calendars(scenario: Scenario) -> StationCalendars:
    return {
        station.id: [[] for _ in range(station.charger_count)]
        for station in scenario.stations
    }


def _copy_calendars(calendars: StationCalendars) -> StationCalendars:
    return {
        station_id: [list(charger_sessions) for charger_sessions in station_calendars]
        for station_id, station_calendars in calendars.items()
    }


def _build_initial_schedule(
    scenario: Scenario,
    options_by_bus: dict[str, tuple[ChargingPlan, ...]],
) -> tuple[ScheduleResult, dict[str, ChargingPlan]]:
    calendars = _empty_calendars(scenario)
    schedules: list[BusSchedule] = []
    plan_choices: dict[str, ChargingPlan] = {}

    for bus in _ordered_buses(scenario):
        best_tuple = None
        best_schedule = None
        best_calendars = None
        for plan in options_by_bus[bus.id]:
            trial_calendars = _copy_calendars(calendars)
            candidate = _simulate_bus(
                scenario=scenario,
                bus=bus,
                plan=plan,
                calendars=trial_calendars,
                options_by_bus=options_by_bus,
            )
            trial_result = _make_result(
                scenario=scenario,
                bus_schedules=tuple(schedules + [candidate]),
                calendars=trial_calendars,
            )
            rank = (
                trial_result.metrics.objective_score,
                candidate.total_wait_minutes,
                candidate.final_arrival_minute,
                len(plan.stations),
                plan.stations,
                bus.id,
            )
            if best_tuple is None or rank < best_tuple:
                best_tuple = rank
                best_schedule = candidate
                best_calendars = trial_calendars

        if best_schedule is None or best_calendars is None:
            raise RuntimeError(f"No feasible candidate found for {bus.id}.")
        schedules.append(best_schedule)
        calendars = best_calendars
        plan_choices[bus.id] = best_schedule.selected_plan

    return _make_result(scenario, tuple(schedules), calendars), plan_choices


def _replay_schedule(
    scenario: Scenario,
    options_by_bus: dict[str, tuple[ChargingPlan, ...]],
    plan_choices: dict[str, ChargingPlan],
) -> ScheduleResult:
    calendars = _empty_calendars(scenario)
    schedules = []
    for bus in _ordered_buses(scenario):
        schedules.append(
            _simulate_bus(
                scenario=scenario,
                bus=bus,
                plan=plan_choices[bus.id],
                calendars=calendars,
                options_by_bus=options_by_bus,
            )
        )
    return _make_result(scenario, tuple(schedules), calendars)


def _simulate_bus(
    scenario: Scenario,
    bus: Bus,
    plan: ChargingPlan,
    calendars: StationCalendars,
    options_by_bus: dict[str, tuple[ChargingPlan, ...]],
) -> BusSchedule:
    path = path_nodes(scenario, bus.origin, bus.destination)
    current_node = bus.origin
    current_time = bus.departure_minute
    total_wait = 0
    sessions: list[ChargeSession] = []
    events: list[TimelineEvent] = [
        TimelineEvent(event_type="depart", node=bus.origin, time_minute=bus.departure_minute)
    ]

    for station_id in plan.stations:
        travel_minutes = distance_between_on_path(scenario, path, current_node, station_id)
        arrival = current_time + travel_minutes
        duration = station_charge_minutes(scenario, station_id)
        charger_index, charge_start = _reserve_earliest_slot(
            calendars=calendars,
            station_id=station_id,
            arrival=arrival,
            duration=duration,
        )
        charge_end = charge_start + duration
        wait = charge_start - arrival
        total_wait += wait
        session = ChargeSession(
            station_id=station_id,
            charger_index=charger_index,
            bus_id=bus.id,
            operator=bus.operator,
            arrival_minute=arrival,
            charge_start_minute=charge_start,
            charge_end_minute=charge_end,
            wait_minutes=wait,
        )
        _insert_session(calendars[station_id][charger_index], session)
        sessions.append(session)
        events.append(
            TimelineEvent(
                event_type="charge",
                node=station_id,
                arrival_minute=arrival,
                wait_minutes=wait,
                charge_start_minute=charge_start,
                charge_end_minute=charge_end,
            )
        )
        current_node = station_id
        current_time = charge_end

    final_arrival = current_time + distance_between_on_path(
        scenario, path, current_node, bus.destination
    )
    events.append(
        TimelineEvent(
            event_type="arrive",
            node=bus.destination,
            time_minute=final_arrival,
        )
    )
    ideal_arrival = (
        bus.departure_minute
        + route_distance(scenario, bus.origin, bus.destination)
        + minimum_required_charge_minutes(scenario, options_by_bus[bus.id])
    )

    return BusSchedule(
        bus=bus,
        selected_plan=plan,
        timeline=tuple(events),
        charge_sessions=tuple(sessions),
        total_wait_minutes=total_wait,
        final_arrival_minute=final_arrival,
        ideal_arrival_minute=ideal_arrival,
    )


def _reserve_earliest_slot(
    calendars: StationCalendars,
    station_id: str,
    arrival: int,
    duration: int,
) -> tuple[int, int]:
    best: tuple[int, int] | None = None
    for charger_index, sessions in enumerate(calendars[station_id]):
        candidate_start = arrival
        for session in sorted(sessions, key=lambda item: item.charge_start_minute):
            if candidate_start + duration <= session.charge_start_minute:
                break
            if candidate_start < session.charge_end_minute:
                candidate_start = session.charge_end_minute
        rank = (candidate_start, charger_index)
        if best is None or rank < best:
            best = rank
    if best is None:
        raise RuntimeError(f"Station {station_id} has no chargers.")
    return best[1], best[0]


def _insert_session(sessions: list[ChargeSession], session: ChargeSession) -> None:
    sessions.append(session)
    sessions.sort(key=lambda item: (item.charge_start_minute, item.bus_id))


def _make_result(
    scenario: Scenario,
    bus_schedules: tuple[BusSchedule, ...],
    calendars: StationCalendars,
) -> ScheduleResult:
    station_schedules = _station_schedules_from_calendars(scenario, calendars)
    placeholder_metrics = ScheduleMetrics(
        objective_score=0.0,
        individual_penalty=0.0,
        operator_penalty=0.0,
        overall_penalty=0.0,
        total_wait_minutes=0,
        max_wait_minutes=0,
        average_wait_minutes=0.0,
        operator_average_waits={},
    )
    placeholder = ScheduleResult(
        scenario_id=scenario.id,
        status="success",
        metrics=placeholder_metrics,
        bus_schedules=tuple(sorted(bus_schedules, key=lambda item: (item.bus.departure_minute, item.bus.id))),
        station_schedules=station_schedules,
    )
    breakdown = score_schedule(placeholder, scenario)
    waits = [schedule.total_wait_minutes for schedule in bus_schedules]
    total_wait = sum(waits)
    by_operator: dict[str, list[int]] = defaultdict(list)
    for schedule in bus_schedules:
        by_operator[schedule.bus.operator].append(schedule.total_wait_minutes)
    operator_average_waits = {
        operator: sum(values) / len(values)
        for operator, values in sorted(by_operator.items())
    }
    metrics = ScheduleMetrics(
        objective_score=breakdown.objective_score,
        individual_penalty=breakdown.individual_penalty,
        operator_penalty=breakdown.operator_penalty,
        overall_penalty=breakdown.overall_penalty,
        total_wait_minutes=total_wait,
        max_wait_minutes=max(waits, default=0),
        average_wait_minutes=(total_wait / len(waits) if waits else 0.0),
        operator_average_waits=operator_average_waits,
    )
    return ScheduleResult(
        scenario_id=scenario.id,
        status="success",
        metrics=metrics,
        bus_schedules=placeholder.bus_schedules,
        station_schedules=station_schedules,
    )


def _station_schedules_from_calendars(
    scenario: Scenario,
    calendars: StationCalendars,
) -> dict[str, tuple[ChargeSession, ...]]:
    output: dict[str, tuple[ChargeSession, ...]] = {}
    for station in scenario.stations:
        sessions: list[ChargeSession] = []
        for charger_sessions in calendars[station.id]:
            sessions.extend(charger_sessions)
        output[station.id] = tuple(
            sorted(
                sessions,
                key=lambda item: (
                    item.charge_start_minute,
                    item.charger_index,
                    item.bus_id,
                ),
            )
        )
    return output

from __future__ import annotations

from dataclasses import dataclass

from .models import Scenario, ScheduleResult


class SoftRule:
    name: str
    weight_key: str

    def score(self, schedule: ScheduleResult, scenario: Scenario) -> float:
        raise NotImplementedError


class HardRule:
    name: str

    def validate(self, schedule: ScheduleResult, scenario: Scenario) -> list[str]:
        raise NotImplementedError


@dataclass(frozen=True)
class ObjectiveBreakdown:
    individual_penalty: float
    operator_penalty: float
    overall_penalty: float
    objective_score: float


def score_schedule(schedule: ScheduleResult, scenario: Scenario) -> ObjectiveBreakdown:
    bus_schedules = schedule.bus_schedules
    if not bus_schedules:
        return ObjectiveBreakdown(0.0, 0.0, 0.0, 0.0)

    wait_unit = max(1, scenario.charging_policy.default_charge_minutes)
    normalized_waits = [
        bus_schedule.total_wait_minutes / wait_unit for bus_schedule in bus_schedules
    ]

    max_wait = max(normalized_waits, default=0.0)
    mean_squared_wait = sum(wait * wait for wait in normalized_waits) / len(normalized_waits)
    individual_penalty = max_wait * max_wait + mean_squared_wait

    by_operator: dict[str, list[float]] = {}
    for bus_schedule, normalized_wait in zip(bus_schedules, normalized_waits):
        by_operator.setdefault(bus_schedule.bus.operator, []).append(normalized_wait)

    operator_averages = [
        sum(waits) / len(waits) for waits in by_operator.values() if waits
    ]
    if len(operator_averages) <= 1:
        operator_penalty = 0.0
    else:
        pairwise_disparity = 0.0
        for index, left in enumerate(operator_averages):
            for right in operator_averages[index + 1 :]:
                pairwise_disparity += abs(left - right)
        operator_penalty = len(operator_averages) * pairwise_disparity

    normalized_final_delays = [
        max(0, bus_schedule.final_delay_minutes) / wait_unit
        for bus_schedule in bus_schedules
    ]
    overall_penalty = sum(normalized_final_delays) / len(normalized_final_delays)

    objective = (
        scenario.weights.individual * individual_penalty
        + scenario.weights.operator * operator_penalty
        + scenario.weights.overall * overall_penalty
    )

    return ObjectiveBreakdown(
        individual_penalty=individual_penalty,
        operator_penalty=operator_penalty,
        overall_penalty=overall_penalty,
        objective_score=objective,
    )

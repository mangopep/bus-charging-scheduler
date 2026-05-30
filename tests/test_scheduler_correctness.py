from __future__ import annotations

import json
from pathlib import Path
import unittest

from scheduler.engine import solve_scenario
from scheduler.models import ValidationError, load_scenario, scenario_from_dict
from scheduler.validation import validate_scenario, validate_schedule


SCENARIO_DIR = Path("data/scenarios")


class SchedulerCorrectnessTests(unittest.TestCase):
    def test_all_scenarios_load_and_solve(self) -> None:
        paths = sorted(SCENARIO_DIR.glob("*.json"))
        self.assertEqual(len(paths), 5)
        for path in paths:
            with self.subTest(path=path.name):
                scenario = load_scenario(path)
                validate_scenario(scenario)
                result = solve_scenario(scenario)
                self.assertEqual(result.status, "success")
                self.assertEqual(len(result.bus_schedules), len(scenario.buses))
                validate_schedule(scenario, result)

    def test_scenario_3_has_14_buses(self) -> None:
        scenario = load_scenario(SCENARIO_DIR / "scenario_3_asymmetric_load.json")
        self.assertEqual(len(scenario.buses), 14)

    def test_scenario_4_operator_weight_is_2(self) -> None:
        scenario = load_scenario(SCENARIO_DIR / "scenario_4_operator_heavy.json")
        self.assertEqual(scenario.weights.operator, 2.0)

    def test_duplicate_bus_id_fails_validation(self) -> None:
        raw = _scenario_raw("scenario_1_even_spacing.json")
        raw["buses"][1]["id"] = raw["buses"][0]["id"]
        scenario = scenario_from_dict(raw)
        with self.assertRaises(ValidationError):
            validate_scenario(scenario)

    def test_invalid_scenario_shapes_fail_validation(self) -> None:
        cases = {
            "duplicate route node": lambda raw: raw["route"]["nodes"].__setitem__(1, "Bengaluru"),
            "disconnected segment": lambda raw: raw["route"]["segments"][1].__setitem__("to", "C"),
            "duplicate station id": lambda raw: raw["stations"][1].__setitem__("id", "A"),
            "station at endpoint": lambda raw: raw["stations"][0].__setitem__("id", "Bengaluru"),
            "zero charger count": lambda raw: raw["stations"][0].__setitem__("charger_count", 0),
            "negative weight": lambda raw: raw["weights"].__setitem__("overall", -1.0),
            "reserve equals range": lambda raw: raw["battery"].__setitem__("reserve_km", 240),
            "same origin destination": lambda raw: raw["buses"][0].__setitem__(
                "destination", raw["buses"][0]["origin"]
            ),
        }

        for name, mutate in cases.items():
            with self.subTest(name=name):
                raw = _scenario_raw("scenario_1_even_spacing.json")
                mutate(raw)
                scenario = scenario_from_dict(raw)
                with self.assertRaises(ValidationError):
                    validate_scenario(scenario)

    def test_malformed_departure_time_fails_fast(self) -> None:
        raw = _scenario_raw("scenario_1_even_spacing.json")
        raw["buses"][0]["departure_time"] = "25:00"
        with self.assertRaises(ValueError):
            scenario_from_dict(raw)

    def test_infeasible_battery_range_fails_validation(self) -> None:
        raw = _scenario_raw("scenario_1_even_spacing.json")
        raw["battery"]["range_km"] = 99
        scenario = scenario_from_dict(raw)
        with self.assertRaises(ValidationError):
            validate_scenario(scenario)

    def test_exact_battery_range_boundary_is_feasible(self) -> None:
        raw = _scenario_raw("scenario_1_even_spacing.json")
        raw["battery"]["range_km"] = 220
        raw["scheduler_config"]["max_charging_stops_per_bus"] = 2
        scenario = scenario_from_dict(raw)
        result = solve_scenario(scenario)
        validate_schedule(scenario, result)
        self.assertEqual(result.status, "success")

    def test_zero_weights_still_returns_valid_schedule(self) -> None:
        raw = _scenario_raw("scenario_2_bunched_start.json")
        raw["weights"] = {"individual": 0.0, "operator": 0.0, "overall": 0.0}
        scenario = scenario_from_dict(raw)
        result = solve_scenario(scenario)
        validate_schedule(scenario, result)
        self.assertEqual(result.metrics.objective_score, 0.0)

    def test_identical_arrivals_queue_deterministically_on_one_charger(self) -> None:
        scenario = scenario_from_dict(_minimal_shared_station_raw(charger_count=1))
        result = solve_scenario(scenario)
        validate_schedule(scenario, result)

        sessions = result.station_schedules["S"]
        self.assertEqual([session.bus_id for session in sessions], ["bus-01", "bus-02"])
        self.assertEqual(sessions[0].charge_start_minute, sessions[0].arrival_minute)
        self.assertEqual(sessions[1].charge_start_minute, sessions[0].charge_end_minute)
        self.assertEqual(sessions[1].wait_minutes, 25)

    def test_multiple_chargers_allow_parallel_sessions(self) -> None:
        scenario = scenario_from_dict(_minimal_shared_station_raw(charger_count=2))
        result = solve_scenario(scenario)
        validate_schedule(scenario, result)

        sessions = result.station_schedules["S"]
        self.assertEqual(len(sessions), 2)
        self.assertEqual({session.charger_index for session in sessions}, {0, 1})
        self.assertEqual({session.wait_minutes for session in sessions}, {0})
        self.assertEqual(len({session.charge_start_minute for session in sessions}), 1)

    def test_scenario_4_operator_weight_changes_schedule_signal(self) -> None:
        raw_low = _scenario_raw("scenario_4_operator_heavy.json")
        raw_high = _scenario_raw("scenario_4_operator_heavy.json")
        raw_low["weights"]["operator"] = 1.0
        raw_high["weights"]["operator"] = 2.0

        low = solve_scenario(scenario_from_dict(raw_low))
        high = solve_scenario(scenario_from_dict(raw_high))

        self.assertNotEqual(_schedule_signature(low), _schedule_signature(high))


def _scenario_raw(filename: str):
    path = SCENARIO_DIR / filename
    return json.loads(path.read_text(encoding="utf-8"))


def _minimal_shared_station_raw(charger_count: int):
    return {
        "id": "minimal_shared_station",
        "name": "Minimal shared station",
        "description": "Two buses with identical arrivals at one required station.",
        "speed_kmph": 60,
        "battery": {"range_km": 150, "reserve_km": 0},
        "charging_policy": {
            "mode": "full_charge_fixed_duration",
            "default_charge_minutes": 25,
        },
        "route": {
            "nodes": ["Origin", "S", "Destination"],
            "segments": [
                {"from": "Origin", "to": "S", "distance_km": 100},
                {"from": "S", "to": "Destination", "distance_km": 100},
            ],
        },
        "stations": [
            {"id": "S", "charger_count": charger_count, "charge_minutes": 25}
        ],
        "weights": {"individual": 1.0, "operator": 1.0, "overall": 1.0},
        "scheduler_config": {
            "max_charging_stops_per_bus": 1,
            "local_search_passes": 2,
        },
        "buses": [
            {
                "id": "bus-01",
                "operator": "alpha",
                "origin": "Origin",
                "destination": "Destination",
                "departure_time": "08:00",
            },
            {
                "id": "bus-02",
                "operator": "beta",
                "origin": "Origin",
                "destination": "Destination",
                "departure_time": "08:00",
            },
        ],
    }


def _schedule_signature(result):
    plans = tuple(
        (schedule.bus.id, schedule.selected_plan.stations)
        for schedule in result.bus_schedules
    )
    station_orders = tuple(
        (
            station_id,
            tuple(
                (session.bus_id, session.charge_start_minute)
                for session in sessions
            ),
        )
        for station_id, sessions in sorted(result.station_schedules.items())
    )
    operator_waits = tuple(
        (operator, round(wait, 3))
        for operator, wait in sorted(result.metrics.operator_average_waits.items())
    )
    components = (
        round(result.metrics.individual_penalty, 6),
        round(result.metrics.operator_penalty, 6),
        round(result.metrics.overall_penalty, 6),
    )
    return plans, station_orders, operator_waits, components


if __name__ == "__main__":
    unittest.main()

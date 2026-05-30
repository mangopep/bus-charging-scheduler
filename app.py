from __future__ import annotations

from pathlib import Path

import streamlit as st

from scheduler.engine import solve_scenario
from scheduler.models import (
    ValidationError,
    format_minute,
    load_scenario,
    scenario_to_input_rows,
)
from scheduler.validation import validate_scenario


SCENARIO_DIR = Path("data/scenarios")


def scenario_files() -> list[Path]:
    return sorted(SCENARIO_DIR.glob("*.json"))


@st.cache_data(show_spinner=False)
def load_scenario_by_path(path: str):
    scenario = load_scenario(path)
    validate_scenario(scenario)
    return scenario


@st.cache_data(show_spinner=True)
def solve_scenario_by_path(path: str):
    scenario = load_scenario_by_path(path)
    return solve_scenario(scenario)


def selected_plan_text(stations: tuple[str, ...]) -> str:
    return " -> ".join(stations) if stations else "No intermediate charge"


def wait_text(minutes: int | None) -> str:
    return "" if minutes is None else f"{minutes} min"


def bus_summary_rows(result):
    rows = []
    for schedule in result.bus_schedules:
        rows.append(
            {
                "Bus ID": schedule.bus.id,
                "Operator": schedule.bus.operator,
                "Direction": f"{schedule.bus.origin} -> {schedule.bus.destination}",
                "Departure": schedule.bus.departure_time,
                "Charging Plan": selected_plan_text(schedule.selected_plan.stations),
                "Total Wait": schedule.total_wait_minutes,
                "Final Arrival": format_minute(schedule.final_arrival_minute),
                "Final Delay": schedule.final_delay_minutes,
            }
        )
    return rows


def event_rows(schedule):
    rows = []
    for event in schedule.timeline:
        if event.event_type == "depart":
            rows.append(
                {
                    "Event": "Depart",
                    "Location": event.node,
                    "Time": format_minute(event.time_minute or 0),
                    "Wait": wait_text(None),
                    "Charge Start": "",
                    "Charge End": "",
                }
            )
        elif event.event_type == "arrive":
            rows.append(
                {
                    "Event": "Arrive",
                    "Location": event.node,
                    "Time": format_minute(event.time_minute or 0),
                    "Wait": wait_text(None),
                    "Charge Start": "",
                    "Charge End": "",
                }
            )
        else:
            rows.append(
                {
                    "Event": "Charge",
                    "Location": event.node,
                    "Time": format_minute(event.arrival_minute or 0),
                    "Wait": wait_text(event.wait_minutes),
                    "Charge Start": format_minute(event.charge_start_minute or 0),
                    "Charge End": format_minute(event.charge_end_minute or 0),
                }
            )
    return rows


def station_rows(result, station_id: str):
    rows = []
    for index, session in enumerate(result.station_schedules.get(station_id, ()), start=1):
        rows.append(
            {
                "Order": index,
                "Charger": session.charger_index + 1,
                "Bus ID": session.bus_id,
                "Operator": session.operator,
                "Arrives": format_minute(session.arrival_minute),
                "Wait": session.wait_minutes,
                "Charge Start": format_minute(session.charge_start_minute),
                "Charge End": format_minute(session.charge_end_minute),
            }
        )
    return rows


def main() -> None:
    st.set_page_config(page_title="Bus Charging Scheduler", layout="wide")
    st.title("Bus Charging Scheduler")

    files = scenario_files()
    if not files:
        st.error("No scenarios found in data/scenarios.")
        return

    labels = {}
    for path in files:
        try:
            scenario = load_scenario_by_path(str(path))
            labels[scenario.name] = path
        except Exception:
            labels[path.name] = path

    selected_label = st.selectbox("Scenario", list(labels))
    selected_path = labels[selected_label]

    try:
        scenario = load_scenario_by_path(str(selected_path))
        result = solve_scenario_by_path(str(selected_path))
    except ValidationError as exc:
        st.error(str(exc))
        return
    except Exception as exc:
        st.exception(exc)
        return

    st.subheader("Scenario Input")
    left, middle, right = st.columns(3)
    left.metric("Buses", len(scenario.buses))
    middle.metric("Stations", len(scenario.stations))
    right.metric("Route", f"{scenario.route.nodes[0]} -> {scenario.route.nodes[-1]}")

    st.write(scenario.description)
    st.json(
        {
            "weights": vars(scenario.weights),
            "battery": vars(scenario.battery),
            "charging_policy": vars(scenario.charging_policy),
            "scheduler_config": vars(scenario.scheduler_config),
        },
        expanded=False,
    )
    st.dataframe(scenario_to_input_rows(scenario), width="stretch", hide_index=True)

    st.subheader("Schedule Metrics")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Objective", f"{result.metrics.objective_score:.3f}")
    c2.metric("Total Wait", f"{result.metrics.total_wait_minutes} min")
    c3.metric("Max Wait", f"{result.metrics.max_wait_minutes} min")
    c4.metric("Average Wait", f"{result.metrics.average_wait_minutes:.1f} min")

    with st.expander("Objective components"):
        st.dataframe(
            [
                {
                    "Individual Penalty": result.metrics.individual_penalty,
                    "Operator Penalty": result.metrics.operator_penalty,
                    "Overall Penalty": result.metrics.overall_penalty,
                }
            ],
            width="stretch",
            hide_index=True,
        )
        st.dataframe(
            [
                {"Operator": operator, "Average Wait": wait}
                for operator, wait in result.metrics.operator_average_waits.items()
            ],
            width="stretch",
            hide_index=True,
        )

    st.subheader("Per-Bus Timetable")
    st.dataframe(bus_summary_rows(result), width="stretch", hide_index=True)
    for schedule in result.bus_schedules:
        with st.expander(f"{schedule.bus.id} timeline"):
            st.dataframe(event_rows(schedule), width="stretch", hide_index=True)

    st.subheader("Per-Station Charging Order")
    tabs = st.tabs([station.id for station in scenario.stations])
    for tab, station in zip(tabs, scenario.stations):
        with tab:
            st.dataframe(
                station_rows(result, station.id),
                width="stretch",
                hide_index=True,
            )


if __name__ == "__main__":
    main()

# Bus Charging Scheduler Architecture

## 1. Problem Summary

This project schedules electric buses on a bidirectional route:

```text
Bengaluru -> A -> B -> C -> D -> Kochi
```

Buses travel in both directions and share the same intermediate charging stations. Each bus starts with a full battery at its origin. The endpoints have slow chargers and are outside the scheduling problem. Stations `A`, `B`, `C`, and `D` are the schedulable resources.

The scheduler must decide:

- which stations each bus charges at
- when each bus charges
- the order of buses at every station
- each bus's final route timeline

The output must always satisfy hard physical and resource constraints while optimizing soft goals for individual wait, operator fairness, and overall network efficiency.

## 2. Design Goals

The main design goal is to solve the current assignment without hardcoding the current world.

The current scenarios are small:

- 4 charging stations
- 1 charger per station
- 3 operators
- 14 to 20 buses depending on scenario
- fixed route
- fixed charge duration

The design intentionally treats these as data, not constants. The same engine should handle reasonable future changes such as more buses, more stations, changed route distances, multiple chargers, new operators, or new scheduling rules.

The guiding principles are:

- Put the world in scenario data.
- Keep hard constraints separate from soft objectives.
- Make weights tunable from one obvious place.
- Make scheduling deterministic and explainable.
- Keep the implementation lean enough for a 3-4 day take-home.
- Leave a clean path to stronger production strategies without rewriting the model.

## 3. Chosen Scheduling Approach

The scheduler uses a deterministic hybrid approach:

```text
Scenario JSON
 -> validate world
 -> generate feasible charging plans by reachability
 -> build congestion-aware initial schedule
 -> score schedule using normalized soft objectives
 -> run monotonic local improvement
 -> validate final hard constraints
 -> display result in Streamlit
```

This is stronger than a fixed-plan first-come-first-served scheduler because the engine chooses charging stations and can improve the initial schedule. The scheduler is not presented as a mathematically guaranteed global optimizer. It produces deterministic, validated, high-quality schedules using feasible-plan search and monotonic local improvement.

It is also deliberately lighter than a full CP-SAT or MILP optimizer. For this 3-4 day assignment, an explainable deterministic optimizer is a better fit than a black-box exact optimizer because reviewers need to understand the decisions, inspect the trade-offs, and potentially ask for a rule change live in the technical round.

The design keeps a strategy boundary so that a future implementation can add an exact optimizer, rolling-horizon optimizer, or live repair strategy behind the same data model.

## 4. Why Not a Fixed FCFS Scheduler

A simple implementation could force every bus to charge at predetermined stations and queue buses first-come-first-served. That would be fast and easy, but it would fail the most important part of the assignment: showing that the scheduler can evolve as the real world changes.

Fixed FCFS has several weaknesses:

- It cannot choose better charging plans when congestion shifts.
- It may overload inner stations unnecessarily.
- It does not make meaningful use of the objective weights.
- It gives a weak answer when asked how to add priority buses, extra chargers, or new stations.
- It is hard to defend as a real scheduling framework.

The selected hybrid approach keeps the implementation manageable while still solving the real scheduling problem: selecting feasible plans and ordering scarce charger resources.

## 5. Repository Structure

Planned structure:

```text
app.py
requirements.txt
README.md
ARCHITECTURE.md

data/scenarios/
  scenario_1_even_spacing.json
  scenario_2_bunched_start.json
  scenario_3_asymmetric_load.json
  scenario_4_operator_heavy.json
  scenario_5_worst_case_convergence.json

scheduler/
  __init__.py
  models.py
  validation.py
  options.py
  rules.py
  engine.py

tests/
  test_scheduler_correctness.py
```

The module split is intentionally small. The goal is clear ownership without ceremony:

- `models.py`: typed domain objects and schedule output objects
- `validation.py`: scenario and final schedule validation
- `options.py`: feasible charging plan generation
- `rules.py`: hard rule and soft objective definitions
- `engine.py`: scheduling strategy, simulation, scoring, and local improvement
- `app.py`: Streamlit UI

## 6. Scenario Data Model

Each scenario file fully describes the scheduling world. The scheduler should not rely on hidden constants for route shape, station names, operators, or weights.

Example shape:

```json
{
  "id": "scenario_1",
  "name": "Even spacing",
  "description": "Baseline case with evenly spaced departures.",
  "speed_kmph": 60,
  "battery": {
    "range_km": 240,
    "reserve_km": 0
  },
  "charging_policy": {
    "mode": "full_charge_fixed_duration",
    "default_charge_minutes": 25
  },
  "route": {
    "nodes": ["Bengaluru", "A", "B", "C", "D", "Kochi"],
    "segments": [
      {"from": "Bengaluru", "to": "A", "distance_km": 100},
      {"from": "A", "to": "B", "distance_km": 120},
      {"from": "B", "to": "C", "distance_km": 100},
      {"from": "C", "to": "D", "distance_km": 120},
      {"from": "D", "to": "Kochi", "distance_km": 100}
    ]
  },
  "stations": [
    {"id": "A", "charger_count": 1, "charge_minutes": 25},
    {"id": "B", "charger_count": 1, "charge_minutes": 25},
    {"id": "C", "charger_count": 1, "charge_minutes": 25},
    {"id": "D", "charger_count": 1, "charge_minutes": 25}
  ],
  "weights": {
    "individual": 1.0,
    "operator": 1.0,
    "overall": 1.0
  },
  "scheduler_config": {
    "max_charging_stops_per_bus": 4,
    "local_search_passes": 8
  },
  "buses": [
    {
      "id": "bus-BK-01",
      "operator": "kpn",
      "origin": "Bengaluru",
      "destination": "Kochi",
      "departure_time": "19:00"
    }
  ]
}
```

### Why JSON

JSON is used because it is easy to review, requires no custom parser, works naturally with Streamlit, and is safe to load without executing code.

## 7. Scenario-Specific Notes

The five assignment scenarios are encoded as JSON files. Scenario 3 is treated as an explicit exception to the "20 buses total" general rule: the assignment table lists 10 Bengaluru-to-Kochi buses and only 4 Kochi-to-Bengaluru buses, so the encoded scenario contains 14 buses.

Scenario 4 uses:

```json
{
  "individual": 1.0,
  "operator": 2.0,
  "overall": 1.0
}
```

That scenario is important because increasing the operator weight should visibly affect operator-level smoothness compared with a lower operator weight.

## 8. Time and Travel Model

All times are represented internally as integer minutes from the start of the scenario day.

The assignment allows choosing a consistent speed. This implementation uses:

```text
60 km/h
```

That means:

```text
1 km = 1 minute
```

So the route segment travel times are:

```text
Bengaluru -> A: 100 minutes
A -> B: 120 minutes
B -> C: 100 minutes
C -> D: 120 minutes
D -> Kochi: 100 minutes
```

Integer minutes avoid floating-point rounding problems and make the output easy to audit.

## 9. Battery and Charging Model

Current assignment behavior:

- every bus starts fully charged
- full range is 240 km
- charging always fills to full
- charging takes exactly the configured station duration, which is 25 minutes for every station in the current scenarios
- endpoints are not scheduled charging resources

The data model includes `battery.reserve_km` even though it defaults to `0`. The usable range is:

```text
usable_range_km = range_km - reserve_km
```

This makes a future reserve requirement a data change rather than a core scheduling rewrite.

The current charging policy is:

```text
full_charge_fixed_duration
```

The scenario-level charging policy provides the default duration. A station-level `charge_minutes` value can override that default for future scenarios, but all current assignment stations use `25`.

Partial charging is not implemented for the assignment because it contradicts the current spec. The policy field exists so the charging model can be replaced later in a controlled way.

## 10. Validation

Validation runs before scheduling. Invalid scenarios should fail loudly with readable errors.

Scenario validation checks:

- scenario ID exists
- route nodes are unique
- segments connect consecutive route nodes
- segment distances are positive
- speed is positive
- battery range is positive
- reserve is non-negative and lower than range
- station IDs are unique
- every station exists on the route
- scheduled stations are not endpoints
- charger counts are positive
- charge durations are positive
- weights are non-negative
- bus IDs are unique
- bus origin and destination exist on the route
- bus origin and destination differ
- departure times parse correctly
- every bus has at least one feasible charging plan

Final schedule validation checks:

- every bus reaches its destination
- no bus travels farther than usable range between charges
- every bus moves only forward along its chosen route direction
- charging duration is exactly the configured duration
- station charger capacity is never exceeded
- station queues are chronological

## 11. Feasible Charging Plan Generation

The scheduler does not hardcode charging stations. For every bus, it generates feasible charging plans based on the route, range, and station locations.

The generator uses forward reachability rather than brute-force subset enumeration.

Algorithm:

```text
start at origin
if destination is reachable, current plan is feasible
otherwise:
  find future stations reachable within usable range
  for each reachable station in route order:
    add station to the plan
    continue recursively from that station
  stop expanding when max_charging_stops_per_bus would be exceeded
```

This prunes infeasible branches early. It also naturally supports more stations because it only explores physically reachable next choices.

For the current route, valid minimum plans include:

```text
Bengaluru -> Kochi:
  A, C
  B, C
  B, D

Kochi -> Bengaluru:
  D, B
  C, B
  C, A
```

Charging plans are capped by `scheduler_config.max_charging_stops_per_bus`. For the current assignment this can be set to `4`, which allows every station to be used if doing so helps the objective, while preventing unbounded plan expansion in larger scenarios.

## 12. Scheduling Engine

The first schedule is built with deterministic congestion-aware insertion.

Initial scheduling steps:

1. Sort buses by departure time and then bus ID.
2. For each bus, evaluate every feasible charging plan.
3. Simulate travel through the selected route direction.
4. At every selected station, assign the earliest available charger slot.
5. Compute station arrival, wait, charge start, charge end, and final arrival.
6. Score the candidate against the current partial schedule.
7. Choose the candidate with the best score.
8. Reserve its charger sessions.

Tie-breakers are deterministic:

```text
lowest score
lowest total wait
earliest final arrival
fewest charging stops
lexicographic station list
bus ID
```

This makes repeated runs produce identical schedules.

## 13. Objective Function

The objective balances three soft goals:

```text
score =
  individual_weight * individual_penalty
+ operator_weight   * operator_penalty
+ overall_weight    * overall_penalty
```

The weights come from the scenario file.

### Individual Penalty

The individual penalty discourages making any one bus wait too long.

It combines worst-case protection with a smooth average signal:

```text
individual_penalty =
  max(normalized_wait_i) ^ 2
  + average(normalized_wait_i ^ 2)
```

The max term protects the worst bus. The average squared term gives local search a useful gradient even when a move improves non-worst buses. The square is intentional: one bus waiting 40 minutes is operationally worse than four buses waiting 10 minutes each when the product goal says no single bus should wait too long.

### Operator Penalty

The operator penalty discourages one operator's fleet from absorbing a disproportionate amount of waiting.

It compares every pair of operator average waits:

```text
operator_penalty =
  active_operator_count
  * sum(
    abs(operator_average_wait_i - operator_average_wait_j)
    for each unordered pair of operators i, j
  )
```

Each bus wait is normalized by the same `wait_unit` used by the rest of the objective. The pairwise formulation makes every operator visible in the fairness term, even when one operator has many more buses than the others, as in Scenario 4. Scaling by active operator count keeps operator fairness as an operator-level objective instead of letting it vanish into per-bus averages. It also gives the optimizer signal when a move improves a middle operator rather than only the current max/min operators.

If the Scenario 4 differential test shows that the operator knob does not move the schedule enough, the next design lever is changing the operator-fairness weighting policy, not scattering tuning constants through the scheduler.

### Overall Penalty

The overall penalty captures total network efficiency.

It uses average normalized final delay:

```text
overall_penalty =
  average(normalized_final_delay_i)
```

Final delay is measured against the no-wait travel time plus the minimum required charging duration for that bus's feasible plans. This means unnecessary extra charging stops are visible to the objective.

### Normalization

Penalty components are normalized so the three scenario weights are the meaningful tuning knobs. The implementation should avoid unexplained constants like `max_wait * 10`.

The primary normalization unit is one charging cycle:

```text
wait_unit = default_charge_minutes
```

For the assignment, `wait_unit = 25`. This means a 25-minute wait counts as one normalized wait unit.

The objective components are dimensionless:

```text
normalized_wait_i = total_wait_i / wait_unit

individual_penalty =
  max(normalized_wait_i) ^ 2
  + average(normalized_wait_i ^ 2)

operator_penalty =
  active_operator_count
  * sum(pairwise absolute differences between operator average normalized waits)

overall_penalty =
  average(normalized_final_delay_i)
```

`normalized_final_delay_i` is:

```text
(actual_arrival_i - ideal_arrival_i) / wait_unit
```

where `ideal_arrival_i` is the bus departure time plus route travel time plus the minimum required charging duration for any feasible plan for that bus. This makes extra charging stops and waiting visible to the overall objective.

Using the same wait unit keeps individual, operator, and overall penalties comparable enough that the scenario weights remain the main tuning knobs. Scenario 4 must be checked empirically to confirm that changing the operator weight produces a visible schedule difference.

## 14. Monotonic Local Improvement

After the initial schedule, the engine improves it with deterministic local search.

Process:

```text
best_schedule = initial_schedule
best_score = score(best_schedule)

for each improvement pass:
  improved = false
  for each bus in deterministic order:
    for each alternate feasible plan:
      replay the schedule with that bus using the alternate plan
      keep other buses on their current selected plans
      recompute charger slots, waits, and arrival times for all buses
      score the replayed schedule
      if new_score < best_score:
        accept the move
        best_schedule = replayed schedule
        best_score = new_score
        improved = true
  if not improved:
    stop
```

Properties:

- deterministic
- no randomness
- never accepts worse schedules
- always keeps the best-seen schedule
- stops after no improvement or after `local_search_passes`

This gives better schedule quality than pure greedy dispatch while keeping the engine understandable. If local search cannot find an improving move, the initial feasible schedule is returned unchanged. If no feasible charging plan exists for one or more buses, the app should show a readable infeasibility error instead of producing a partial or invalid schedule.

The local-search replay is intentionally conservative. Candidate moves do not re-optimize every other bus's station choices from scratch; they replay the schedule deterministically with the current chosen plans, except for the candidate bus. Charger slots, waits, and arrival times are still recomputed for all buses during replay. The engine must not freeze previously computed charge times, because a candidate bus can change queue order and affect downstream station availability. This keeps candidate evaluation bounded and explainable while preserving charger-capacity correctness.

## 15. Hard Rules vs Soft Rules

Hard rules are never violated:

- range feasibility
- route order
- charger capacity
- fixed charge duration
- valid scenario structure
- every bus reaches destination

Soft rules influence the score:

- individual wait
- operator fairness
- overall network delay

The code structure should make it straightforward to add new hard or soft rules in `rules.py`. Rules should be represented as small classes or objects rather than scattered conditionals.

Example shape:

```python
class SoftRule:
    name: str
    weight_key: str

    def score(self, schedule, scenario) -> float:
        raise NotImplementedError


class HardRule:
    name: str

    def validate(self, schedule, scenario) -> list[str]:
        raise NotImplementedError
```

The engine can then evaluate registered rules:

```python
total = 0.0
for rule in soft_rules:
    weight = scenario.weights.get(rule.weight_key, 0.0)
    total += weight * rule.score(schedule, scenario)
```

## 16. Adding a Weight

Weights live in the scenario file:

```json
"weights": {
  "individual": 1.0,
  "operator": 2.0,
  "overall": 1.0
}
```

Changing a weight should not require code changes. For example, to make operator fairness more important in Scenario 4:

```json
"weights": {
  "individual": 1.0,
  "operator": 3.0,
  "overall": 1.0
}
```

The scheduler reads the new weight and applies it in the objective function.

## 17. Adding a New Rule

Rules should be isolated in `scheduler/rules.py`.

Example future soft rule: priority buses.

Data addition:

```json
{
  "id": "bus-BK-01",
  "operator": "kpn",
  "origin": "Bengaluru",
  "destination": "Kochi",
  "departure_time": "19:00",
  "priority": 2
}
```

Rule addition:

```python
class PriorityWaitRule(SoftRule):
    name = "priority_wait"
    weight_key = "priority"

    def score(self, schedule, scenario) -> float:
        penalty = 0.0
        for bus_schedule in schedule.bus_schedules:
            priority = bus_schedule.bus.priority or 1
            penalty += bus_schedule.total_wait_minutes / priority
        return penalty / max(1, len(schedule.bus_schedules))
```

Configuration addition:

```json
"weights": {
  "individual": 1.0,
  "operator": 1.0,
  "overall": 1.0,
  "priority": 2.0
}
```

The important design point is that the engine already produces per-bus wait and timeline data, so a new scoring rule can use schedule outputs without rewriting routing, charger allocation, or validation.

Example future hard rule: charger downtime.

Data addition:

```json
{
  "id": "B",
  "charger_count": 1,
  "charge_minutes": 25,
  "unavailable_windows": [
    {"start": "20:00", "end": "20:30"}
  ]
}
```

Hard rule behavior:

- validation parses downtime windows
- charger slot selection skips unavailable intervals
- final validation rejects sessions overlapping downtime

The route model and bus model do not need to change.

## 18. Output Model

The scheduler returns a structured result:

```text
ScheduleResult
  scenario_id
  status
  objective_score
  metrics
  bus_schedules
  station_schedules
  errors
  warnings
```

Each bus schedule includes:

```text
bus_id
operator
origin
destination
departure_time
selected_charging_stations
total_wait_minutes
final_arrival_time
timeline_events
```

Each timeline event includes:

```text
event_type
station_id
arrival_time
wait_minutes
charge_start
charge_end
```

Each station schedule includes:

```text
station_id
charger_index
bus_id
operator
arrival_time
charge_start
charge_end
wait_minutes
```

## 19. Streamlit UI

The UI should match the assignment exactly and avoid unnecessary product surface.

Required sections:

1. Scenario dropdown at the top
2. Scenario input summary
3. Raw or readable bus input table
4. Per-bus timetable
5. Per-station charging order

The UI should not include maps, authentication, databases, animations, or complex dashboards. The assignment is evaluating the scheduler and data model, not visual design.

## 20. Testing Plan

The automated test suite should stay focused.

Planned file:

```text
tests/test_scheduler_correctness.py
```

Required tests:

- all five scenarios load
- scheduler succeeds for every scenario
- every bus reaches its destination
- no bus violates battery range
- no charger overlaps beyond capacity
- charge durations are correct
- duplicate bus IDs fail validation
- Scenario 3 has 14 buses
- Scenario 4 uses operator weight 2.0
- Scenario 4 produces a visible schedule difference when operator weight is changed

Scenario 4 is a design validation, not just a regression test. It should be run early in implementation because it proves that weights are meaningful knobs. The comparison should run Scenario 4 at `operator = 1.0` and `operator = 2.0`, then assert that at least one schedule-facing output changes, such as selected charging plans, station queue order, operator average waits, or objective component totals.

Large-scale performance analysis belongs in this document and in comments/bench notes, not in an oversized test suite.

## 21. Complexity Analysis

Let:

```text
B = number of buses
S = number of schedulable stations on a route
P = average feasible charging plans per bus after reachability pruning
E = number of charging events
R = local search passes
```

Feasible plan generation:

```text
O(B * P * S)
```

Initial scheduling:

```text
O(B * P * S * log E)
```

Local improvement:

```text
O(R * B * P * replay_cost)
```

For this implementation:

```text
replay_cost = O(B * S * log E)
```

because a candidate move replays the schedule with fixed selected plans for all non-candidate buses instead of re-running full plan selection for every bus.

Space:

```text
O(B * P + E)
```

The main bottleneck is feasible plan count as station count grows. The design controls this by:

- using forward reachability pruning
- limiting charging stops per bus
- keeping a strategy boundary for rolling-horizon or exact optimizer strategies

A larger production system would also avoid full schedule replay for every candidate. It would recompute only the affected station queues and downstream bus events in the active scheduling window.

## 22. Anticipated Future Changes

This is one of the most important design sections. The system is intentionally structured so common future changes are data or rule changes, not rewrites.

### More Buses

Add more entries to `buses`.

No code change required.

### More Stations

Add nodes to `route.nodes`, add connecting `route.segments`, and add station entries to `stations`.

No scheduler rewrite required because route traversal and plan generation are route-data-driven.

### Changed Segment Distance

Edit `distance_km` in `route.segments`.

No code change required.

### Multiple Chargers at a Station

Change:

```json
"charger_count": 2
```

The charger allocation logic treats station capacity as data.

### New Operator

Use a new `operator` value in bus data.

Operator metrics are derived from bus data, not from a fixed operator list.

### Priority Buses

Add a `priority` field to selected buses and add a priority soft rule.

No route or charger model rewrite required.

### Charger Downtime

Add unavailable windows to station or charger data.

The slot-finding logic can skip unavailable windows, and final validation can reject overlapping sessions.

### Different Battery Ranges

Add optional bus-level battery range:

```json
"battery_range_km": 260
```

The range rule can use bus-specific range when present and scenario default otherwise.

### Reserve Battery

Use `battery.reserve_km`.

The feasible-plan generator already works with usable range.

### Time-of-Day Electricity Pricing

Add station price windows:

```json
"price_windows": [
  {"start": "18:00", "end": "22:00", "cost": 1.5}
]
```

Then add an energy-cost soft rule.

### Driver Shift Limits

Add duty windows or max duty duration to bus data.

Then add a hard rule that rejects schedules exceeding those limits.

### Partial Charging

Replace `full_charge_fixed_duration` with a richer charging policy.

This is a larger feature because battery state must be tracked continuously, but the scenario model already has a charging policy boundary.

### Multiple Routes Sharing Stations

Add multiple route definitions and let station IDs be shared across routes.

The station resource model can remain global.

### Live Delays

Add actual departure time or delay fields:

```json
"actual_departure_time": "19:12"
```

A production strategy would freeze already-executed events and repair only future schedule windows.

### Different Charger Speeds

Replace `charger_count` with explicit charger objects:

```json
"chargers": [
  {"id": "B-1", "charge_minutes": 25},
  {"id": "B-2", "charge_minutes": 40}
]
```

The resource allocation model can select a charger object instead of a generic slot.

## 23. Known Limitations and Trade-Offs

The assignment implementation is intentionally not a global mathematical optimizer. It is a deterministic heuristic optimizer with local improvement. That is the right trade-off for an explainable 3-4 day take-home, but the limitations should be explicit.

### Local Optima

The local search changes one bus plan at a time and accepts only strictly better schedules. This makes the scheduler stable and monotonic, but it can get stuck in a local optimum. Some improvements may require a coupled move, such as two buses exchanging station choices or queue positions.

Production extension:

- add pairwise swap moves
- add station-order swap neighborhoods
- use beam search or large-neighborhood search
- add an exact optimizer strategy for smaller windows

### Greedy Insertion Order

The initial schedule inserts buses by departure time and bus ID. This is deterministic and explainable, but it is still a heuristic. An early bus may reserve a charger slot that would have been more valuable to a later bus.

Production extension:

- seed multiple deterministic insertion orders
- keep the best scored result
- use rolling-horizon optimization
- optimize dense conflict windows separately

### Candidate Replay Cost

The local search replays the full schedule for candidate moves. This is simple and safe for the assignment size. For hundreds or thousands of buses, full replay per candidate would become expensive.

Production extension:

- recompute only affected station queues
- freeze completed or near-term events
- optimize one time window at a time
- maintain incremental resource calendars

### Objective Calibration

The objective is normalized, but the chosen penalties still encode product judgment. In particular, squared individual wait may dominate operator fairness if the operator weight is too low.

Mitigation:

- verify Scenario 4 empirically
- run the Scenario 4 differential test early, before the UI polish phase
- show objective component totals in tests or debug output
- keep weights in scenario data
- document any future calibration changes

## 24. Real-World Production Path

The assignment implementation uses one deterministic hybrid strategy. A production system would keep the same model and add strategy choices:

```text
Small static scenario:
  deterministic hybrid scheduler

Medium daily planning:
  exact optimizer or stronger local search

Large fleet planning:
  rolling-horizon optimization

Live operations:
  freeze executed events and repair affected future windows

Emergency dispatch:
  greedy safe fallback that always returns a feasible schedule if one exists
```

This is why the implementation separates scenario data, feasibility, scoring, and scheduling strategy.

## 25. Assumptions

The assignment intentionally leaves some gaps. These assumptions are used consistently:

- all travel times are deterministic
- speed is 60 km/h
- 1 km equals 1 minute
- all buses start fully charged
- charging always fills to full
- charging duration is fixed by station data; all current assignment stations use 25 minutes
- endpoints are not scheduled station resources
- all times are local scenario times
- no traffic, weather, or road delays are modeled
- no partial charging is implemented in the assignment version
- ties are resolved deterministically
- invalid scenarios fail fast
- Scenario 3 is an explicit exception to the general 20-bus statement: the assignment table lists 10 Bengaluru-to-Kochi buses and 4 Kochi-to-Bengaluru buses

## 26. Delivery Checklist

Before submission:

- all five scenarios are encoded as JSON
- Streamlit opens with the scenario dropdown visible
- each scenario displays its input table
- each scenario produces per-bus timelines
- each scenario produces per-station queue order
- every final schedule passes hard-rule validation
- Scenario 3 shows 14 buses
- Scenario 4 uses operator weight 2.0
- README explains setup, usage, weight changes, and adding rules
- this architecture document explains data design and future changes
- tests pass locally
- app runs on Streamlit Community Cloud

# Bus Charging Scheduler Ideation Review

This document frames the bus charging scheduler as a senior-level engineering problem. It is intentionally stricter than the implementation README: it defines the real-world problem, analyzes alternative strategies, documents correctness and performance, and lists failure and test considerations a production reviewer would expect.

## 1. Problem Statement

Design a scheduler for electric buses operating on a bidirectional intercity route:

```text
Bengaluru -> A -> B -> C -> D -> Kochi
```

The intermediate stations `A`, `B`, `C`, and `D` have limited charger capacity and are shared by buses traveling in both directions. Each bus starts fully charged at its origin. Endpoint charging exists outside the scheduling problem and is not treated as a scarce resource.

For each scenario, the scheduler must decide:

- which intermediate stations each bus charges at
- when each bus starts and finishes charging
- the charging order at every station and charger
- the final route timeline for each bus

The scheduler must always satisfy hard physical constraints and resource constraints while optimizing soft goals:

- individual wait fairness
- operator-level wait fairness
- overall network delay

The problem is modeled as a deterministic batch optimization problem over scenario JSON input. The current assignment has small scenarios, but the design treats route shape, station count, charger count, operators, bus count, and objective weights as data rather than hidden constants.

## 2. Why This Is a Hard Problem

This is not just a queue simulation. It combines routing, resource allocation, and multi-objective optimization.

Algorithmic difficulty:

- Each bus can have multiple feasible charging plans.
- A locally good station choice can create downstream congestion.
- Station choices interact across directions because both directions share the same chargers.
- Queue decisions affect later arrivals, waits, and objective values.
- The search space grows with buses, stations, chargers, and possible charge-stop combinations.

Correctness difficulty:

- A bus must never travel farther than usable battery range between charges.
- Charger capacity must never be exceeded.
- Charging durations must match configured station policy.
- Bidirectional route traversal must preserve forward movement in the bus's chosen direction.
- Invalid or infeasible scenarios must fail clearly instead of producing partial schedules.

Performance difficulty:

- Naive enumeration of all global combinations is exponential.
- Recomputing full schedules for every candidate move can become expensive at larger scale.
- A production system must balance schedule quality, runtime, explainability, and predictable memory use.

Real-world engineering difficulty:

- Objective weights must be meaningful and tunable without code changes.
- The system must be explainable enough for an operations user or reviewer to inspect.
- Future requirements such as multiple chargers, changed distances, priority buses, charger downtime, or live delays should not require rewriting the whole model.

## 3. Functional Requirements

The solution must support:

- loading scenarios from JSON files
- validating scenario structure before scheduling
- representing route nodes and segment distances from data
- supporting buses in both route directions
- supporting configurable bus operators
- supporting configurable objective weights
- supporting configurable battery range and reserve
- supporting configurable station charger counts
- supporting configurable station charge durations
- generating feasible charging plans from battery reachability
- selecting charging stations for each bus
- assigning charger slots without overlap
- computing per-bus arrival, wait, charge start, charge end, and final arrival
- computing per-station charging order
- computing objective components and total objective score
- applying deterministic tie-breakers
- running deterministic local improvement
- validating final schedules against hard constraints
- exposing results in a Streamlit UI
- displaying scenario input, per-bus timetable, and per-station charging order
- providing tests for scenario loading, correctness, and key assignment-specific expectations

## 4. Non-Functional Requirements

Performance:

- Current scenarios should solve interactively in well under one second on a normal laptop.
- Runtime should scale predictably with buses, stations, feasible plans, and local-search passes.
- The engine should avoid brute-force global search across all bus-plan combinations.

Scalability:

- Route, station, charger, bus, and operator counts should be data-driven.
- The design should allow future stronger strategies such as exact optimization, rolling-horizon planning, or live repair.

Reliability:

- Invalid input must fail fast with readable validation errors.
- The final schedule must be validated after optimization.
- The algorithm must be deterministic so repeated runs produce the same result.

Memory usage:

- Memory should be proportional to feasible plans and scheduled charging events.
- The current implementation stores plan choices, bus schedules, and station calendars, not large global search trees.

Latency:

- The Streamlit UI should remain responsive for the assignment-sized scenarios.
- The scheduler should complete synchronously for the current batch problem.

Maintainability:

- Domain models, validation, plan generation, scoring, scheduling, and UI should remain separated.
- New soft rules should be isolated from charger allocation logic.
- Scenario changes should usually be JSON edits, not code edits.

Observability:

- Output should expose objective score, objective components, wait metrics, operator average waits, bus timelines, and station queues.
- Tests should make core constraints executable and repeatable.

Security:

- Scenario files use JSON, not executable configuration.
- The app does not require credentials, databases, or network calls.
- Future uploaded-scenario support should enforce file size limits and schema validation before parsing.

## 5. Inputs and Outputs

Input format:

- JSON scenario files under `data/scenarios/`
- one scenario per file

Core scenario fields:

- `id`, `name`, `description`
- `speed_kmph`
- `battery.range_km`
- `battery.reserve_km`
- `charging_policy.mode`
- `charging_policy.default_charge_minutes`
- `route.nodes`
- `route.segments`
- `stations`
- `weights`
- `scheduler_config`
- `buses`

Bus input fields:

- `id`
- `operator`
- `origin`
- `destination`
- `departure_time`

Station input fields:

- `id`
- `charger_count`
- optional `charge_minutes`

Output model:

- scenario id
- status
- objective score
- individual, operator, and overall objective components
- total, max, and average wait
- operator average waits
- per-bus schedules
- per-station schedules
- warnings and errors

Per-bus output includes:

- bus id and operator
- origin and destination
- selected charging stations
- total wait
- final arrival
- final delay
- timeline events

Per-station output includes:

- station id
- charger index
- bus id and operator
- arrival time
- wait
- charge start
- charge end

Assumptions:

- Time is represented internally as integer minutes.
- The assignment speed is 60 km/h, so each kilometer maps to one minute.
- Charging is fixed-duration full charging.
- Endpoints are not scheduled charging resources.
- All current assignment stations use 25-minute charge duration.

## 6. Constraints

Physical constraints:

- A bus cannot travel more than usable range between charges.
- Usable range is `battery.range_km - battery.reserve_km`.
- Each bus must move only forward along its selected route direction.
- Each bus must reach its destination.

Resource constraints:

- A charger can serve at most one bus at a time.
- Each station can have one or more chargers.
- Charging sessions must last exactly the configured station duration.

Input constraints:

- Route nodes must be unique.
- Route segments must connect consecutive nodes.
- Segment distances must be positive.
- Stations must exist on the route and cannot be endpoints.
- Charger counts and charge durations must be positive.
- Bus ids must be unique.
- Bus origin and destination must exist and differ.
- Weights must be non-negative.
- Every bus must have at least one feasible plan.

Operational constraints:

- The current assignment is static batch scheduling, not live dispatch.
- The current implementation does not model traffic, weather, charger failure, partial charging, or driver shifts.
- Scenario 3 intentionally has 14 buses because the assignment table lists 10 Bengaluru-to-Kochi buses and 4 Kochi-to-Bengaluru buses.

Scale constraints:

- Current scenarios have 14 to 20 buses and 4 schedulable stations.
- Future scenarios may add buses, stations, chargers, operators, and changed segment distances.
- Feasible-plan count can grow quickly as station count increases, so reachability pruning and max-stop limits are required.

## 7. Edge Cases and Corner Cases

Empty or minimal input:

- no scenario files
- zero buses
- route with too few nodes
- no schedulable stations
- a bus whose destination is reachable without charging

Invalid input:

- missing scenario id
- duplicate route nodes
- disconnected route segments
- negative or zero segment distances
- station not on route
- station placed at endpoint
- duplicate station ids
- zero charger count
- non-positive charge duration
- negative objective weights
- duplicate bus ids
- malformed departure time
- bus origin missing from route
- bus destination missing from route
- same origin and destination
- empty operator

Battery and routing:

- usable range exactly equals a segment or multi-segment gap
- usable range one kilometer below a required gap
- reserve greater than or equal to range
- future station reachable but final destination not reachable without additional charge
- all reachable next stations eventually lead to infeasible dead ends
- reverse-direction travel over the same segment distances

Scheduling:

- many buses arrive at a station at the same minute
- same bus waits at multiple stations
- multiple chargers at one station
- charger slot exactly ends when another bus arrives
- candidate plan changes queue order at downstream stations
- local search finds no improvement
- local search improves objective but changes selected charging stations

Objective:

- all waits are zero
- one bus has a very high wait
- one operator has many more buses than others
- operator weight is zero
- all weights are zero
- extra charge stops increase final delay even if wait is low

Time boundaries:

- departures near midnight
- final arrival after midnight
- formatted times crossing day boundary
- tie-breakers for identical departure times and identical scores

Production-style edge cases not implemented yet:

- live delay updates while schedule is being viewed
- charger downtime during a charging session
- partial scenario uploads with corrupted JSON
- concurrent users modifying the same scenario
- crash during persistent schedule write
- idempotent retries for a scheduling API

These production-style cases are outside the current assignment implementation, but they are documented as future extensions.

## 8. Design Options

### Option 1: Fixed Plan First-Come-First-Served Baseline

How it works:

- Predefine charging stations for every route direction.
- Sort buses by arrival at each station.
- Assign each bus to the next available charger slot.

Time complexity:

- Roughly `O(B * S log B)` for sorting and station queues.

Space complexity:

- `O(E)` where `E` is the number of charging events.

Strengths:

- Simple to implement.
- Easy to explain.
- Fast for small and large inputs.

Weaknesses:

- Cannot choose better charging stations when congestion changes.
- Does not meaningfully use objective weights.
- Can overload inner stations unnecessarily.
- Weak answer for future changes such as priority buses, station additions, or multiple chargers.

Verdict:

- Useful as a sanity baseline, but not strong enough for this assignment.

### Option 2: Greedy Congestion-Aware Plan Selection

How it works:

- Generate feasible plans for each bus.
- Insert buses in departure-time order.
- For each bus, simulate every feasible plan against the current station calendars.
- Choose the plan with the best partial objective score and deterministic tie-breakers.

Time complexity:

- `O(B * P * S * log E)` in the assignment model, where `P` is average feasible plans and `E` is charging events.

Space complexity:

- `O(B * P + E)`.

Strengths:

- Data-driven station choice.
- Fast and deterministic.
- Handles multiple chargers and new stations naturally.
- Much stronger than fixed FCFS.

Weaknesses:

- Greedy insertion can make early choices that harm later buses.
- It cannot revise previously chosen plans.
- It can get trapped by insertion-order effects.

Verdict:

- Good implementation baseline, but not optimal enough by itself.

### Option 3: Deterministic Hybrid with Local Improvement

How it works:

- Generate feasible plans by reachability.
- Build an initial congestion-aware greedy schedule.
- Score the full schedule using normalized objective components.
- Run deterministic local search.
- For each candidate move, change one bus's charging plan, replay all buses with fixed choices for others, recompute charger slots, and accept only strict improvements.
- Validate final hard constraints.

Time complexity:

- Feasible plan generation: `O(B * P * S)`.
- Initial schedule: `O(B * P * S * log E)`.
- Local search: `O(R * B * P * B * S * log E)` in the current full-replay implementation.

Space complexity:

- `O(B * P + E)`.

Strengths:

- Deterministic and explainable.
- Produces better schedules than pure greedy insertion.
- Preserves hard constraints by replaying calendars.
- Objective weights are meaningful knobs.
- Implementation remains small enough for a take-home.
- Leaves a clear path to stronger production strategies.

Weaknesses:

- Not a mathematically guaranteed global optimum.
- Single-bus moves can miss coupled improvements.
- Full replay per candidate is simple but not ideal for very large fleets.

Verdict:

- Best fit for this assignment: strong, correct, explainable, and production-shaped without overbuilding.

### Option 4: Exact Optimizer or Large-Neighborhood Search

How it works:

- Formulate the problem as CP-SAT, MILP, or a large-neighborhood search model.
- Decision variables represent station choice, charger assignment, order, and charge times.
- Hard constraints are encoded mathematically.
- The solver optimizes the weighted objective.

Time complexity:

- Potentially exponential in the worst case, with practical performance depending heavily on formulation and solver parameters.

Space complexity:

- Can be much larger than the heuristic model because of variables, constraints, and solver state.

Strengths:

- Can produce provably optimal or bounded-quality schedules for bounded problem sizes.
- Strong for dense conflict windows.
- Useful for production planning when exactness matters.

Weaknesses:

- More complex to implement and explain.
- Solver tuning can become the real project.
- Harder to debug during a short technical review.
- May be too heavy for a 3-4 day assignment.

Verdict:

- Strong production extension, but not the right first implementation for this take-home unless exact optimization is explicitly required.

## 9. Recommended Best Approach

The recommended approach is Option 3: deterministic hybrid scheduling with feasible-plan generation, congestion-aware greedy construction, normalized scoring, monotonic local improvement, and final hard-rule validation.

This is the best balance for the assignment because:

- It solves the real scheduling problem instead of hardcoding station choices.
- It is deterministic and inspectable.
- It separates hard constraints from soft objectives.
- It uses data-driven weights.
- It handles all provided scenarios quickly.
- It gives reviewers a clear path to future production strategies.
- It avoids the opacity and implementation risk of a full exact optimizer within a short take-home window.

The implementation should be presented honestly: it is a validated heuristic optimizer, not a guaranteed global optimizer.

## 10. Correctness Argument

Feasible-plan correctness:

- Plans are generated by moving only forward along the bus's selected route path.
- A recursive branch is expanded only to future stations reachable within usable range.
- A plan is accepted only when the destination is reachable from the current node within usable range.
- Therefore every generated plan satisfies battery reachability between each consecutive charge point and destination.

Scheduling correctness:

- Each bus is simulated from departure to destination through its selected plan.
- Charger sessions are inserted into station calendars.
- For each station, the allocator chooses the earliest charger slot whose interval does not overlap existing sessions.
- If an existing session conflicts with the candidate start, the candidate start is moved to that session's end.
- Therefore each charger calendar remains non-overlapping.

Replay correctness:

- Local-search candidate moves do not reuse stale charge times.
- The full schedule is replayed deterministically after each candidate plan change.
- Charger arrivals, waits, starts, ends, and downstream final arrivals are recomputed.
- Therefore accepted moves preserve charger-capacity correctness.

Validation correctness:

- Pre-schedule validation rejects malformed or infeasible worlds.
- Post-schedule validation checks that every bus exists, reaches its destination, respects range, uses valid charger indices, charges for the expected duration, and never overlaps another session on the same charger.
- Therefore a returned successful result satisfies the modeled hard constraints.

Objective correctness:

- Individual wait, operator fairness, and overall delay are computed over the final schedule output.
- Objective components are normalized by the configured charge duration.
- Scenario weights are applied directly from data.
- Therefore changing weights changes the scoring policy without requiring code changes.

## 11. Performance Analysis

Let:

- `B` = number of buses
- `S` = number of schedulable stations on a route
- `P` = average feasible plans per bus after reachability pruning
- `E` = number of charging events
- `R` = local-search passes

Feasible-plan generation:

```text
O(B * P * S)
```

The generator prunes branches when future stations are unreachable and when max charging stops is reached.

Initial schedule:

```text
O(B * P * S * log E)
```

For each bus and candidate plan, station calendars are consulted and updated.

Local improvement:

```text
O(R * B * P * replay_cost)
```

Current replay cost:

```text
O(B * S * log E)
```

Total current upper-level behavior:

```text
O(B * P * S * log E + R * B * P * B * S * log E)
```

Space:

```text
O(B * P + E)
```

Scalability behavior:

- Small assignment scenarios solve interactively.
- The main growth risk is feasible-plan count as stations increase.
- Full replay per local-search candidate is acceptable for the assignment but should be optimized for large production deployments.

Bottlenecks:

- feasible plan count
- repeated full schedule replay
- calendar insertion and sorting under dense station contention

Production optimizations:

- cap dominated charging plans
- use interval calendars or heaps for charger availability
- recompute only affected station queues and downstream events
- add pairwise or window-based local-search moves
- use exact optimization for small dense conflict windows

## 12. Failure Handling

Invalid input:

- Validation accumulates readable errors and raises a `ValidationError`.
- Duplicate ids, invalid route structure, invalid station config, invalid battery config, invalid weights, and invalid bus references are rejected.

Infeasible input:

- Every bus is checked for at least one feasible charging plan.
- If any bus has no feasible plan, scheduling fails before producing a partial result.

Duplicates:

- Duplicate route nodes, station ids, and bus ids are rejected.
- Duplicate physical arrivals are allowed and handled by deterministic station queue allocation.

Retries:

- The batch scheduler is deterministic and side-effect-light.
- Re-running the same scenario produces the same schedule.
- This makes operational retries safe for the current file-based app.

Partial processing:

- A successful result is returned only after final schedule validation.
- Failures surface as errors rather than partially valid schedules.

Crashes and recovery:

- The current assignment has no persistent schedule database.
- Recovery is a clean rerun from scenario JSON.
- A production API would persist request id, input checksum, status, and result atomically.

Out-of-order events:

- Input buses can be listed in any order.
- Scheduling uses deterministic ordering by departure time and bus id.

Corrupted data:

- Malformed JSON will fail during load.
- Structurally valid but semantically invalid JSON fails validation.

Future production failure handling:

- idempotency keys for schedule requests
- durable result storage
- input schema versioning
- audit logs for accepted schedules
- retry-safe API boundaries
- partial outage handling for charger downtime or live updates

## 13. Testing Strategy

Unit tests:

- time parsing and formatting
- route path generation in both directions
- distance calculation
- station charge duration fallback
- feasible plan generation
- objective component calculation
- charger slot allocation

Integration tests:

- all five scenario files load
- all five scenarios solve successfully
- final schedule validation passes for every scenario
- Streamlit helper row generation produces expected fields

Edge-case tests:

- duplicate bus ids fail validation
- duplicate station ids fail validation
- invalid route segment order fails validation
- station at endpoint fails validation
- insufficient battery range fails feasibility
- exact range boundary succeeds
- malformed time fails parsing
- zero charger count fails validation
- negative weights fail validation

Assignment-specific tests:

- Scenario 3 has 14 buses
- Scenario 4 operator weight is 2.0
- Scenario 4 schedule-facing output changes when operator weight changes

Concurrency tests:

- Not required for the current single-process batch implementation.
- If converted to an API, add concurrent identical request tests and idempotency-key tests.

Failure simulation tests:

- malformed JSON
- infeasible scenario
- invalid charger capacity
- local-search zero-pass fallback
- corrupted or missing scenario file

Stress tests:

- generated scenarios with 100, 500, and 1,000 buses
- increased station counts
- multiple chargers per station
- dense departures at identical times
- high max-stop limits to measure feasible-plan growth

Performance benchmarks:

- solve time per scenario
- feasible plan count per bus
- local-search pass count and accepted moves
- max memory usage for synthetic scenarios
- comparison between greedy-only and local-search schedules

Current implemented tests:

- scenario loading and solving
- final schedule validation
- duplicate bus id validation
- Scenario 3 bus count
- Scenario 4 operator weight
- Scenario 4 operator-weight differential behavior

## 14. Documentation Plan

README:

- setup instructions
- run instructions
- test instructions
- project structure
- short scheduling approach
- how to change weights
- how to add scenarios and rules

Architecture document:

- detailed model
- assumptions
- algorithm flow
- objective function
- validation rules
- local-search behavior
- complexity analysis
- limitations
- future production path

Ideation document:

- formal problem statement
- why the problem is hard
- requirements
- inputs and outputs
- constraints
- edge cases
- design options
- recommended approach
- correctness argument
- performance analysis
- failure handling
- testing strategy
- documentation plan
- final verdict

Code documentation:

- concise comments only where logic is non-obvious
- typed dataclasses for domain concepts
- module-level separation by responsibility

Reviewer-facing examples:

- show Scenario 4 weight change as evidence that weights matter
- show per-station schedules as evidence that resource constraints are enforced
- show final validation tests as evidence that hard rules are executable

## 15. Final Ideation Verdict

This is a strong assignment-worthy problem.

It tests:

- algorithmic planning
- resource-constrained scheduling
- multi-objective optimization
- deterministic tie-breaking
- validation and correctness
- edge-case handling
- explainable system design
- future extensibility

The recommended deterministic hybrid scheduler is optimal enough for the take-home context because it is:

- materially stronger than fixed first-come-first-served scheduling
- fast for the provided scenarios
- deterministic and explainable
- validated against hard constraints
- configurable through scenario data
- documented with honest limitations

It should not be claimed as a global mathematical optimizer. For a production fleet scheduler at much larger scale, the next step would be an optimizer strategy layer with rolling-horizon repair, pairwise or window-based local search, and optional exact optimization for dense conflict windows.

For the assignment as written, the current solution direction is strong, defensible, and production-shaped.

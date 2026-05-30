# Bus Charging Scheduler

Python + Streamlit implementation of a data-driven electric bus charging scheduler.

The app loads scenario JSON files, generates feasible charging plans for every bus, schedules shared station chargers, and displays:

- the raw scenario input
- each bus's selected charging plan and timeline
- each station's charging order

## Run Locally

```bash
python -m pip install -r requirements.txt
streamlit run app.py
```

## Run Tests

```bash
python3 -m unittest discover -s tests
```

## Deploy On Streamlit Community Cloud

1. Create a GitHub repository for this project.
2. Push these project files to GitHub:

```text
app.py
requirements.txt
data/
scheduler/
tests/
README.md
ARCHITECTURE.md
IDEATION.md
```

Do not upload `.venv/`, `__pycache__/`, or local cache files.

3. Go to <https://streamlit.io/cloud> and sign in with GitHub.
4. Click **Create app**.
5. Choose the GitHub repository and branch.
6. Set the main file path to:

```text
app.py
```

7. In advanced settings, use a supported Python version such as Python 3.12.
8. Click **Deploy**.

Streamlit will install packages from `requirements.txt` and run:

```bash
streamlit run app.py
```

After deployment, Streamlit gives you a public `streamlit.app` URL you can share.

## Project Structure

```text
app.py
data/scenarios/*.json
scheduler/
  models.py
  validation.py
  options.py
  rules.py
  engine.py
tests/test_scheduler_correctness.py
ARCHITECTURE.md
IDEATION.md
```

## Scheduling Approach

The scheduler is data-first:

```text
Scenario JSON
 -> validate world
 -> generate feasible charging plans by reachability
 -> build congestion-aware initial schedule
 -> score schedule using normalized soft objectives
 -> run monotonic local improvement
 -> validate final hard constraints
```

It is deterministic and does not claim global mathematical optimality. It produces validated, high-quality schedules and keeps the design open for future exact, rolling-horizon, or live-repair strategies.

## Change a Weight

Edit the scenario file:

```json
"weights": {
  "individual": 1.0,
  "operator": 2.0,
  "overall": 1.0
}
```

No code change is required.

## Add a Scenario

Create another JSON file in `data/scenarios/` with the same structure as the provided scenarios. The route, stations, chargers, weights, and buses all live in data.

## Add a Rule

Rules are isolated in `scheduler/rules.py`. A future soft rule can be added as a small scoring class/function over the schedule output, then included in the objective without rewriting route traversal, plan generation, or charger allocation.

See `IDEATION.md` for the senior-review problem framing, requirements, edge cases, design options, correctness argument, failure handling, and testing strategy.

See `ARCHITECTURE.md` for the implementation architecture, assumptions, trade-offs, and future-change plan.

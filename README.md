# Elevator Lab

Simulate buildings with elevators, stress them with reproducible Monte Carlo traffic, and compare
dispatch algorithms written in Python. Design: [ARCHITECTURE.md](ARCHITECTURE.md).

**Status: phase 7 — all roadmap phases done.** Build buildings (with sky lobbies, badge-only floors
and freight elevators), write and version algorithms, run Monte Carlo batches and parameter sweeps,
watch and steer any simulated day, rank algorithm versions on named scenarios and share everything
through this repository. It all runs in the browser (the Python engine runs there through Pyodide),
and the same engine runs on the command line.

## Web app

```bash
cd web && npm install && npm run dev
```

Then open http://localhost:5173. `npm run build` makes the static site in `web/dist/`. Pushing to
`main` runs the library workflow (`.github/workflows/library.yml`), then deploys to GitHub Pages
(`deploy.yml`). Enable Pages once in the repo: Settings → Pages → Source: **GitHub Actions**.

- **Library:** buildings, scenarios, algorithms and score profiles from this repo (`examples/`,
  `algorithms/`, `shared/`) are read-only; saving one makes your own copy in the browser
  (IndexedDB). Export/import your items as a JSON bundle.
- **Share:** publish your items and results to the repository so everyone sees them (see
  [Sharing](#sharing-the-repository-is-the-database)).
- **Building editor:** floors, wings, elevators; a served-floors matrix you click or drag; a floor
  table where you select floors (shift-click for a range) and set usage profile and population in
  one go; sky lobbies (transfer floors), restricted floors and what each elevator carries
  (passengers, freight or both); a YAML tab for keypads, special codes, defaults and inline
  profiles. Checked live by the Python engine.
- **Run:** pick a building, a scenario and one or more algorithms, the number of days and workers.
  One algorithm gives a batch result; several give a ranked, paired comparison. Results are
  saved and identical to `elevlab batch` / `elevlab compare` on the same inputs (same run id).
- **Sweep:** change one or more settings (cars per wing, capacity, speed, stress, …) over a list of
  values and run every combination with one or more algorithms. The result is a chart per
  combination (score or a metric vs the first setting, one line per algorithm with its 95 %
  interval) and a table; re-score it with any profile. Same numbers as `elevlab sweep`.
- **Algorithms, versions:** a code editor with Python highlighting, upload/download, and a version
  history with diffs. Every save is a new version; results name the exact version they ran.
- **Leaderboard:** one board per scenario on a building (with its seed). Every algorithm version run
  on it (yours, shared ones and official benchmarks), ranked on the same days; switch score
  profile to re-rank instantly.
- **Live:** watch one day (play, pause, ×1–×200, scrub), see cars, queues and each hall's keypad,
  and steer it: switch call modes, take elevators out of service, send a crowd. Click any day in a
  batch result to watch it. Saved live runs replay with their interventions.
- The first run downloads Pyodide (~15 MB) from the jsDelivr CDN; the browser caches it.

## Quick start

```bash
uv venv .venv && uv pip install -p .venv -e "engine[dev]"
```

One simulated day (replication 0), with its score:

```bash
.venv/bin/elevlab run examples/tower_a.yaml examples/workday_morning.yaml algorithms/nearest_car.py
```

Monte Carlo, 50 days in parallel, with mean and 95 % confidence intervals:

```bash
.venv/bin/elevlab batch examples/tower_a.yaml examples/workday_morning.yaml algorithms/nearest_car.py
```

Rank algorithms on the same 50 days (paired comparison; the first one is the baseline):

```bash
.venv/bin/elevlab compare examples/tower_a.yaml examples/workday_morning.yaml algorithms/nearest_car.py algorithms/round_robin.py
```

Other commands and options:

```bash
.venv/bin/elevlab run B.yaml S.yaml algo.py --replication 30   # re-run one day of a batch (e.g. the worst)
.venv/bin/elevlab batch B.yaml S.yaml algo.py -n 200 -j 4 --score-profile peak_throughput --json out.json
.venv/bin/elevlab validate examples/tower_a.yaml examples/workday_morning.yaml
.venv/bin/elevlab profiles --profiles my_profiles/              # list usage + score profiles
.venv/bin/elevlab keypad - 2 Confirm                            # try a key sequence
.venv/bin/elevlab leaderboard out1.json out2.json --score-profile energy_saver   # rank saved results
.venv/bin/elevlab leaderboard shared/results/*.json                              # rank published results
.venv/bin/elevlab inbox                                         # unpack bundles from inbox/ into shared/
.venv/bin/elevlab bench --dry-run                               # which official benchmarks still need to run
.venv/bin/elevlab sweep sweeps/tower_a_cars.yaml -n 10 --json sweep.json   # parameter sweep (below)
```

```bash
.venv/bin/python -m pytest -q engine/tests
```

## Layout

| Path | What |
|---|---|
| `engine/elevlab/` | the engine (pure Python: numpy + pyyaml, runs in the browser via Pyodide later) |
| `engine/elevlab/sdk/` | what algorithms import: `Controller`, `Command`, state views |
| `engine/elevlab/population/builtin_profiles/` | usage profiles: office, restaurant, lobby, parking, residential, gym |
| `engine/elevlab/scoring/builtin_scores/` | score profiles: comfort_first, energy_saver, peak_throughput |
| `algorithms/` | baseline algorithms: `nearest_car.py`, `round_robin.py` |
| `web/` | the web app (Vite + plain TypeScript); `web/src/engine/` runs the engine in Web Workers |
| `scripts/bundle_engine.py` | zips the engine and the library for the web app (run by `npm run dev/build`) |
| `examples/` | buildings (`tower_a.yaml`, `tower_b.yaml`, `small_office.yaml`) and scenarios |
| `sweeps/` | example parameter sweeps for `elevlab sweep` |
| `shared/` | what people published: buildings, scenarios, algorithms, score profiles, results |
| `inbox/` | drop zone for bundles to publish (unpacked by the library workflow) |
| `benchmarks.yaml` | official benchmarks, run by GitHub Actions for every library algorithm |

Example scenarios:

| File | Traffic model | What |
|---|---|---|
| `workday_morning.yaml` | population | 07:30–10:00, 50 days, random breakdowns |
| `workday_lunch.yaml` | population | 11:30–14:00, lunch groups to lobby/restaurant |
| `full_day.yaml` | population | 06:00–21:00, 10 days |
| `morning_peak.yaml`, `quick_test.yaml` | rates | Phase 1 model: fixed arrival rates |
| `tower_b_morning.yaml` | population | Tower B (sky lobby, badge-only top floors, freight elevator), 07:30–10:00 with deliveries |

## Building features

All optional; a building without them behaves exactly as before (same results).

```yaml
transfer_floors: "0,20"      # sky lobbies: trips no single elevator can make change elevators here
transfer_walk_s: 15          # walk between elevators (default 20 s); waiting counts on every leg
restricted_floors:           # badge-only floors
  - floors: "39..40"
    access: "39..40"         # who may go there (home floors); default: the zone's own floors
    elevators: [H3, F1]      # only these stop there (default: any)
    visitors: false          # default true
wings:
  - id: F
    elevators:
      - { id: F1, use: freight, capacity: 20, freight_load_s: 25 }   # passengers | freight | both
```

Freight comes from the scenario: `freight: { per_hour: 6, from: "-1", to: population, size: {dist:
uniform, from: 4, to: 8} }`. A load takes `size` places and always rides alone; its waiting time is
reported apart (`freight_wait_avg`, …) and doesn't change the people metrics. Freight has its own
random stream, so adding it never changes who travels.

## Parameter sweeps

```yaml
name: How many cars, how big?
building: examples/tower_a.yaml
scenario: examples/workday_morning.yaml
algorithms: [algorithms/nearest_car.py, algorithms/round_robin.py]
replications: 10                                  # days per point
vary:                                             # every combination is a point (max 200)
  - set: building.wings[A].elevator_count         # adds copies of the wing's last elevator
    values: [3, 4, 5]
  - set: building.wings[A].elevators[*].capacity  # [id], [0] or [*] pick list items
    label: capacity
    values: [10, 13, 16]
```

Paths start with `building.` or `scenario.` (e.g. `scenario.stress_multiplier`,
`building.elevators[A3].speed_mps`). Every point uses the same seed, so when only elevators
change, the points are compared on the very same simulated days.

## Create anything in plain language (Claude Code skills)

Opened in [Claude Code](https://claude.com/claude-code), this repository brings one skill per kind
of item in `.claude/skills/`. Describe what you want ("a 30-floor hotel with a sky lobby at 15",
"a lunch rush with one car down", "an algorithm that parks idle cars at the lobby") and the skill
writes the file, checks it with the engine, runs a day and reports the numbers.

| Skill | Creates or changes |
|---|---|
| `elevlab-building` | buildings: floors, wings, elevators, call modes, keypads, population, sky lobbies, badge-only floors, freight cars |
| `elevlab-scenario` | scenarios: time window, traffic, stress, breakdowns, keypad behaviour, freight, days and seed |
| `elevlab-usage-profile` | usage profiles for new kinds of floors (hotel, clinic, school…), inline in a building |
| `elevlab-algorithm` | Python dispatch algorithms, tested on both towers and compared with the baselines |
| `elevlab-score-profile` | score profiles from your priorities, tried on saved results |
| `elevlab-sweep` | parameter sweeps for "how many cars / what if" questions |
| `elevlab-benchmark` | official benchmarks in `benchmarks.yaml` |
| `elevlab-results` | runs, batches, comparisons, re-scoring, leaderboards, publishing results |

New items go to `shared/` (everyone sees them on the site after a push); nothing is committed or
pushed unless you ask.

## Sharing: the repository is the database

Everything shared lives in this GitHub repository, so it's versioned, reviewable and free.

1. On the site, open **Share**, tick items or results (a result brings the building, scenario and
   exact algorithm version it ran with), and either
   - **Publish** with a fine-grained GitHub token (this repository only, *Contents: Read and write*),
     or
   - **Download bundle** and drop it on the repo's `inbox/` upload page on github.com. Without
     write access, GitHub offers a pull request instead.
2. On the push, the **library** workflow checks each item with the engine, writes it under
   `shared/`, runs the official benchmarks (`benchmarks.yaml`) for new algorithms with CPython,
   commits, and the site redeploys. A few minutes later everyone sees the items (tagged
   **shared**) and the scores (**official** for benchmark runs) on the library and leaderboards.

Published Python runs in a workflow job that can't write to the repository; a second job commits
only changes under `shared/` and `inbox/`. Still, only merge pull requests whose code you've read.

## Population, profiles and scores

- Each floor in the building's `floor_groups` has a **population** and a **usage profile**. Every
  simulated day, Monte Carlo decides who comes in, when they arrive, go to lunch (in groups),
  have meetings, receive visitors and leave. The scenario's `time_window` picks which part of the
  day to simulate.
- Make your own profile by copying a built-in one into a folder and passing `--profiles DIR`, or
  define it inline under `profiles:` in the building file.
- A **score profile** turns metrics into one score from 0 to 100, and **higher is better**. Each
  metric scores 100 points at its `target` and 0 at its `worst` value, in a straight line between;
  the points are combined by weight, then penalties are subtracted (e.g. per person never
  delivered), so a very bad day can score below 0. For waiting times, travel times, distance and
  most other metrics **lower is better**, so their target is the small value. When comparing,
  a negative difference means worse than the baseline or leader.

## Writing an algorithm

```python
from elevlab.sdk import Command, Controller

class MyAlgorithm(Controller):
    name = "My algorithm"

    def on_tick(self, state):                      # every tick: up/down buttons
        commands = {}
        for call in state.pending_hall_calls():    # wing, floor, direction, since, eligible_cars
            cars = [state.car(cid) for cid in call.eligible_cars if state.car(cid).free_space > 0]
            if cars:
                car = min(cars, key=lambda c: abs(c.position - call.floor))
                commands.setdefault(car.id, []).append(Command.add_stop(call.floor))
        return commands

    def assign(self, call, state):                 # keypad: pick a car right away
        return min(state.feasible_cars(call), key=lambda c: abs(c.position - call.floor)).id
```

- **Commands:** `add_stop(f)`, `remove_stop(f)`, `go_to(f)` (next, doors open), `park(f)` (next, doors stay shut).
- **Other hooks:** `setup(building, rng)`, `next_stop(car, state)` (stop order, LOOK by default),
  `resolve_code(code, call, state)` (meaning of `*` codes), `on_hall_call`, `on_car_arrived`,
  `on_car_idle`, `on_mode_changed`, `on_breakdown`, `on_repair`.
- **Rules:** the engine enforces capacity, served floors and braking distance. Invalid requests are
  rejected and counted, never crash the run. Use the `rng` given to `setup` for randomness, so runs
  stay repeatable.

## Repeatability

Same building + scenario + algorithm + seed + replication ⇒ same event hash (printed after `#` on
the `Run` line), on any machine, whatever the number of workers. Every algorithm and call mode faces
exactly the same passengers and breakdowns, so comparisons are paired. A batch's `run id`
identifies the exact engine version, building, scenario, profiles, algorithm, seed and number of days.

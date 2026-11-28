# Elevator Lab — Architecture (v2)

A web app, hosted on **GitHub Pages**, to model buildings with elevators, fill them with a
realistic population, stress them with reproducible Monte Carlo traffic, run user-written Python
dispatch algorithms against them (live or as replays), score the results and compare solutions
over time. A few people use it.

> **What changed from v1:** no Python backend server (GitHub Pages only serves static files), so
> the Python engine runs **in the browser** through Pyodide. Added the keypad call mode, random wing
> choice, building population and per-floor usage profiles, live mode, configurable scoring and more
> building features.

---

## 1. Core idea

```
 Building ─────────────┐
  (wings, elevators,   │
   floors, population, ├──► Scenario ──┐
   usage profiles)     │   (time window, seed,     │
 Usage-profile library ┘    replications,          ├──► Run ──► raw results ──► Score profile ──► Compare
                            stress, random events) │       (live or batch)       (re-applicable)
 Algorithm (version) ──────────────────────────────┘
```

| Concept | What it is | Example |
|---|---|---|
| **Building** | Floors (incl. basements), wings, elevators, call mode, normal capacity, population and usage profile per floor | "Tower A – 1 200 people, 2 wings" |
| **Usage profile** | Daily behaviour of the people on a floor (arrival, lunch, inter-floor trips, departure) | "Office 9–18", "Restaurant", "Parking" |
| **Scenario** (named) | Building + time window + attendance + stress + random events + master seed + replications + score profile | "Tower A – Monday morning peak ×1.3" |
| **Algorithm** (versioned) | Python code implementing the controller API | "Nearest car v3" |
| **Score profile** (named) | Which metrics matter, targets, weights, penalties | "Comfort first", "Energy saver" |
| **Run** | One algorithm version on one scenario version | raw metrics per replication + replay |

Everything a Run depends on is **immutable and hashed** (building, profiles, scenario, algorithm
code, engine version). Editing anything creates a new version, so old scores stay valid.
**Raw metrics are stored, not just the score**, so a stored run can be re-scored with a new score
profile later without re-simulating.

---

## 2. Tech stack (static site + Python in the browser)

| Layer | Choice | Why |
|---|---|---|
| Hosting | **GitHub Pages**, deployed by a GitHub Actions workflow | Free, static, what you asked for |
| Frontend | **Vite + plain TypeScript** (no UI framework unless one becomes necessary) | Builds to static files; as simple as possible |
| Simulation engine | **Pure Python package** (`elevlab`) | Same language as the algorithms; also runs on normal Python for CLI, tests and CI |
| Python in browser | **Pyodide** inside **Web Workers** | Runs the engine *and* the user algorithm in the same worker, with no per-tick JS↔Python cost; the browser sandboxes user code for free |
| Parallel Monte Carlo | Pool of N workers (`navigator.hardwareConcurrency`), one replication per worker at a time | Uses all CPU cores |
| Visualization | **PixiJS** (canvas/WebGL) | Smooth animation of many cars and people |
| Code editor | **CodeMirror 6** (chosen over Monaco in phase 5: lighter, no extra workers) | Python/YAML highlighting, upload/download |
| Charts | **ECharts** | Distributions, comparisons, arrival curves |
| Shared storage | **The GitHub repository itself** (option C below) | Everything stays on GitHub: buildings, scenarios, algorithms and scores are files in the repo |
| Local drafts | **IndexedDB** + JSON export/import | Work in the browser before committing |

**Performance note:** Pyodide is roughly 3–10× slower than normal Python. Mitigations: the engine
skips idle time (jumps to the next event when nothing moves), workers run in parallel, and big
batches can run on your own machine with the CLI (`elevlab run …`) and be uploaded as a results file.

### Storage options for "a few people"

| Option | How sharing works | Effort |
|---|---|---|
| A. Local only + export/import | Send each other `.elevlab.json` bundles | Lowest |
| B. Supabase | Shared library + leaderboard, login with GitHub | Low–medium (external service) |
| **C. Repository as database (chosen)** | Buildings, scenarios and algorithms committed to the repo; a GitHub Action runs official benchmarks with CPython and commits scores; the site reads them | Medium, very reproducible |

**Decision:** keep as much as possible on GitHub → option C, with A for local drafts. The app talks
to storage through one `Repository` interface, so B could still be added later.

---

## 3. Repository layout

```
TK_HACK/
├── engine/                          # Python package, no browser or web dependencies
│   ├── pyproject.toml
│   └── elevlab/
│       ├── model/                   # building.py, wing.py, elevator.py, floor.py, passenger.py
│       ├── calls/                   # updown.py, keypad.py (key sequences → destination), modes.py
│       ├── population/              # occupancy.py (capacity → people per floor), profiles.py
│       ├── traffic/                 # generator.py (Monte Carlo trips), wing_choice.py, events.py
│       ├── sim/                     # simulator.py, physics.py, clock.py, recorder.py, live.py
│       ├── scoring/                 # metrics.py (raw KPIs), score_profile.py, stats.py (mean/CI)
│       ├── sdk/                     # what algorithms code against: controller.py, state.py, commands.py
│       └── cli.py                   # elevlab run / batch / validate
│   └── tests/                       # determinism, physics, capacity, served floors, keypad parsing
│
├── algorithms/                      # built-in baselines (shipped with the site)
│   ├── nearest_car.py
│   ├── collective_control.py        # classic up/down SCAN/LOOK
│   ├── destination_dispatch_basic.py
│   └── eta_group_control.py
│
├── engine/elevlab/population/builtin_profiles/  # built-in usage profiles (office, restaurant, lobby, parking, residential, gym)
├── engine/elevlab/scoring/builtin_scores/       # built-in score profiles (comfort_first, energy_saver, peak_throughput)
├── examples/                        # sample buildings and scenarios
│
├── scripts/bundle_engine.py         # zips the engine + library for the web app
├── web/
│   ├── public/engine/               # engine zip built by scripts/bundle_engine.py, loaded by Pyodide
│   └── src/
│       ├── workers/                 # sim.worker.ts (loads Pyodide + engine), pool.ts
│       ├── storage/                 # Repository interface, indexeddb.ts, supabase.ts
│       ├── pages/                   # Buildings, Profiles, Scenarios, Algorithms, Run, Live, Compare, ScoreProfiles
│       ├── components/
│       │   ├── building/            # BuildingCanvas, Shaft, Car, FloorQueue, Keypad
│       │   ├── editors/             # WingEditor, ElevatorTable, ServedFloorsMatrix, FloorTable (batch edit), CodeEditor
│       │   └── charts/              # ScoreBoxplot, WaitHistogram, ArrivalCurve, Leaderboard
│       └── types/
│
├── .github/workflows/
│   ├── ci.yml                       # engine tests (CPython) + determinism check
│   └── deploy.yml                   # build engine wheel → build web → publish to GitHub Pages
└── ARCHITECTURE.md
```

`engine/` stays the heart and runs on its own (`elevlab run building.yaml scenario.yaml algo.py`).
The **same code** runs in the browser (Pyodide) and in the terminal (CPython), so results match.

---

## 4. Building model

```yaml
name: Tower A
floors: { lowest: -2, highest: 29 }      # basements are negative floors
floor_height_m: 3.5
normal_capacity: 1200                     # people who normally work/live here

wings:
  - id: A
    call_mode: keypad                     # keypad | up_down | hybrid   (changeable any time)
    keypad: standard                      # layout below
    elevators:
      - { id: A1, capacity: 13, speed_mps: 2.5, served_floors: "-2..15" }
      - { id: A2, capacity: 13, speed_mps: 2.5, served_floors: "-2..15" }
      - { id: A3, capacity: 13, speed_mps: 4.0, served_floors: "0,16..29" }   # express
  - id: B
    call_mode: up_down
    elevators:
      - { id: B1, capacity: 8, speed_mps: 1.6, served_floors: "-2..29" }

floor_groups:                             # population + usage, set per floor or in batches
  - { floors: "-2..-1", profile: parking,    population: 0 }
  - { floors: "0",      profile: lobby,      population: 10 }
  - { floors: "1",      profile: restaurant, population: 25 }
  - { floors: "2..15",  profile: office,     population: 55 }      # 55 on EACH floor
  - { floors: "16..29", profile: office,     population: auto }    # splits what is left of 1 200

defaults:                                 # per-elevator overridable
  acceleration_mps2: 1.0
  door_open_s: 2.0
  door_close_s: 2.0
  boarding_s_per_person: 1.2
  start_floor: 0
```

**Population rules:** `population` is an approximation per floor; `auto` spreads the remainder of
`normal_capacity`; the editor warns when the sum is above or below the capacity. Each simulated day,
Monte Carlo draws who actually shows up (see §6).

**Batch editing (UI):** a floor table where you select a range of rows (e.g. 2–15) and apply a
profile, a population or "distribute evenly" in one action. Single floors can still be overridden.

**Served floors (UI):** a matrix with floors as rows and elevators as columns; click or drag to toggle.

**Validation:** every populated floor reachable from the lobby, capacity > 0, keypad can type every
served floor, etc.

### 4.1 Building features

| Feature | Phase |
|---|---|
| Basements (negative floors) | 1 |
| Express zones (elevators skipping floors) | 1 (via served floors) |
| Out-of-service elevators — scheduled or random breakdowns | 2 |
| Restricted floors (only some elevators/people) | 7 ✅ |
| Transfer floors / sky lobbies (trip needs two elevators) | 7 ✅ |
| Service/freight elevators with different capacity rules | 7 ✅ |

---

## 5. Call modes and the keypad

The call mode is set **per wing**, can be changed in the building editor at any time, can be
overridden by a scenario, and can be switched **during a live run** (the switch is recorded so the
run still replays the same way).

| Mode | Passenger input | What the algorithm knows |
|---|---|---|
| `up_down` | Up/Down button on the floor | Floor + direction; the destination is known only after boarding (cabin button) |
| `keypad` (destination dispatch) | Types the destination on a keypad at the floor | Floor + destination at call time; the algorithm **must assign a car immediately**, and it is shown to the passenger |
| `hybrid` | Keypad at the lobby/basements, up/down on the other floors | A mix |

**Starting keypad layout** (14 keys):

```
 [1] [2] [3]
 [4] [5] [6]
 [7] [8] [9]
 [-] [0] [*]
 [Cancel] [Confirm]
```

- `-` then digits → basement floor (e.g. `- 2 Confirm` = floor −2).
- `Cancel` clears the input; `Confirm` sends the call.
- `*` starts a **special code** (`* Confirm`, `* 1 2 Confirm`, …) whose meaning is defined by rules:
  first the algorithm's Python `resolve_code()`, then the building's YAML `special_codes`, e.g.
  `"*": { destination: 0 }` (lobby shortcut) or `"*{floor}": { priority: true }` (priority trip).
  A rule's extra keys become the call's `flags`, visible to the algorithm. Unknown codes count as
  invalid entries and the passenger retypes the plain floor.
- Keypad layouts are data (`keypads:` in the building), so other layouts can be added later.

**The keypad in the simulation:** Monte Carlo also models how people use it — time per key press,
probability of a typo (→ Cancel and retype), one person typing for a group vs everybody typing —
because that affects waiting time too.

---

## 6. Population, usage profiles and Monte Carlo

The traffic is **generated from the people in the building**: each simulated person has a home
floor and follows that floor's usage profile, with randomness.

**Usage profile** (built-in library + your own folders via `--profiles DIR` + inline under the
building's `profiles:`), defined over a 24 h day. Times are `"HH:MM"` strings:

```yaml
name: office
schedule: work                                   # work = arrive then leave; home = start home, go out, come back
attendance: { mean: 0.85, sd: 0.05 }             # daily share present (drawn per floor per day)
arrival:   { dist: normal, mean: "08:30", sd: "00:25" }
departure: { dist: normal, mean: "17:45", sd: "00:40" }
arrive_from: { lobby: 0.8, parking: 0.2 }        # roles: lobby, any profile name, or a floor number
lunch:
  probability: 0.6
  time:     { dist: normal, mean: "12:30", sd: "00:30" }
  duration: { dist: normal, mean: "00:50", sd: "00:10" }
  goes_to:  { lobby: 0.6, restaurant: 0.4 }
  group_size: { dist: poisson, mean: 1.0, offset: 1 }   # colleagues travel together
interfloor:
  trips_per_hour: 0.3                            # per person
  targets: { same_profile: 0.7, any: 0.3 }
  stay: { dist: exponential, mean: "00:20" }
visitors:
  per_hour: 2                                    # per floor
  hours: { from: "09:00", to: "17:00" }
  stay: { dist: normal, mean: "00:45", sd: "00:15" }
  arrive_from: { lobby: 1.0 }
  group_size: { dist: poisson, mean: 0.5, offset: 1 }
```

Distributions: `normal`, `uniform`, `exponential`, `fixed`, `poisson` (counts). The whole day is
generated for every person, then only trips inside the scenario's `time_window` are simulated.

**Wing choice (random):** for each trip, the passenger picks among the wings that can serve
origin → destination, by weighted random draw. They never pick a wing that can't take them.
`traffic.wing_choice`: `equal` (default), `by_elevators` (weight = suitable elevators — this
turned out to overload wings with many elevators, see Phase 1 notes), or `{A: 2, B: 1}`.
Group members always use their leader's wing. If no car of the chosen wing can take a passenger
right now (all broken), they walk to a wing that can.

**Scenario:**

```yaml
name: Tower A - workday morning
time_window: { from: "07:30", to: "10:00" }      # or duration_s for the simple rates model
seed: 20261126                                   # master seed
replications: 50
score_profile: comfort_first                     # built-in name or a .yaml path
attendance_override: null                        # e.g. 1.0 = everyone shows up
stress_multiplier: 1.0                           # 1.3 = 30 % more people and visitors
traffic: { model: population, wing_choice: equal }
random_events:
  - { type: breakdown, probability_per_hour: 0.02, duration: { dist: exponential, mean: "00:20" } }
  - { type: out_of_service, elevator: A2, from: "08:00", to: "09:00" }   # planned maintenance
keypad_behavior: { typo_probability: 0.05, group_leader_types: 0.7 }
call_mode_override: {}                           # e.g. { A: up_down }
```

**Seeds and repeatability:**
- Replication *i* uses `SeedSequence(master_seed, spawn_key=(i,))`: it is always the same day,
  whatever the number of replications or workers, in the browser or in the terminal, and can be
  re-run alone (`elevlab run … --replication i`).
- Each replication has six separate streams: traffic, keypad behaviour, wing choice, **the
  algorithm** (the `rng` given to `setup`), breakdown schedule, and runtime choices (e.g. which wing
  an evicted passenger walks to). An algorithm that uses randomness can't change its traffic, and
  breakdowns are scheduled up front, so every algorithm faces the same ones.
- **Common random numbers:** every algorithm runs on exactly the same replications, so
  comparisons are paired and fair.
- CI runs the same scenario twice and checks that the event logs are identical.

---

## 7. Algorithm SDK (Python)

```python
from elevlab.sdk import Controller, Command

class NearestCar(Controller):
    name = "Nearest car"
    supports = {"up_down", "keypad", "hybrid"}

    def setup(self, building, rng):
        self.rng = rng                                   # seeded; never use `random` directly

    # keypad mode: called once per destination call, must return a car right away
    def assign(self, call, state) -> str:
        cars = [c for c in state.wing(call.wing).elevators
                if c.serves(call.floor) and c.serves(call.destination) and c.in_service]
        return min(cars, key=lambda c: abs(c.floor - call.floor)).id

    # every tick: move the cars
    def on_tick(self, state) -> dict[str, Command]:
        commands, busy = {}, set()
        for call in state.pending_hall_calls():          # up/down calls not yet served
            cars = [c for c in state.wing(call.wing).elevators
                    if c.is_idle and c.serves(call.floor) and c.id not in busy]
            if cars:
                car = min(cars, key=lambda c: abs(c.floor - call.floor))
                commands[car.id] = Command.go_to(call.floor)
                busy.add(car.id)
        return commands
```

- `state` is a **read-only snapshot**: time, each car (position, direction, load, doors, stops,
  in service or not), hall calls, keypad calls with destinations and their assigned cars.
- Optional hooks: `on_car_arrived`, `on_car_idle`, `on_mode_changed`, `on_breakdown`.
- Algorithms can't see the future (no upcoming arrivals) — only what a real controller would know.
- `supports` declares the call modes it handles; the UI warns on a mismatch.
- Create in Monaco or upload a `.py`; on save the app checks it (loads, class found, one test tick)
  and stores a new immutable **version** (code + SHA-256).
- Safety: user code runs inside a Web Worker (no page access); each tick and each run has a
  time budget, and a stuck algorithm is stopped by terminating the worker.

---

## 8. Running: live mode and batch mode

| | **Live** | **Batch (Monte Carlo)** |
|---|---|---|
| Purpose | Watch, explore, debug an algorithm | Score and compare |
| Replications | 1 (pick any seed) | N in parallel workers |
| Speed | ×1 real time up to ×200, pause, step one tick | As fast as possible |
| Interaction | Switch a wing's call mode, put an elevator out of service, trigger a crowd burst, all recorded as events | None |
| Output | Same results as batch + replay | Raw metrics per replication + replays on demand |

The worker streams state snapshots to the page (e.g. 20 per second of display); the page
interpolates the movement. Any batch replication can be opened as a **replay** (play, pause,
speed, scrub), because the seed reproduces it exactly.

Visual view: shafts per wing, cars with load (e.g. 9/13), people waiting per floor and wing, the
keypad with what is being typed and the car assigned, live KPI panel, and a timeline of events.

---

## 9. Scoring (configurable)

**Raw metrics** (always stored, per passenger and per replication):

| Metric | Meaning |
|---|---|
| Waiting time (avg, P50, P95, max) | call → boarding |
| Time to destination (avg, P95) | call → arrival |
| % long waits | share of waits above a threshold (e.g. 60 s) |
| Unserved | people still waiting when the time window ends |
| Crowding | average load / capacity; full-car refusals |
| Energy proxy | distance travelled, number of starts/stops |
| Keypad effort | typos, cancels, input time (keypad mode) |
| Per-floor / per-wing breakdowns | find the floors that suffer |

**Score profile** (named, versioned, editable):

```yaml
name: Comfort first
metrics:
  - { metric: wait_avg,  target: 25, worst: 120, weight: 0.35 }   # 25 s → 100 pts, 120 s → 0 pts
  - { metric: wait_p95,  target: 60, worst: 240, weight: 0.25 }
  - { metric: ttd_avg,   target: 60, worst: 240, weight: 0.20 }
  - { metric: energy,    target: auto, worst: auto, weight: 0.10 } # auto = relative to a baseline run
  - { metric: crowding,  target: 0.6, worst: 1.0, weight: 0.10 }
penalties:
  - { metric: unserved, per_person: 0.5 }
custom_python: null       # optional: score(metrics) -> float, for rules the form can't express
```

- **The score goes from 0 to 100 and higher is better** (penalties can take it below 0).
- Each metric maps linearly from `target` (100) to `worst` (0) and is combined by weight. For
  "lower is better" metrics (waits, times, distance, refusals) `target < worst`; for "higher is
  better" ones `target > worst`. The web app labels every metric with its direction.
- Results: **mean, standard deviation, 95% confidence interval** over replications, plus boxplots.
- Because raw metrics are kept, any stored run can be **re-scored** with another score profile.

---

## 10. Data model (IndexedDB locally; files in the repository when shared — see §19)

```
buildings(id, name)            building_versions(id, building_id, config, hash, created_at, author)
usage_profiles(id, name)       usage_profile_versions(id, profile_id, config, hash, …)
score_profiles(id, name)       score_profile_versions(id, score_profile_id, config, hash, …)
scenarios(id, name, notes)     scenario_versions(id, scenario_id, building_version_id, config,
                                                 master_seed, replications, hash, …)
algorithms(id, name, author)   algorithm_versions(id, algorithm_id, code, hash, notes, created_at)
runs(id, scenario_version_id, algorithm_version_id, engine_version, mode (batch|live),
     interventions, status, started_at, finished_at, ran_on (browser|cli))
replication_results(run_id, idx, seed, raw_metrics)
scores(run_id, score_profile_version_id, mean, std, ci_low, ci_high, per_metric)
```

Replays aren't stored by default (they can be regenerated from the seed); a live run with
interventions stores its event list.

---

## 11. Main screens

1. **Buildings** — wings, elevators, served-floors matrix, call mode per wing, floor table with
   batch editing of population and profiles, capacity check, 2D preview.
2. **Usage profiles** — library editor with a 24 h arrival/departure/lunch curve preview.
3. **Scenarios** — name it, time window, stress, random events, seed, replications, score profile.
4. **Algorithms** — Monaco editor, upload/download, version history and diff.
5. **Live** — pick scenario + algorithm + seed, watch, intervene.
6. **Run (batch)** — progress across workers, results, open any replication as a replay.
7. **Compare / Leaderboard** — per scenario and score profile: ranking, boxplots, paired
   differences, per-metric and per-floor tables.
8. **Score profiles** — define and version scoring rules; re-score stored runs.

---

## 12. Roadmap

| Phase | Deliverable | Done when |
|---|---|---|
| 1 ✅ | Engine core + CLI: floors incl. basements, wings, served floors, up/down + keypad + hybrid modes, special codes, random wing choice, nearest-car and round-robin baselines, raw metrics | `elevlab run` prints KPIs; determinism test passes |
| 2 ✅ | Population + usage profiles + Monte Carlo generator + wing choice + breakdowns + score profiles | 50 replications, mean/CI reported in the CLI |
| 3 ✅ | Web app shell on GitHub Pages: Pyodide worker pool, building editor (batch floors), local storage | Build a building in the browser, run a batch there |
| 4 ✅ | Live mode + replay visualizer + keypad view + interventions | Watch and steer a run |
| 5 ✅ | Algorithm editor/upload/versioning + compare/leaderboard + re-scoring | Two algorithms ranked on a named scenario |
| 6 ✅ | Shared storage in the repository (inbox → shared/, official benchmarks by GitHub Actions) + export/import | Another person sees your scenario and scores |
| 7 ✅ | Extras: restricted floors, sky lobbies, freight elevators, parameter sweeps | Tower B runs with transfers and freight; a sweep is charted in the browser and the CLI |

---

## 13. Decisions

| Question | Decision |
|---|---|
| `*` key | Starts a special code; meaning defined by Python (`resolve_code`) or YAML (`special_codes`) rules |
| Shared storage | Keep as much as possible on GitHub → repository as database + GitHub Actions |
| Tech stack | As simple as possible → Vite + plain TypeScript, Pyodide, no backend |
| Scoring | Metrics in §9 are enough for now |
| Building features | All of §4.1, in the phases listed |
| Keypad | 14 keys: one `0` |

## 14. Phase 1 notes (engine as built)

- **Engine rules learnt the hard way** (all covered by tests):
  - Direction shown at a stop follows collective control: people inside → stops further on in
    the same direction → who's waiting here → nearest stop. Without "stops further on", cars at
    the lobby kept turning back up and starved basement calls.
  - A car can't be made to reopen uselessly at the floor it's standing at (full, or everyone there
    goes the other way): such stops are deferred until the car leaves. Otherwise a naive
    algorithm can lock a car in an open/close loop forever. Wasted stops are reported as
    `empty_door_cycles`.
  - Hall calls expose `eligible_cars` (cars whose zone can take someone behind the button), as if
    each elevator zone had its own button panel.
- **Wing choice:** weighting by number of elevators sent 59–69 % of trips to the wing serving
  every floor and swamped it; `equal` is now the default.
- **First result:** on the example morning peak, nearest-car averages 106 s waiting vs 196 s for
  round-robin; in wing A, up/down buttons beat the keypad with nearest-car (59 s vs 69 s), because
  typing costs ~3 s and nearest-car isn't a real destination-dispatch algorithm. That's the
  first thing to beat.

## 15. Phase 2 notes (engine as built)

- **CLI:** `elevlab batch` (N replications in parallel, score + metrics with 95 % CI, best/worst
  replication) and `elevlab compare` (paired comparison on the same days, with significance and
  "better days" count). `elevlab profiles` lists the built-in usage and score profiles.
- **Group typing:** in a group, the leader types for everyone with probability
  `group_leader_types`; the others share the leader's call and car. Anyone a full car leaves behind
  types for themselves.
- **Breakdowns:** a car that breaks down stops at the next floor and lets everyone out. They walk
  to a wing that can take them and call again. Waiting keypad passengers are reassigned
  automatically. Hooks: `on_breakdown`, `on_repair`. Metrics: `breakdowns`, `evictions`, `stranded`.
- **Scores:** each metric gives linear points between `target` (100) and `worst` (0), combined
  with a weighted average, then minus penalties, then an optional `custom_python` adjustment. Scores
  can go below 0 when penalties are big.
- **YAML gotcha fixed:** YAML 1.1 reads unquoted `12:30` as the base-60 number 750. Elevator Lab's
  loader keeps it as the text "12:30", so times work quoted or not.
- **First results (Tower A, 07:30–10:00, 50 days, comfort_first):** nearest-car 42.3 (95 % CI
  38.4–46.1) vs round-robin 17.7, better on 50/50 paired days. Score spread (sd 13.5) comes mostly
  from breakdowns. The worst day is a 62-minute B1 breakdown at peak. Wing B gets ~60 % of trips
  (the only wing linking the basements to floors 16+ and floors 2–15 to 16+) and is the bottleneck.
- **Speed:** one 2.5 h day ≈ 0.7 s, a 15 h day ≈ 4.4 s (CPython). 50 days ≈ 10 s on 8 cores.
- **Not modelled yet:** passenger patience (switching wing after waiting too long when the wing
  still works); per-floor wing preferences.

## 16. Phase 3 notes (web app as built)

- **Stack:** Vite + plain TypeScript (no UI framework), js-yaml, Pyodide 0.27.7 (Python 3.12) from
  the jsDelivr CDN. ~105 kB of JavaScript; the engine ships as a 60 kB zip unpacked into each worker.
- **Engine in the browser:** `elevlab/webapi.py` is a JSON-in/JSON-out API. One "editor" worker
  answers quick calls (validate, check an algorithm, summarise); a batch starts N workers that pull
  replication numbers from a shared counter. The summary uses the same `summarize_batch` as the
  CLI, so a browser run and `elevlab batch` on the same inputs have the same run id, scores and
  event hashes (checked: Lab Tower, 8 days, both algorithms).
- **Storage:** library items come from the repo (`library.json`, generated at build time) and are
  read-only; your items live in IndexedDB with JSON export/import. Committing results back to the
  repo (option C) is phase 6.
- **Bugs found while testing in the browser (fixed, with regression tests where it applies):**
  `batch.py` imported `multiprocessing`, which Pyodide lacks; JavaScript turns `1.0` into `1`,
  which changed the scenario hash (hashes now treat whole floats as integers); fast drags skipped
  cells in the served-floors matrix; links with `?` parameters fell back to the home page.
- **Trips no single elevator can make** (e.g. parking → high zone when the zones only meet at
  floor 0 and 10) are skipped, because transfers aren't simulated yet. The building check now warns
  about them, and results show how many trips per day were skipped. On the test building that was
  ~350 trips/day, about 1 in 5, which made its score look much better than it is. Transfers
  (sky lobbies) are the fix: phase 7, or earlier if zoned buildings matter to you.

## 17. Phase 4 notes (live mode and replays, as built)

- **One mechanism for both:** a live session is (building, scenario, algorithm, seed, day,
  interventions). The engine (`elevlab/live.py`) simulates ahead of the playback head in chunks and
  sends compact frames every 0.5 s of simulated time; the page plays them at ×1–×200 and
  interpolates car positions. A replay is a session without interventions: day *i* in Live is
  exactly day *i* of a batch (same event hash).
- **Interventions:** switch a wing's call mode, take an elevator out of service / back, send a
  crowd (N people at a floor, to a given or random floor). They apply at an exact tick and are
  recorded as events. To apply one at the moment you're watching, the page restarts the session
  with the new intervention list and re-simulates silently up to that tick (1.5–2 s in the browser
  for a 07:30–08:45 morning). History up to that moment is identical, and the saved run replays
  exactly. Checked: a day steered in the browser (B2 out + crowd of 40 at 08:45) has the same run id,
  score and event hash when run by the CPython engine.
- **Fast-forward rule:** only interventions may stop the engine from skipping quiet time. Stopping at
  viewing-chunk boundaries would call the algorithm on extra ticks, and a replay could drift from
  the batch day for algorithms that use time or randomness.
- **View:** canvas building view (wings, shafts, cars with load / doors / direction / out of
  service, people waiting up/down per hall with long waits in orange, people typing); a keypad panel
  per hall showing the latest entries and keys; an event log; live KPIs. Click any bar of a batch
  result (or "Watch the worst day") to open that day.
- **Saved live runs** keep their interventions and can be replayed from the result page.
- **Not yet:** removing an intervention (start the day again instead); stopping a crowd mid-way.

## 18. Phase 5 notes (versions, leaderboards, re-scoring — as built)

- **Versions:** buildings, scenarios, algorithms and score profiles keep every saved text as a
  version (number, date, optional note, SHA-256). For algorithms the hash is exactly the engine's
  algorithm hash, so a result always names the version it ran ("Directional nearest v2"). Version
  panels show history, a line diff against the editor, and restore (which saves as a new version).
- **Editor:** CodeMirror 6 for Python and YAML, loaded only on editor pages (main bundle stays
  ~140 kB; the editor chunk is ~475 kB). Upload a `.py`/`.yaml` or download it.
- **Benchmarks:** results carry `scenario_days_hash` (the scenario without name, description,
  replications, score profile and seed) and a `benchmark_id` = engine + building + days hash +
  usage profiles + seed. Every result with the same benchmark id simulated the same days, so a
  10-day and a 20-day run land on the same leaderboard.
- **Leaderboard** (web page and `elevlab leaderboard results/*.json`): one board per benchmark
  (a named scenario on a building, with its seed). Results of the same algorithm version are merged
  by day; ranking uses only the days every entry has; differences to the leader are paired.
- **Re-scoring:** every day's raw metrics are stored, so results and leaderboards can be scored with
  any profile (built-in or your own YAML) instantly, without re-simulating.
- **Dependencies:** CodeMirror packages and four of their own dependencies are pinned (npm
  `overrides`) to releases at least two weeks old.
- **First board (Tower A, workday morning, 10 days):** Nearest car 46.1, Directional nearest v2
  32.6 (worse on 9/10 days), Round robin 18.0. Preferring cars that will come anyway turned out
  worse than only using cars already heading the right way: a useful first lesson.

## 19. Phase 6 notes (sharing through the repository — as built)

- **Where things live:** `examples/`, `algorithms/` and the built-in score profiles ship with the
  project; `shared/{buildings,scenarios,algorithms,scores}/` hold what people published, and
  `shared/results/` holds published results. `elevlab.sharing.library_items` is the single list of
  library items (ids `lib:<stem>` for examples, `lib:shared:<kind>:<stem>` for shared ones), used by
  the site's bundler (`library.json`, plus `results.json` loaded only when results are needed) and by
  `elevlab bench`.
- **Publishing:** the **Share** page builds a bundle (same format as Export, plus an optional
  author). A result brings along the items it depends on; if the algorithm was edited after the
  run, the version that actually ran is shared as "Name vN", so a result always points at its code.
  Items are checked by the engine in the browser first. The bundle goes to `inbox/`, either with the
  person's own fine-grained token (GitHub contents API, token kept in sessionStorage, or
  localStorage if they choose) or by uploading the file on github.com (fork + pull request for
  people without write access).
- **Library workflow** (`.github/workflows/library.yml`, every push to main):
  1. *process* (read-only token, no stored credentials): `elevlab inbox` checks every item of
     every bundle and writes it under `shared/` (all or nothing per bundle; failures move to
     `inbox/rejected/` with an `.error.txt`), then `elevlab bench` runs the official benchmarks
     that aren't published yet. The changes leave the job as a patch.
  2. *commit* (write token, runs no published code): applies the patch only if every path is under
     `shared/` or `inbox/`, commits and pushes. `deploy.yml` runs after this workflow, so the site
     always includes the new files.
- **Identity, no duplicates:** a batch's run id (engine, building, scenario, algorithm, usage
  profiles, seed, replications) is computed before running (`batch.batch_identity`), so `bench`
  skips anything already in `shared/results/<run_id>.json`, and the same run published twice is
  stored once. Comparisons are stored as one file per algorithm; the leaderboard is the comparison.
- **Same names:** publishing an item with the name of an existing shared file replaces it; git keeps
  the old versions. Items whose text already exists in the library aren't duplicated.
- **Sources in the UI:** tags **mine** (this browser), **shared** (published), **official**
  (benchmark run by GitHub Actions with CPython) and **library** (shipped). Leaderboards merge all
  of them by benchmark id: official 20-day runs and a browser run of the same scenario land on the
  same board.
- **Engine version stays 0.5.0:** the simulation didn't change, so existing results keep their
  benchmark ids and merge with the official ones.
- **Trust:** for a few people. Published algorithms run in GitHub Actions without write access, but
  a malicious one could still write fake results in its own job; only merge code you've read.

## 20. Phase 7 notes (extras — as built)

- **Nothing changes unless used:** every feature is opt-in, the engine version stays 0.5.0, and a
  day without the new settings has the same event hash as before (pinned in `test_features.py`).
  The day's seed now spawns 7 streams instead of 6; the first 6 are unchanged and the 7th is freight.
- **Sky lobbies:** `transfer_floors` lists where people may change elevators. A trip no single
  wing can take gets a route from a breadth-first search over elevators (fewest changes, then
  shortest ride, then lowest floors), cached per (origin, destination, people/freight). The person
  rides to the first transfer floor, walks `transfer_walk_s`, and calls again (keypad or buttons of
  the next wing). Waiting time = first wait + the waits of later legs (`extra_wait`). Extra random
  draws (the wing of each leg) happen only for these trips, so other trips keep their numbers.
  Metrics: `transfer_trips`, `transfers`, `transfer_ttd_avg`. The building check uses the same
  routes, so it only warns about floors that no chain of elevators connects.
- **Restricted floors:** `restricted_floors` zones with `floors`, `access` (home floors allowed),
  `elevators` (only these stop there: the floors are removed from every other elevator's served
  floors) and `visitors`. The population model only draws destinations a person may visit; the
  rates model drops forbidden trips (`restricted_blocked` in the traffic info).
- **Freight:** elevators have `use: passengers | freight | both` and `freight_load_s`. The
  scenario's `freight:` block draws deliveries (Poisson per hour × stress) from dock floors to
  population-weighted or listed floors, optionally with a return trip. A load takes `size` places,
  boards only an empty car and nobody joins it. The SDK sees `DestinationCall.freight/size`,
  `CarView.use/has_freight`, and `load`/`free_space` in places; `feasible_cars` respects use.
  People metrics exclude freight; freight gets its own (`freight_wait_avg`, `freight_undelivered`,
  …), which score profiles may use.
- **Sweeps:** `elevlab.sweep` sets values by path (`building.wings[A].elevators[*].capacity`,
  `[id]`/`[n]`/`[*]`, `building.elevators[...]` for any wing, `elevator_count` to add/remove copies
  of a wing's last elevator), expands the cartesian product (max 200 points), checks every point with
  the engine, and runs a batch per point × algorithm. Result: `{type: "sweep", vary, points:
  [{values, label, batches}]}`; the browser saves the same structure as a result. The web page
  reuses one worker pool for all batches (`WorkerPool`), so Python boots once per worker. The result
  view draws small multiples (one panel per combination of the other settings) with the validated
  categorical palette (`--series-1..6`), a legend, direct labels, a hover crosshair and a table.
  Sweeps don't appear on leaderboards.
- **Example:** `examples/tower_b.yaml` (42 floors: low-rise wing to floor 19, shuttles 0↔20,
  high-rise keypad wing from the sky lobby, badge-only 39–40, a freight car) with
  `tower_b_morning.yaml`. Nearest car scores about 64, round robin about 42. It isn't an official
  benchmark yet; add it to `benchmarks.yaml` to make one.

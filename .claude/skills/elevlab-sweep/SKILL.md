---
name: elevlab-sweep
description: Create and run an Elevator Lab parameter sweep - the same scenario run at every combination of a few building or scenario settings (number of elevators, capacity, speed, door times, stress, call mode, walk time at sky lobbies...) with one or more algorithms. Use for "what if" and sizing questions ("how many cars do we need?", "is 4 m/s worth it?", "at what crowd level does it break down?", "keypad or buttons as traffic grows?").
---

# Elevator Lab: parameter sweep

A sweep answers a sizing or "what if" question by running a batch at every combination of the
values you list. Every point uses the same seed, so when only elevators change, the points are
compared on exactly the same simulated days.

## Workflow

1. **Frame the question** as one to three settings and their values, plus the algorithms. Keep
   the total small: points (product of value counts, max 200) × algorithms × days. 10 days per
   point is plenty for a first look. Tell the user roughly how long it will take: the CLI does
   about 1–2 simulated days per second per core for Tower A's morning.
2. **Find the paths** by reading the building and scenario files:
   - Paths start with `building.` or `scenario.`; then keys separated by dots.
   - Lists: `[A]` = item with id A, `[0]` = first item, `[*]` = every item.
   - `building.elevators[ID]` / `building.elevators[*]`: elevators in any wing.
   - `building.wings[A].elevator_count`: number of cars in wing A (copies of its last car are
     added, or the last ones removed).
   - Common: `building.wings[A].elevators[*].capacity`, `building.elevators[*].speed_mps`,
     `building.elevators[*].door_open_s`, `building.wings[B].call_mode`, `building.transfer_walk_s`,
     `scenario.stress_multiplier`, `scenario.call_mode_override` (a mapping).
3. **Write** `sweeps/<slug>.yaml`:
   ```yaml
   name: How many cars do we need?
   description: Wing A size and car capacity on a normal morning.
   building: examples/tower_a.yaml            # relative to the repo (or this file)
   scenario: examples/workday_morning.yaml
   algorithms: [algorithms/nearest_car.py]
   replications: 10                           # days per point (default: the scenario's)
   # seed: 123                                # default: the scenario's
   # score_profile: energy_saver              # default: the scenario's
   vary:
     - set: building.wings[A].elevator_count
       label: cars in wing A                  # optional, used in tables and charts
       values: [3, 4, 5]
     - set: building.wings[A].elevators[*].capacity
       label: capacity
       values: [10, 13, 16]
   ```
   The first `vary` entry is the chart's x axis on the site. Put the most interesting setting first.
4. **Run it** (long runs in the background) and save the full result:
   ```bash
   .venv/bin/elevlab sweep sweeps/<slug>.yaml --json sweeps/<slug>.result.json
   ```
   `-n` overrides days per point, `-j` the number of processes, and `--score-profile` re-grades.
   A bad path or a point the engine rejects fails before anything runs, naming the point.
5. **Answer the question**, not just the table: where the score stops improving (diminishing
   returns), where waits explode, and which algorithm wins at which setting. Use the 95 % intervals,
   because overlapping intervals mean "no clear difference". Suggest the next sweep if the answer
   sits at the edge of the range you tried.
6. **Report** the file, the table's key rows and the conclusion. Mention that the site's **Sweep**
   page can run the same settings in the browser, with charts. Don't commit or push unless asked.
   Result JSON files can be large, so ask before committing them.

## Gotchas

- Values replace whatever is at the path (lists and mappings included).
- Changing who travels (`stress_multiplier`, population) changes the simulated days, so those points
  aren't paired day by day. Elevator changes are.
- `elevator_count` copies the wing's last elevator (same served floors and speed). Check it's the
  car you want copied.
- Every point is checked with the engine, so a combination that makes the building invalid stops
  the sweep with the reason.

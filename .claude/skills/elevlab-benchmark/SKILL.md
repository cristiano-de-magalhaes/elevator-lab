---
name: elevlab-benchmark
description: Add, change or remove an official Elevator Lab benchmark (benchmarks.yaml) - a building + scenario that GitHub Actions runs for every library algorithm, publishing official results and a leaderboard on the site. Use when the user wants a new official leaderboard, wants a building/scenario to become a standard test, or asks which benchmarks exist and which still need runs.
---

# Elevator Lab: official benchmark

Each entry in `benchmarks.yaml` is a board on the site's Leaderboard. On every push to `main` the
library workflow runs every library algorithm (`algorithms/` and `shared/algorithms/`) on every
entry that isn't published yet, with CPython, and commits the results to `shared/results/` tagged
**official**.

## Workflow

1. **Make sure the building and scenario exist in the library** (`examples/` or
   `shared/buildings|scenarios/`). If not, create them first with the elevlab-building or
   elevlab-scenario skill. Validate the pair:
   ```bash
   .venv/bin/elevlab validate <building> <scenario>
   ```
2. **Add the entry** to `benchmarks.yaml`, keeping the file's comments:
   ```yaml
   benchmarks:
     - building: examples/tower_b.yaml
       scenario: examples/tower_b_morning.yaml
       replications: 20          # days; 20 is the project's standard (default: the scenario's)
       # algorithms: [algorithms/*.py, shared/algorithms/*.py]   # default: every library algorithm
   ```
   The seed is always the scenario's.
3. **Estimate the cost:**
   ```bash
   .venv/bin/elevlab bench --dry-run
   ```
   This lists every run still missing. Each is a batch of `replications` days per algorithm, run in
   GitHub Actions on every push until published. Time one batch locally if unsure:
   `.venv/bin/elevlab batch <building> <scenario> algorithms/nearest_car.py -n 20`.
4. **Optionally produce the results locally** (same files the workflow would write):
   ```bash
   .venv/bin/elevlab bench
   ```
5. **Report** the new entry, what `--dry-run` says will run, and that the results become official
   (and public on the site) on the next push to `main`. Pushing is outward-facing: don't commit or
   push unless the user asks.

## Gotchas

- A benchmark's identity comes from the building, the scenario's day-shaping settings, the
  algorithm code, the usage profiles, the seed and the number of days. Changing any of these creates new runs and a new board. Old results
  stay, but they become another board.
- Removing an entry stops future runs. Already published results stay in `shared/results/` until deleted.
- Keep the number of entries small: every new algorithm runs on all of them.

---
name: elevlab-scenario
description: Create or change an Elevator Lab scenario (YAML) from plain language - the time window (morning peak, lunch, full day), traffic (from the building's population or fixed arrival rates), stress level, Monte Carlo days and seed, random breakdowns and planned maintenance, keypad behaviour and special codes, call-mode overrides, freight deliveries and the score profile. Use whenever the user wants to test a building under some situation ("a busy Monday morning", "lunch rush with one elevator down", "30% more people", "deliveries every 10 minutes").
---

# Elevator Lab: scenario

A scenario says *how* a building is stressed. Turn a situation into a scenario file, check it
against the building it's meant for, and run one day.

The full format is in [reference.md](reference.md). Read it before writing the file.

## Workflow

1. **Find the building** the scenario is for (ask if it's ambiguous). Read its file: floor
   numbers, wing and elevator ids, lobby and basement floors, freight elevators. A scenario that
   names floors or elevators only fits buildings that have them.
2. **Choose the traffic model:**
   - `population` (default, recommended): trips come from the people on each floor and their
     usage profiles (arrivals, lunch, meetings, visitors, departures). Set a `time_window` in clock
     time. Good for "morning", "lunch", "whole day".
   - `rates`: fixed Poisson arrivals per minute with a trip mix. Good for synthetic tests ("20
     people per minute for half an hour") or buildings without floor_groups.
3. **Translate the situation into settings** (defaults in the reference; state your choices):
   - Busier or quieter than usual → `stress_multiplier` (1.3 = 30 % more people and visitors), or
     `attendance_override` (share of people who come in).
   - Elevator broken or in maintenance → `random_events` (`breakdown` with a probability per
     hour, or `out_of_service` for one elevator from–to).
   - Compare call modes without editing the building → `call_mode_override: { A: up_down }`.
   - Deliveries → `freight:` (needs an elevator with `use: freight` or `both`).
   - How results are graded → `score_profile:` a built-in name (comfort_first, energy_saver,
     peak_throughput). For a custom profile, make it with the elevlab-score-profile skill and apply it
     with `--score-profile` or the site's "Score with" menu. Don't put a file path here, because
     the site can't follow paths.
   - Keep `replications` 20–50 for real comparisons, 3–5 for a quick look. Use a fixed `seed`
     (e.g. today's date as a number) so results are repeatable.
4. **Save** as `shared/scenarios/<slug>.yaml` (default; everyone sees it after a push), or
   `examples/<slug>.yaml` if the user wants a project example. `<slug>` = lowercase name with
   non-alphanumerics → `_`. Start the name with the building's name, e.g. "Tower B - lunch rush".
5. **Validate against the building** and fix until clean:
   ```bash
   .venv/bin/elevlab validate <building.yaml> <scenario.yaml>
   ```
6. **Run one day** and look at the numbers:
   ```bash
   .venv/bin/elevlab run <building.yaml> <scenario.yaml> algorithms/nearest_car.py
   ```
   Check the passenger count is plausible for the window, `unroutable_trips` is 0, and freight
   deliveries appear if you added freight. If the building saturates (huge waits, many unserved),
   say so. That may be the point of the scenario, or a sign the stress is too high.
7. **Report:** path, what the scenario models, one-day KPIs, and how to run a batch
   (`elevlab batch B S algo -n 20`) or open it on the site (Run page). Don't commit or push unless asked.

## Gotchas

- Use either `time_window` or `duration_s`, not both. `time_window` uses clock times ("07:30").
  With `duration_s` the clock starts at 00:00, so `out_of_service` from/to are offsets ("00:10" = 10 min in).
- `drain_s` (default 900) is extra time after the window to deliver people already travelling.
- The population model ignores `per_min`, `arrivals`, `mix`, `entrance_floors` and
  `destination_weights`; setting them switches the model to `rates`.
- Special codes in `keypad_behavior` should exist in the building's keypad. A fixed code (no
  `{floor}`) needs a `destination`.
- Day-shaping settings (everything except name, description, replications, seed and
  score_profile) define a new benchmark: changing them makes a new leaderboard board.

---
name: elevlab-algorithm
description: Write, improve or debug an Elevator Lab dispatch algorithm in Python (a subclass of elevlab.sdk.Controller) from a plain-language idea - "send the closest idle car", "park cars at the lobby in the morning", "zone the cars", "prioritise VIP codes", "minimise energy", "handle freight first". Use whenever the user wants a new elevator control strategy, wants to change how an existing algorithm decides, or wants to know why their algorithm scores badly.
---

# Elevator Lab: algorithm

Turn a dispatch idea into a working `Controller`, prove it runs on every kind of wing, and measure
it against the baselines on the same simulated days.

The SDK reference is in [reference.md](reference.md). Read it before coding. The baselines
`algorithms/nearest_car.py` and `algorithms/round_robin.py` show the patterns.

## Workflow

1. **Pin down the idea:** what decides which car serves a call (distance, load, direction, zones,
   time of day, flags from special codes…), and what idle cars should do. If the idea is vague,
   pick a concrete, explainable rule and say what you picked.
2. **Handle both call modes** unless the user limits it:
   - up/down buttons → `on_tick` hands pending hall calls to cars with `Command.add_stop`.
   - keypad (destination dispatch) → `assign(call, state)` must return a car id from
     `state.feasible_cars(call)`.
   Set `supports` to the modes it really handles.
3. **Write the file** `shared/algorithms/<slug>.py` (default; on a push, GitHub Actions runs it on
   the official benchmarks and it shows on the leaderboards). Use `algorithms/<slug>.py` only when the
   user wants a project baseline. Include:
   - a module docstring explaining the rule in plain words,
   - `from elevlab.sdk import Command, Controller`,
   - exactly one Controller subclass with a human `name` (or set `CONTROLLER = TheClass`).
   Use only the standard library and numpy (the site runs it in Pyodide). Take randomness from the
   `rng` passed to `setup`, never `random` or the clock, so runs stay repeatable.
4. **Run one day on buildings that exercise it:**
   ```bash
   .venv/bin/elevlab run examples/tower_a.yaml examples/workday_morning.yaml <file>   # keypad wing + up/down wing
   .venv/bin/elevlab run examples/tower_b.yaml examples/tower_b_morning.yaml <file>   # sky lobby, badge floors, freight
   ```
   An exception in a hook stops the run with the traceback, so fix it. Check `rejected_commands` /
   `rejected_assignments` (the engine refused something) and `unserved` (people never delivered).
   Cars that never get a stop are the usual cause of huge waits.
5. **Compare on the same days** (paired; the first one is the baseline):
   ```bash
   .venv/bin/elevlab compare examples/tower_a.yaml examples/workday_morning.yaml algorithms/nearest_car.py <file> -n 10
   ```
   Score: 0–100, higher is better. Report the difference and whether its 95 % interval excludes 0.
   If the user wants better results, iterate: change one thing, re-compare, keep what helps.
6. **Report:** file path, the rule in two sentences, one-day sanity results and the comparison
   table. Mention that pushing `shared/algorithms/` makes it an official benchmark entrant. Don't
   commit or push unless asked.

## Gotchas

- Return `{car_id: Command}` or `{car_id: [Command, ...]}` (or None) from hooks. Anything else is an error.
- `call.eligible_cars` (hall calls) already excludes cars that can't take people from that button
  (zones, freight-only cars). Prefer it over `state.wing(w).elevators`.
- `car.free_space` is 0 while it carries freight. Freight calls (`call.freight`) need an empty
  car with `use` freight/both; `feasible_cars` already filters them.
- Don't add stops at floors the car doesn't serve. They are rejected and counted, and the call stays unanswered.
- `next_stop` controls stop order (LOOK by default). Override it only on purpose and return a served
  floor or None.
- Keep hooks fast: they run every tick (0.25 s simulated) for whole days, and in the browser too.

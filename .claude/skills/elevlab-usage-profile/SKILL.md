---
name: elevlab-usage-profile
description: Create or change an Elevator Lab usage profile - the daily behaviour of the people on a floor (when they arrive and leave, lunch, trips between floors, visitors, where they come from). Use when a building needs a kind of floor the built-ins (office, restaurant, lobby, parking, residential, gym) don't cover, e.g. hotel, hospital, school, call centre, shift work or a coworking floor, or when the user wants to change how a floor's people behave ("people here arrive at 6am", "more meetings", "lots of visitors").
---

# Elevator Lab: usage profile

A usage profile describes one kind of floor. Floors pick a profile by name in the building's
`floor_groups`; the population model turns profiles into trips.

The format is in [reference.md](reference.md). Read it before writing.

## Workflow

1. **Start from the closest built-in.** Read it in
   `engine/elevlab/population/builtin_profiles/<name>.yaml` (office, restaurant, lobby, parking,
   residential, gym), or list them all with `.venv/bin/elevlab profiles`. Change only what the
   user's description implies, and keep realistic spreads (`sd`) so days vary.
2. **Decide where it lives:**
   - **Inline in a building** (default): add it under the building's `profiles:` key, then use
     it in `floor_groups`. This works in both the site and the CLI, and it travels with the building
     when shared. An inline profile with a built-in's name replaces that built-in for this building.
   - **A profiles folder** (CLI only): `profiles/<name>.yaml`, used with `--profiles profiles/`. Use
     it only if the user wants one profile for many buildings and runs from the command line.
3. **Name it** in lowercase (`hotel`, `clinic`). Other profiles can refer to floors by profile
   name in `arrive_from`, `goes_to` and `targets`.
4. **Validate** the building that uses it, and check the profile is listed as used:
   ```bash
   .venv/bin/elevlab validate <building.yaml> <scenario.yaml>
   ```
5. **Check the behaviour** with one day in a time window where the profile matters (e.g. a
   population scenario covering its arrival or lunch hours):
   ```bash
   .venv/bin/elevlab run <building.yaml> <scenario.yaml> algorithms/nearest_car.py
   ```
   Compare the passenger count with a quick estimate (people × attendance × trips) and adjust.
6. **Report** what changed against the built-in it's based on, where it's stored, and the one-day
   numbers. Don't commit or push unless asked.

## Gotchas

- `schedule: work` people start outside (arrival → departure). `schedule: home` people start
  inside (leave → return), e.g. residents and hotel guests.
- A work schedule needs both `arrival` and `departure`, or neither (people who never come and go).
  A home schedule needs `leave` and `return`.
- Weights in `arrive_from`, `goes_to` and `targets` are relative and don't need to sum to 1. A role
  that matches no floor in the building is dropped.
- Visitors' `per_hour` is per floor, not per building.

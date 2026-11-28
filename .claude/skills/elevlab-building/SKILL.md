---
name: elevlab-building
description: Create or change an Elevator Lab building (YAML) from a plain-language description - floors and basements, wings, elevators (capacity, speed, served floors, express zones), call modes (up/down, keypad, hybrid), keypads and special codes, population and usage per floor, sky lobbies (transfer floors), badge-only (restricted) floors and freight elevators. Use whenever the user wants a new building, tower, office, hotel, residential block or parking for the simulator, or to edit one ("add a wing", "make floors 30-35 badge-only", "add a freight elevator").
---

# Elevator Lab: building

Turn a description like *"a 25-floor office with 2 basements, 6 elevators in two wings, the top 5
floors are a restaurant and a gym"* into a building file the engine accepts, then prove it works.

The full format, every field and its default is in [reference.md](reference.md). Read it before
writing the file.

## Workflow

1. **Gather what matters.** Floors (lowest/highest), wings, elevators and what they serve, call
   mode, who is on which floor. If the user leaves something out, choose sensible defaults
   rather than asking, and say which defaults you chose. Ask only when the building can't be drawn
   at all (e.g. no idea how tall it is).
   Rules of thumb when guessing:
   - Office: ~1 elevator per 150–250 people; capacity 13 (≈1000 kg); 2.5 m/s up to ~20 floors,
     4–6 m/s for taller or express cars; population ≈ 10–12 m² per person, so 40–80 per floor.
   - Above ~25 floors use zones (low-rise / high-rise with an express run) or sky lobbies.
   - Lobby floor 0 with `profile: lobby`; basements are negative floors with `profile: parking`, population 0.
2. **Pick where to save** (`<slug>` = lowercase name, non-alphanumerics → `_`):
   - `shared/buildings/<slug>.yaml` (default): shows up on the site for everyone after a push.
   - `examples/<slug>.yaml`: only when the user wants a project example shipped with the repo.
   - Editing an existing building: change that file in place and keep its comments.
3. **Write the YAML** with short comments explaining the non-obvious choices (zones, why a car is
   express, how `auto` population is split). Use `floor_groups` for ranges instead of floor-by-floor.
4. **Validate and fix** until it's clean:
   ```bash
   .venv/bin/elevlab validate <file>
   ```
   Read every warning: unreachable floors, population over capacity and missing lobby links all
   mean the building isn't what the user meant. If `.venv` is missing:
   `uv venv .venv && uv pip install -p .venv -e "engine[dev]"`.
5. **Smoke run one day** with a scenario that fits. For a population building use
   `examples/workday_morning.yaml`, or make one with the elevlab-scenario skill when the
   building's floors don't match:
   ```bash
   .venv/bin/elevlab run <file> examples/workday_morning.yaml algorithms/nearest_car.py
   ```
   Note: example scenarios that name floors or elevators (`entrance_floors`, `call_mode_override`,
   freight docks, out_of_service elevators) only fit their own building.
   If the score is very low or `unroutable_trips` > 0, look at why (too few cars, floors no car
   connects) and fix or report it.
6. **Report:** the file path, a short summary (floors, wings, cars, people), the validation result,
   the one-day KPIs (score, average wait, unserved), and how to open it: the site's Library once
   pushed, or the CLI command above. Don't commit or push unless asked.

## Gotchas

- `served_floors` uses floor sets: `"all"`, `"0"`, `"-2..15"`, `"0,16..29"`. Every elevator must
  serve at least two floors, and `start_floor` must be one of them.
- Every populated floor needs a way to the lobby: directly, or by changing at `transfer_floors`.
- A keypad or hybrid wing that serves basements needs the `-` key (the standard keypad has it).
- `population: auto` splits `normal_capacity` minus the fixed populations over the `auto` floors.
- Usage profiles: built-ins are office, restaurant, lobby, parking, residential, gym. For a new
  kind of floor (hotel, clinic, school…) use the elevlab-usage-profile skill and add it inline under
  `profiles:`. Inline profiles work in both the site and the CLI.
- Restricted floors remove those floors from every elevator not listed in the zone.
- Freight elevators (`use: freight`) carry no people, and only matter when a scenario has a `freight:` block.

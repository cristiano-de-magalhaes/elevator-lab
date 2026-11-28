# Building format (engine 0.5.0)

Source of truth: `engine/elevlab/model/building.py`. Unknown keys are errors.

## Top level

| Key | Required | Default | Meaning |
|---|---|---|---|
| `name` | no | "Unnamed building" | shown everywhere; the file name is its slug |
| `description` | no | | free text |
| `floors` | yes | | `{ lowest: -2, highest: 29 }` or a count `12` (= floors 0..11) |
| `floor_height_m` | no | 3.5 | metres per floor (energy, travel time) |
| `normal_capacity` | no | 0 | people who normally work/live here; `auto` floors share it |
| `lobby_floors` | no | floors with `profile: lobby`, else 0 | floor set; people enter/leave here |
| `wings` | yes | | list of wings (below) |
| `floor_groups` | no | | population and usage per floor (below) |
| `defaults` | no | | elevator settings applied to every elevator unless it sets its own |
| `keypads` | no | `standard` | keypad layouts and special codes (below) |
| `profiles` | no | | inline usage profiles `{name: {...}}` (see the elevlab-usage-profile skill) |
| `transfer_floors` | no | none | sky lobbies: floor set where people may change elevators |
| `transfer_walk_s` | no | 20 | walk between elevators at a transfer floor (s) |
| `restricted_floors` | no | | badge-only zones (below) |

Floor sets everywhere: `"all"`, `"0"`, `"-2..15"`, `"0,16..29"`, an integer, or a YAML list of these.

## Wings

```yaml
wings:
  - id: A                     # default A, B, C…
    call_mode: keypad         # up_down (default) | keypad | hybrid
    keypad: standard          # a layout from `keypads` (default standard)
    keypad_floors: "0,-2..-1" # hybrid only: floors with a keypad (default: lobbies + basements it serves)
    elevators: [...]
```

- `up_down`: classic buttons; the destination is pressed inside the car.
- `keypad`: destination dispatch; people type the floor, the algorithm assigns a car at once.
- `hybrid`: keypads on `keypad_floors`, up/down buttons elsewhere.

## Elevators

```yaml
elevators:
  - { id: A1, capacity: 13, speed_mps: 2.5, served_floors: "-2..15" }
  - { id: A3, capacity: 13, speed_mps: 4.0, served_floors: "0,16..29" }   # express zone
  - { id: F1, use: freight, capacity: 20, speed_mps: 1.6, freight_load_s: 25 }
```

| Key | Default | Meaning |
|---|---|---|
| `id` | wing id + number | unique in the building |
| `capacity` | 13 | people (places); ≥ 1 |
| `speed_mps` | 2.5 | top speed |
| `acceleration_mps2` | 1.0 | |
| `door_open_s` / `door_close_s` | 2.0 / 2.0 | |
| `boarding_s_per_person` | 1.2 | time per person in or out |
| `min_dwell_s` | 1.0 | minimum time doors stay open |
| `served_floors` | all | floor set; at least two floors |
| `start_floor` | first lobby it serves, else its lowest floor | must be served |
| `use` | passengers | passengers \| freight \| both |
| `freight_load_s` | 20 | time to roll one freight load in or out |

Any of these (except `id`, `served_floors`) can go under top-level `defaults:`.

## Floor groups (population and usage)

```yaml
floor_groups:                  # later lines override earlier ones
  - { floors: "-2..-1", profile: parking,    population: 0 }
  - { floors: "0",      profile: lobby,      population: 10 }
  - { floors: "1",      profile: restaurant, population: 25 }
  - { floors: "2..15",  profile: office,     population: 55 }    # 55 on EACH floor
  - { floors: "16..29", profile: office,     population: auto }  # share what's left of normal_capacity
```

Keys: `floors` (required), `profile`, `population` (number per floor, or `auto`).
Built-in profiles: `office`, `restaurant`, `lobby`, `parking`, `residential`, `gym`
(`.venv/bin/elevlab profiles` lists them). Floors without a profile get no trips of their own.

## Keypads and special codes

```yaml
keypads:
  standard:                               # override or add layouts
    keys: ["1","2","3","4","5","6","7","8","9","-","0","*","Cancel","Confirm"]   # default
    special_codes:
      "*": { destination: 0 }             # "* Confirm" -> lobby
      "*{floor}": { priority: true }      # "* 1 2 Confirm" -> priority trip to floor 12
      "*99": { destination: 30, vip: true }
```

Codes start with `*`; `{floor}` stands for typed digits. Keys other than `destination` become
flags the algorithm sees. A layout needs digits 0–9 and `Confirm`. Which codes people actually type
and how often is set in the scenario (`keypad_behavior.special_codes`).

## Sky lobbies (transfer floors)

```yaml
transfer_floors: "0,20"     # people may change elevators here
transfer_walk_s: 15
```

A trip that no single wing can take is routed over several elevators: fewest changes first, then
the shortest ride. Each leg waits again; waiting time counts every leg. Typical tower: a low-rise
wing (0..19), shuttles 0↔20, a high-rise wing 20..40 starting at the sky lobby.

## Restricted (badge-only) floors

```yaml
restricted_floors:
  - floors: "39..40"
    access: "39..40"       # home floors whose people may go there (default: the zone's floors)
    elevators: [H3, F1]    # only these stop there (default: any that serve them)
    visitors: false        # default true
```

Zones can't overlap. Listed elevators must exist. The zone's floors are removed from every
other elevator's served floors.

## Checks the engine does

Errors: missing `floors`/`wings`, duplicate ids, bad floor sets, unknown keys, `start_floor` not
served, unknown keypad, basements on a keypad without `-`, unknown elevators in a zone.
Warnings (`elevlab validate` prints them): populated floors no elevator serves, floors not
connected to a lobby (even with transfers), population above/below `normal_capacity`, no elevator
carrying people.

## Complete example (sky lobby + freight)

See `examples/tower_b.yaml` in the repo; `examples/tower_a.yaml` (two wings, express car, keypad
codes) and `examples/small_office.yaml` (minimal) are good starting points.

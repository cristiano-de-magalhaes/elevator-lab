# Scenario format (engine 0.5.0)

Source of truth: `engine/elevlab/scenario.py`. Unknown keys are errors.
Times: `"08:30"`, `"08:30:15"`, `"00:20"` (a duration) or plain seconds.

## Top level

| Key | Default | Meaning |
|---|---|---|
| `name` | "Unnamed scenario" | e.g. "Tower A - workday morning" |
| `description` | | free text |
| `time_window` | | `{ from: "07:30", to: "10:00" }`: clock window (population model) |
| `duration_s` | | instead of `time_window`: seconds from 00:00 (typical for rates) |
| `drain_s` | 900 | extra seconds to deliver everyone already travelling |
| `tick_s` | 0.25 | simulation step, ≤ 2 |
| `seed` | 0 | whole number ≥ 0; day i of a seed is always the same day |
| `replications` | 30 | Monte Carlo days per batch |
| `long_wait_s` | 60 | threshold for `long_wait_share` |
| `stress_multiplier` | 1.0 | more/fewer people, visitors and freight (1.2 = +20 %) |
| `attendance_override` | null | 0–1: share of each floor present today (overrides profiles) |
| `call_mode_override` | {} | `{ A: up_down, B: keypad }`: per wing, for this scenario |
| `traffic` | population | see below |
| `keypad_behavior` | see below | how people type |
| `random_events` | [] | breakdowns and maintenance |
| `freight` | none | deliveries (see below) |
| `score_profile` | comfort_first | built-in: comfort_first \| energy_saver \| peak_throughput |
| `fast_forward` | true | skip quiet stretches (results unchanged) |

## Traffic: population model (default)

```yaml
traffic:
  model: population
  wing_choice: equal        # equal | by_elevators | { A: 2, B: 1 }
  button_press_s: 1.0
```

Who travels comes from the building's `floor_groups` and usage profiles; the time window picks
which part of the day is simulated (e.g. 07:30–10:00 = arrivals, 11:30–14:00 = lunch, 06:00–21:00 =
whole day).

## Traffic: rates model

```yaml
traffic:
  per_min: 20                         # constant, or:
  arrivals:                           # Poisson segments (seconds from the start)
    - { from_s: 0,   to_s: 600,  per_min: 15 }
    - { from_s: 600, to_s: 1500, per_min: 25 }
  mix: { incoming: 0.8, outgoing: 0.1, interfloor: 0.1 }   # default incoming only
  entrance_floors: { 0: 0.8, -1: 0.2 }   # or a list; default: the lobby floors
  destination_weights: population        # or uniform
  wing_choice: equal
  button_press_s: 1.0
```

## Keypad behaviour

```yaml
keypad_behavior:
  key_press_s: 0.6            # seconds per key
  key_time_sigma: 0.3         # spread of personal typing speed (lognormal)
  typo_probability: 0.03      # 0–1
  group_leader_types: 0.7     # in a group, chance only the first person types
  special_codes:              # who types which code
    - { code: "*{floor}", probability: 0.02 }          # priority-style codes, any destination
    - { code: "*", destination: 0, probability: 0.3 }  # fixed code: needs its destination
```

## Random events

```yaml
random_events:
  - { type: breakdown, probability_per_hour: 0.02, duration: { dist: exponential, mean: "00:20" }, elevators: all }
  - { type: out_of_service, elevator: A2, from: "08:00", to: "09:00" }   # planned; elevator may be a list
```

`elevators` for breakdowns: `all` (default) or a list of ids. Without `to`, out_of_service lasts
to the end.

## Freight

```yaml
freight:
  per_hour: 6                 # deliveries per hour (× stress), default 4
  from: "-1"                  # dock floor(s); default the lowest floor a freight elevator serves
  to: population              # or a floor set like "5..20"
  size: { dist: uniform, from: 4, to: 8 }   # places each load takes, default 6
  round_trip: true            # the cart goes back to the dock after `stay` (default true)
  stay: { dist: exponential, mean: "00:15" }
  hours: { from: "08:00", to: "11:00" }     # default: the whole window
```

Needs at least one elevator with `use: freight` or `both`. Freight rides alone and is measured apart
(`freight_wait_avg`, `freight_undelivered`…); it has its own random stream, so people traffic
doesn't change.

## Distributions

```yaml
{ dist: normal, mean: "08:30", sd: "00:25" }
{ dist: uniform, from: "09:00", to: "10:00" }
{ dist: exponential, mean: "00:20" }
{ dist: fixed, value: "00:45" }       # or just "00:45"
{ dist: poisson, mean: 0.3, offset: 1 }
```

Counts (freight `size`) use plain numbers instead of times.

## Examples in the repo

`examples/workday_morning.yaml`, `workday_lunch.yaml`, `full_day.yaml` (population, Tower A),
`morning_peak.yaml`, `quick_test.yaml` (rates), `tower_b_morning.yaml` (freight, Tower B).

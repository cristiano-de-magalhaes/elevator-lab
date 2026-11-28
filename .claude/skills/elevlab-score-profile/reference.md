# Score profile format (engine 0.5.0)

Source of truth: `engine/elevlab/scoring/score_profile.py`. Unknown keys are errors.

```yaml
name: comfort_first
description: Passenger experience first, energy second.
metrics:                                   # each -> 0..100 points; weighted average
  - { metric: wait_avg,  target: 25,  worst: 120, weight: 0.35 }   # seconds
  - { metric: wait_p95,  target: 60,  worst: 300, weight: 0.25 }
  - { metric: ttd_avg,   target: 60,  worst: 240, weight: 0.20 }
  - { metric: energy_m_per_passenger, target: 15, worst: 60, weight: 0.10 }
  - { metric: crowding_avg_load, target: 0.6, worst: 1.0, weight: 0.10 }
penalties:                                 # subtracted after the average
  - { metric: unserved, per_unit: 0.5 }    # -0.5 points per person never delivered
  - { metric: stranded, per_unit: 1.0 }
custom_python: |                           # optional
  def score(metrics, base):                # base = weighted average - penalties
      return base - 5 * metrics["stranded"]
```

score = Σ(weight × points) / Σ weight − Σ penalties. Points are linear between target (100) and
worst (0), clamped. Needs at least one metric (or `custom_python`).

## Scorable metrics

| Metric | Unit / meaning | Better |
|---|---|---|
| `wait_avg`, `wait_p50`, `wait_p95`, `wait_max` | s from arriving at the hall to boarding (all legs) | lower |
| `ttd_avg`, `ttd_p95`, `ttd_max` | s from arriving at the hall to arriving at the destination | lower |
| `long_wait_share` | share of people waiting > scenario `long_wait_s` (0–1) | lower |
| `crowding_avg_load` | average car load at departure (0–1 of capacity) | lower |
| `full_car_refusals` | times someone was left behind by a full car | lower |
| `energy_distance_m` | metres travelled by all cars | lower |
| `energy_starts` | car starts | lower |
| `energy_m_per_passenger` | metres per passenger | lower |
| `empty_door_cycles` | stops where nobody got in or out | lower |
| `unserved`, `unserved_waiting`, `unserved_riding` | people not delivered by the end | lower |
| `stranded` | people no wing could take | lower |
| `evictions` | people let out of a broken car | lower |
| `keypad_keys_pressed`, `keypad_cancels`, `keypad_invalid_entries`, `keypad_reassignments` | keypad effort | lower |
| `rejected_commands`, `rejected_assignments` | algorithm requests the engine refused | lower |
| `served` | people delivered | higher |
| `passengers` | people who travelled | neutral |
| `unroutable_trips` | trips no elevator chain connects | lower |
| `transfers`, `transfer_trips`, `transfer_ttd_avg` | sky lobby changes (only with transfer_floors) | lower / neutral / lower |
| `freight_trips`, `freight_wait_avg`, `freight_wait_p95`, `freight_undelivered` | freight (only with a `freight:` block) | neutral / lower |

## Built-ins

`comfort_first`, `energy_saver`, `peak_throughput` in `engine/elevlab/scoring/builtin_scores/`.

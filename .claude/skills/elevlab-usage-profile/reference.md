# Usage profile format (engine 0.5.0)

Source of truth: `engine/elevlab/population/profiles.py`. Unknown keys are errors.

```yaml
name: office                  # inline profiles take the key's name instead
description: Office workers, 9-to-6 style day with lunch and meetings
schedule: work                # work (start outside) | home (start inside)
attendance: { mean: 0.85, sd: 0.05 }    # share present that day; or a plain number like 0.9
arrival:   { dist: normal, mean: "08:30", sd: "00:25" }   # work schedule
departure: { dist: normal, mean: "17:45", sd: "00:40" }
# leave:  { dist: normal, mean: "08:00", sd: "00:45" }    # home schedule instead
# return: { dist: normal, mean: "18:30", sd: "01:00" }
arrive_from: { lobby: 0.8, parking: 0.2 }   # where they enter/leave the building (default lobby)
lunch:                                      # optional
  probability: 0.6
  time:     { dist: normal, mean: "12:30", sd: "00:30" }
  duration: { dist: normal, mean: "00:50", sd: "00:10" }
  goes_to:  { lobby: 0.6, restaurant: 0.4 }
  group_size: { dist: poisson, mean: 1.0, offset: 1 }
interfloor:                                 # optional: trips to other floors and back
  trips_per_hour: 0.3                       # per person
  targets: { same_profile: 0.7, any: 0.3 }
  stay: { dist: exponential, mean: "00:20" }
visitors:                                   # optional
  per_hour: 2                               # per floor
  hours: { from: "09:00", to: "17:00" }
  stay: { dist: normal, mean: "00:45", sd: "00:15" }
  arrive_from: { lobby: 1.0 }
  group_size: { dist: poisson, mean: 0.5, offset: 1 }
```

Required: `lunch` needs `time`, `duration`, `goes_to` when present.

## Roles (in arrive_from / goes_to / targets)

- `lobby`: the building's lobby floors
- any profile name: floors using that profile (`parking`, `restaurant`, `gym`, your own…)
- a floor number: that floor
- `same_profile`, `any` (interfloor `targets` only): floors with the same profile / any populated floor

## Distributions

`{dist: normal, mean, sd}`, `{dist: uniform, from, to}`, `{dist: exponential, mean}`,
`{dist: fixed, value}` (or just `"00:45"`), `{dist: poisson, mean, offset}` (counts).
Times are `"HH:MM"`, `"HH:MM:SS"` or seconds.

## Inline in a building

```yaml
profiles:
  hotel:
    schedule: home
    attendance: 0.7
    leave:  { dist: normal, mean: "09:30", sd: "01:00" }
    return: { dist: normal, mean: "19:00", sd: "01:30" }
    arrive_from: { lobby: 1.0 }
    lunch: null
floor_groups:
  - { floors: "5..20", profile: hotel, population: 40 }
```

## Built-ins

`engine/elevlab/population/builtin_profiles/`: office, restaurant, lobby, parking,
residential, gym.

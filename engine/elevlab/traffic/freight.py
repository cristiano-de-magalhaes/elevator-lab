"""Freight: deliveries, carts, cleaning trolleys. They travel only in elevators with
``use: freight`` or ``use: both``, always alone (no people in the car), take several places
(``size``) and need time to roll in and out (the elevator's ``freight_load_s``).

Scenario:

    freight:
      per_hour: 4                  # deliveries per hour (Poisson)
      from: "-1"                   # loading dock floor(s); default: the lowest served floor
      to: population               # 'population' (weighted by people) or a floor set (uniform)
      size: { dist: uniform, from: 4, to: 8 }    # places taken (a person = 1); default 6
      round_trip: true             # the cart comes back to the dock after `stay`
      stay: { dist: exponential, mean: "00:15" }
      hours: { from: "08:00", to: "17:00" }      # population model only; default: the whole window
"""

from __future__ import annotations

import numpy as np

from .generator import RawTrip


def freight_raw_trips(building, scenario, rng) -> list[RawTrip]:
    F = scenario.freight
    served = {f for e in building.elevators if e.carries("freight") for f in e.served_floors}
    docks = [f for f in F.docks if f in served] if F.docks else ([min(served)] if served else [])
    if not docks:
        return []
    if F.targets:
        targets = {f: 1.0 for f in F.targets if f in served}
    else:
        targets = {f: float(building.floors[f].population) for f in served if building.floors[f].population > 0}
    targets = {f: w for f, w in targets.items() if f not in docks and w > 0}
    if not targets:
        return []
    floors = np.array(sorted(targets), dtype=int)
    w = np.array([targets[f] for f in floors], dtype=float)
    w /= w.sum()

    start, end = 0.0, scenario.duration_s
    if F.hours is not None:
        start = max(start, F.hours[0] - scenario.window_start)
        end = min(end, F.hours[1] - scenario.window_start)
    if end <= start:
        return []
    n = int(rng.poisson(F.per_hour * scenario.stress_multiplier * (end - start) / 3600.0))
    raws = []
    for t in sorted(float(x) for x in rng.uniform(start, end, n)):
        dock = docks[int(rng.integers(len(docks)))]
        dest = int(floors[int(rng.choice(len(floors), p=w))])
        size = max(1, int(round(F.size.sample(rng))))
        stay = F.stay.sample(rng)
        raws.append(RawTrip(t, dock, dest, "freight", size=size))
        if F.round_trip and t + stay < scenario.duration_s:
            raws.append(RawTrip(t + stay, dest, dock, "freight", size=size))
    return raws

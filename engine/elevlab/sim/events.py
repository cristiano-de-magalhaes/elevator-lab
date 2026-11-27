"""Random and scheduled events: breakdowns and maintenance windows.

The schedule is generated up front from its own random stream, so every algorithm faces exactly
the same breakdowns (they don't depend on how the cars are used).
"""

from __future__ import annotations

from ..errors import ConfigError


def generate_service_events(building, scenario, rng, horizon_s: float):
    """Returns a time-sorted list of (t, order, car_id, "down" | "up")."""
    ids = [e.id for e in building.elevators]
    out = []
    order = 0
    for spec in scenario.events:
        targets = list(ids) if spec.elevators is None else list(spec.elevators)
        unknown = [x for x in targets if x not in ids]
        if unknown:
            raise ConfigError(f"random_events: unknown elevators {unknown} (have: {ids})")
        if spec.kind == "breakdown":
            if spec.probability_per_hour <= 0:
                continue
            mean_gap = 3600.0 / spec.probability_per_hour
            for car_id in targets:
                t = 0.0
                while True:
                    t += float(rng.exponential(mean_gap))
                    if t >= scenario.duration_s:
                        break
                    repair = max(60.0, spec.duration.sample(rng))
                    out.append((t, order, car_id, "down")); order += 1
                    out.append((t + repair, order, car_id, "up")); order += 1
                    t += repair
        else:  # out_of_service
            for car_id in targets:
                start = max(0.0, spec.start_s)
                if start >= horizon_s:
                    continue
                out.append((start, order, car_id, "down")); order += 1
                if spec.end_s < horizon_s:
                    out.append((spec.end_s, order, car_id, "up")); order += 1
    out.sort()
    return out

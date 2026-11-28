"""Raw KPIs of one simulation run. (Scores built from these come in phase 2.)

All waiting times are measured from the moment a passenger arrives at the hall, so time spent
typing on a keypad counts — that keeps up/down and keypad modes comparable.
"""

from __future__ import annotations

import numpy as np

from ..calls.modes import KEYPAD


def _r(x, nd=3):
    return None if x is None else round(float(x), nd)


def _dist(values) -> dict:
    if not values:
        return {"avg": None, "p50": None, "p95": None, "max": None}
    a = np.asarray(values, dtype=float)
    return {"avg": _r(a.mean()), "p50": _r(np.percentile(a, 50)), "p95": _r(np.percentile(a, 95)), "max": _r(a.max())}


def _wait(p):
    """Waiting time: from reaching the hall to boarding, plus the wait for the next elevator after a transfer."""
    return p.board_t - p.spawn_t + p.extra_wait


def compute_metrics(sim) -> dict:
    """People metrics exclude freight loads; freight has its own metrics (freight_*)."""
    ps = [p for p in sim.passengers if not p.is_freight]
    freight = [p for p in sim.passengers if p.is_freight]
    boarded = [p for p in ps if p.board_t is not None]
    served = [p for p in ps if p.arrive_t is not None]
    waits = [_wait(p) for p in boarded]
    ttds = [p.arrive_t - p.spawn_t for p in served]
    long_s = sim.scenario.long_wait_s

    loads = [x for c in sim.cars.values() for x in c.load_samples]
    keypad_ps = [p for p in ps if p.mode == KEYPAD]

    def group(key):
        out = {}
        for p in ps:
            out.setdefault(key(p), []).append(p)
        return {
            k: {
                "passengers": len(v),
                "served": sum(1 for p in v if p.arrive_t is not None),
                "wait_avg": _r(np.mean([_wait(p) for p in v if p.board_t is not None]))
                if any(p.board_t is not None for p in v) else None,
            }
            for k, v in sorted(out.items())
        }

    wait = _dist(waits)
    ttd = _dist(ttds)
    f_wait = _dist([_wait(p) for p in freight if p.board_t is not None])
    extra = {}
    if sim.building.transfer_floors:
        two_leg = [p for p in ps if p.final_destination is not None]
        extra.update(transfer_trips=len(two_leg), transfers=sum(p.transfers for p in ps),
                     transfer_ttd_avg=_r(np.mean([p.arrive_t - p.spawn_t for p in two_leg if p.arrive_t is not None]))
                     if any(p.arrive_t is not None for p in two_leg) else None)
    if freight or sim.scenario.freight is not None:
        extra.update(freight_trips=len(freight), freight_delivered=sum(1 for p in freight if p.arrive_t is not None),
                     freight_undelivered=sum(1 for p in freight if p.arrive_t is None),
                     freight_wait_avg=f_wait["avg"], freight_wait_p95=f_wait["p95"])
    return {
        "call_modes": dict(sim.call_modes),
        "passengers": len(ps),
        "served": len(served),
        "unserved_waiting": sum(1 for p in ps if p.board_t is None),
        "unserved_riding": sum(1 for p in ps if p.board_t is not None and p.arrive_t is None),
        "unserved": sum(1 for p in ps if p.arrive_t is None),
        "unroutable_trips": sim.unroutable,
        "wait_avg": wait["avg"], "wait_p50": wait["p50"], "wait_p95": wait["p95"], "wait_max": wait["max"],
        "ttd_avg": ttd["avg"], "ttd_p95": ttd["p95"], "ttd_max": ttd["max"],
        "long_wait_threshold_s": long_s,
        "long_wait_share": _r(sum(1 for w in waits if w > long_s) / len(waits), 4) if waits else None,
        "crowding_avg_load": _r(np.mean(loads), 4) if loads else None,
        "full_car_refusals": sim.stats["refusals"],
        "energy_distance_m": _r(sum(c.distance_m for c in sim.cars.values()), 1),
        "energy_starts": sum(c.starts for c in sim.cars.values()),
        "energy_m_per_passenger": _r(sum(c.distance_m for c in sim.cars.values()) / len(served), 2) if served else None,
        "empty_door_cycles": sum(c.empty_door_cycles for c in sim.cars.values()),
        "keypad_passengers": len(keypad_ps),
        "keypad_keys_pressed": sum(p.keys_pressed for p in keypad_ps),
        "keypad_cancels": sum(p.cancels for p in keypad_ps),
        "keypad_invalid_entries": sim.stats["invalid_entries"],
        "keypad_special_codes": sum(1 for p in keypad_ps if p.code),
        "keypad_reassignments": sum(p.reassignments for p in keypad_ps),
        "breakdowns": sum(c.breakdowns for c in sim.cars.values()),
        "evictions": sum(p.evictions for p in ps),
        "stranded": sim.stranded,
        "rejected_commands": sim.stats["rejected_commands"],
        "rejected_assignments": sim.stats["rejected_assignments"],
        **extra,
        "per_wing": group(lambda p: p.wing),
        "per_origin_floor": {str(k): v for k, v in group(lambda p: p.start_floor).items()},
        "per_trip_kind": group(lambda p: p.kind),
        "per_car": {
            c.id: {"carried": c.carried, "distance_m": _r(c.distance_m, 1), "starts": c.starts,
                   "avg_load": _r(np.mean(c.load_samples), 4) if c.load_samples else None}
            for c in sim.cars.values()
        },
    }

"""Car motion: accelerate, cruise at max speed, brake in time to stop exactly at the target."""

from __future__ import annotations

import math

ARRIVE_EPS_M = 1e-3


def stopping_distance(speed: float, accel: float) -> float:
    return speed * speed / (2.0 * accel)


def step(pos: float, speed: float, target: float, vmax: float, accel: float, dt: float):
    """Advance one tick. Returns (new_pos, new_speed, arrived). `speed` is a magnitude >= 0."""
    delta = target - pos
    dist = abs(delta)
    if dist <= ARRIVE_EPS_M:
        return target, 0.0, True
    direction = 1.0 if delta > 0 else -1.0
    v_allowed = math.sqrt(2.0 * accel * dist)          # fastest speed that can still stop in time
    v_new = max(0.0, min(vmax, speed + accel * dt, v_allowed))
    moved = 0.5 * (speed + v_new) * dt
    if moved >= dist - ARRIVE_EPS_M:
        return target, 0.0, True
    return pos + direction * moved, v_new, False

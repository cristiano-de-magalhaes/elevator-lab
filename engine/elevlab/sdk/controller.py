"""Base class for dispatch algorithms. Subclass it and override the hooks you need.

Every hook that returns commands returns ``{car_id: Command}`` or ``{car_id: [Command, ...]}``
(or None for "nothing to do").
"""

from __future__ import annotations


class Controller:
    name: str = "Unnamed algorithm"
    supports: frozenset | set = frozenset({"up_down", "keypad", "hybrid"})

    def setup(self, building, rng):
        """Called once before the run. `rng` is a seeded numpy Generator: use it, never `random`."""

    def on_tick(self, state):
        """Called every tick. Main place to dispatch cars. Return commands or None."""
        return None

    def assign(self, call, state) -> str:
        """Keypad mode: choose a car for a DestinationCall, right away. Return the car id."""
        cars = state.feasible_cars(call)
        return min(cars, key=lambda c: (abs(c.position - call.floor), c.id)).id

    def next_stop(self, car, state):
        """Which floor should this car go to next? Default: LOOK (car.look_next_stop())."""
        return car.look_next_stop()

    def resolve_code(self, code, call, state):
        """Python rule for a special keypad code (e.g. "*12").

        Return None to fall back to the building's YAML rules, or a dict like
        {"destination": 12, "priority": True}. Extra keys become the call's flags.
        """
        return None

    # Optional event hooks (may return commands too)
    def on_hall_call(self, call, state):
        return None

    def on_car_arrived(self, car, floor, state):
        return None

    def on_car_idle(self, car, state):
        return None

    def on_mode_changed(self, wing, mode, state):
        return None

    def on_breakdown(self, car, state):
        """A car went out of service (it lets everyone out at the next floor)."""
        return None

    def on_repair(self, car, state):
        return None

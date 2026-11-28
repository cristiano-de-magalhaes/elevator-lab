"""Read-only views of the simulation that algorithms receive.

Views read live engine data (no copying), so they're cheap to use every tick. Algorithms only see
what a real elevator controller could know: no future arrivals, no count of people behind a lit
up/down button.
"""

from __future__ import annotations

from typing import NamedTuple

from ..sim.car import DOORS_CLOSING, DOORS_OPEN, DOORS_OPENING, IDLE, MOVING


class HallCall(NamedTuple):
    """A lit up/down button."""
    wing: str
    floor: int
    direction: int            # +1 up, -1 down
    since: float              # when it was pressed
    assigned_cars: tuple      # ids of cars that have this floor as a stop (or are there, doors open)
    eligible_cars: tuple = () # cars whose zone can take someone behind this button
                              # (as if each elevator zone had its own button panel)


class DestinationCall(NamedTuple):
    """A destination typed on a keypad."""
    id: int
    wing: str
    floor: int
    destination: int
    direction: int
    since: float
    code: str | None          # special code typed, e.g. "*12"
    flags: dict               # from the special-code rule, e.g. {"priority": True}
    assigned_car: str | None
    freight: bool = False     # a freight load: only elevators with use freight/both, rides alone
    size: int = 1             # places it takes


class CodeContext(NamedTuple):
    wing: str
    floor: int


class CarView:
    __slots__ = ("_c",)

    def __init__(self, car):
        self._c = car

    id = property(lambda s: s._c.spec.id)
    wing = property(lambda s: s._c.spec.wing)
    spec = property(lambda s: s._c.spec, doc="Immutable ElevatorSpec (capacity, speeds, served floors…)")
    capacity = property(lambda s: s._c.spec.capacity)
    load = property(lambda s: s._c.load, doc="Places taken (a person = 1, freight = its size)")
    free_space = property(lambda s: 0 if s._c.has_freight else s._c.spec.capacity - s._c.load,
                          doc="Places free for people (0 while carrying freight, which rides alone)")
    use = property(lambda s: s._c.spec.use, doc="passengers | freight | both")
    has_freight = property(lambda s: s._c.has_freight)
    state = property(lambda s: s._c.state)
    position = property(lambda s: s._c.position_floors, doc="Exact position in floors (e.g. 7.35)")
    floor = property(lambda s: s._c.nearest_floor, doc="Floor it's at, or nearest floor while moving")
    speed_mps = property(lambda s: s._c.speed)
    direction = property(lambda s: s._c.travel_dir, doc="+1/-1 while moving, 0 otherwise")
    last_direction = property(lambda s: s._c.last_dir)
    announced_direction = property(lambda s: s._c.announced, doc="Direction shown at the last door opening")
    is_moving = property(lambda s: s._c.state == MOVING)
    doors_open = property(lambda s: s._c.state in (DOORS_OPENING, DOORS_OPEN))
    doors_closing = property(lambda s: s._c.state == DOORS_CLOSING)
    is_idle = property(lambda s: s._c.state == IDLE and not s._c.has_targets(), doc="Stopped, doors closed, nothing to do")
    stops = property(lambda s: tuple(s._c.stops()))
    cabin_stops = property(lambda s: tuple(sorted(s._c.cabin_stops)))
    assigned_stops = property(lambda s: tuple(sorted(s._c.assigned_stops)))
    keypad_stops = property(lambda s: tuple(sorted(s._c.keypad_stops)))
    target = property(lambda s: s._c.target, doc="Floor it's heading to right now (None if not moving)")
    in_service = property(lambda s: s._c.in_service)
    served_floors = property(lambda s: s._c.spec.served_floors)

    def serves(self, floor: int) -> bool:
        return self._c.spec.serves(floor)

    def can_stop_at(self, floor: int) -> bool:
        """True if it serves the floor and (when moving) can still brake in time for it."""
        return self._c.can_stop_at(floor)

    def look_next_stop(self):
        """The default stop-ordering rule (LOOK). Handy inside your own `next_stop`."""
        return self._c.look_next_stop()

    def __repr__(self):
        return f"<Car {self.id} {self.state} pos={self.position:.2f} load={self.load}/{self.capacity} stops={list(self.stops)}>"


class WingView:
    __slots__ = ("_sim", "_spec", "_cars")

    def __init__(self, sim, spec, cars):
        self._sim, self._spec, self._cars = sim, spec, cars

    id = property(lambda s: s._spec.id)
    spec = property(lambda s: s._spec)
    call_mode = property(lambda s: s._sim.call_modes[s._spec.id])
    keypad_floors = property(lambda s: s._spec.keypad_floors)
    elevators = property(lambda s: s._cars)

    def serves(self, floor: int) -> bool:
        return self._spec.serves(floor)


class State:
    """What the algorithm sees. Passed to every hook."""

    def __init__(self, sim):
        self._sim = sim
        self._cars = {cid: CarView(c) for cid, c in sim.cars.items()}
        self._car_list = tuple(self._cars.values())
        self._wings = {
            w.id: WingView(sim, w, tuple(self._cars[e.id] for e in w.elevators)) for w in sim.building.wings
        }

    @property
    def time(self) -> float:
        return self._sim.t

    @property
    def building(self):
        """Immutable Building config (floors, wings, specs, population)."""
        return self._sim.building

    @property
    def floors(self) -> tuple[int, ...]:
        return self._sim.building.floor_numbers

    @property
    def cars(self) -> tuple[CarView, ...]:
        return self._car_list

    @property
    def wings(self) -> tuple[WingView, ...]:
        return tuple(self._wings.values())

    def car(self, car_id: str) -> CarView:
        return self._cars[car_id]

    def wing(self, wing_id: str) -> WingView:
        return self._wings[wing_id]

    def call_mode(self, wing_id: str) -> str:
        return self._sim.call_modes[wing_id]

    def hall_calls(self, wing: str | None = None) -> list[HallCall]:
        sim = self._sim
        out = []
        for (w, f, d), since in sorted(sim.hall_calls.items(), key=lambda kv: (kv[1], kv[0])):
            if wing is not None and w != wing:
                continue
            assigned = tuple(
                c.id for c in self._wings[w].elevators
                if c._c.has_stop(f) or c._c.priority == f
                or (c._c.at_floor == f and c._c.state in (DOORS_OPENING, DOORS_OPEN))
            )
            out.append(HallCall(w, f, d, since, assigned, sim.eligible_cars_for_call(w, f, d)))
        return out

    def pending_hall_calls(self, wing: str | None = None) -> list[HallCall]:
        """Lit up/down buttons that no car is currently going to."""
        return [c for c in self.hall_calls(wing) if not c.assigned_cars]

    def destination_calls(self, wing: str | None = None) -> list[DestinationCall]:
        """Keypad passengers still waiting at their floor."""
        out = []
        for p in self._sim.waiting_keypad():
            if wing is None or p.wing == wing:
                out.append(self._sim.destination_call(p))
        return out

    def feasible_cars(self, call) -> list[CarView]:
        """Cars of the call's wing that serve both its floor and its destination and carry what it is
        (people, or freight for a freight call)."""
        dest = getattr(call, "destination", None)
        what = "freight" if getattr(call, "freight", False) else "people"
        return [
            c for c in self._wings[call.wing].elevators
            if c.in_service and c.serves(call.floor) and (dest is None or c.serves(dest))
            and (dest is None or c.spec.carries(what))
        ]

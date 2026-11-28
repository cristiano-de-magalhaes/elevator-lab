"""Runtime state of one elevator car (the spec is immutable, this changes every tick)."""

from __future__ import annotations

from ..util import sign
from . import physics

IDLE = "idle"
MOVING = "moving"
DOORS_OPENING = "doors_opening"
DOORS_OPEN = "doors_open"
DOORS_CLOSING = "doors_closing"
OUT_OF_SERVICE = "out_of_service"


class Car:
    def __init__(self, spec, floor_height_m: float):
        self.spec = spec
        self.h = floor_height_m
        self.state = IDLE
        self.at_floor: int | None = spec.start_floor   # None while moving
        self.pos = spec.start_floor * floor_height_m    # metres
        self.speed = 0.0
        self.target: int | None = None
        self.travel_dir = 0       # direction of motion while moving
        self.last_dir = 0         # direction of the last trip
        self.announced = 0        # direction shown to the hall when doors open
        self.passengers: list = []
        self.cabin_stops: set[int] = set()       # destinations of people inside
        self.assigned_stops: set[int] = set()    # stops added by the algorithm
        self.keypad_stops: set[int] = set()      # pickups of keypad passengers assigned to this car
        self.deferred_keypad_stops: set[int] = set()     # become active once the car leaves
        self.deferred_assigned_stops: set[int] = set()
        self.priority: int | None = None         # go_to / park target
        self.timer = 0.0
        self.transfer_acc = 0.0
        self.dwell = 0.0
        self.dir_decided = False
        self.dirty = True
        self.in_service = True
        self.down_count = 0           # overlapping breakdowns / maintenance windows
        self.out_pending = False      # broke down while moving: stop at the next floor
        self.breakdowns = 0
        # stats
        self.distance_m = 0.0
        self.starts = 0
        self.carried = 0
        self.load_samples: list[float] = []
        self.cycle_transfers = 0
        self.empty_door_cycles = 0    # doors opened and nobody got in or out (wasted stop)

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def load(self) -> int:
        """Places taken (a person = 1, a freight load = its size)."""
        return sum(p.size for p in self.passengers)

    @property
    def has_freight(self) -> bool:
        return any(p.kind == "freight" for p in self.passengers)

    def stops(self) -> list[int]:
        return sorted(self.cabin_stops | self.assigned_stops | self.keypad_stops)

    def has_stop(self, floor: int) -> bool:
        return floor in self.cabin_stops or floor in self.assigned_stops or floor in self.keypad_stops

    def has_targets(self) -> bool:
        return bool(self.cabin_stops or self.assigned_stops or self.keypad_stops) or self.priority is not None

    @property
    def position_floors(self) -> float:
        return self.pos / self.h

    @property
    def nearest_floor(self) -> int:
        return self.at_floor if self.at_floor is not None else int(round(self.pos / self.h))

    def can_stop_at(self, floor: int) -> bool:
        if not self.spec.serves(floor):
            return False
        if self.state != MOVING:
            return True
        ahead = (floor * self.h - self.pos) * self.travel_dir
        return ahead > 0 and ahead >= physics.stopping_distance(self.speed, self.spec.acceleration_mps2) - 1e-6

    def look_next_stop(self) -> int | None:
        """Default 'LOOK' rule: keep going in the current direction while there are stops ahead."""
        if self.priority is not None and self.can_stop_at(self.priority):
            return self.priority
        stops = self.stops()
        if not stops:
            return None
        if self.state == MOVING:
            ahead = [s for s in stops if self.can_stop_at(s)]
            return min(ahead, key=lambda s: abs(s * self.h - self.pos)) if ahead else None
        f = self.nearest_floor
        if f in stops:
            return f
        d = self.announced or self.last_dir
        if d:
            ahead = [s for s in stops if (s - f) * d > 0]
            if ahead:
                return min(ahead, key=lambda s: abs(s - f))
        return min(stops, key=lambda s: (abs(s - f), s))

    def start_moving(self, target: int):
        self.target = target
        self.state = MOVING
        self.travel_dir = sign(target * self.h - self.pos)
        self.at_floor = None
        self.starts += 1
        if self.passengers:
            self.load_samples.append(self.load / self.spec.capacity)
        self.activate_deferred()

    def has_deferred(self) -> bool:
        return bool(self.deferred_keypad_stops or self.deferred_assigned_stops)

    def activate_deferred(self):
        self.keypad_stops |= self.deferred_keypad_stops
        self.assigned_stops |= self.deferred_assigned_stops
        self.deferred_keypad_stops.clear()
        self.deferred_assigned_stops.clear()
        self.dirty = True

    def move(self, dt: float) -> bool:
        s = self.spec
        new_pos, new_speed, arrived = physics.step(
            self.pos, self.speed, self.target * self.h, s.speed_mps, s.acceleration_mps2, dt
        )
        self.distance_m += abs(new_pos - self.pos)
        self.pos, self.speed = new_pos, new_speed
        if arrived:
            self.at_floor = self.target
            self.pos = self.target * self.h
            self.last_dir = self.travel_dir
            self.travel_dir = 0
            self.target = None
            self.state = IDLE
        return arrived

"""The simulation loop.

Each tick (``scenario.tick_s``, default 0.25 s):
  1. new passengers arrive at the halls (from the pre-generated Monte Carlo trips)
  2. passengers who finished pressing/typing register their call
     (keypad calls are assigned to a car immediately via ``controller.assign``)
  3. ``controller.on_tick`` runs and its commands are applied
  4. every car advances its state machine:
     idle -> moving -> doors_opening -> doors_open (alight, then board) -> doors_closing -> idle

The engine enforces the rules (capacity, served floors, braking distance); algorithms can only
request things, and invalid requests are rejected and counted.
"""

from __future__ import annotations

import heapq
import math
import time
from dataclasses import dataclass, field, fields

import numpy as np

from .. import ENGINE_VERSION
from ..calls import keypad as kp
from ..calls.modes import CALL_MODES, KEYPAD, UP_DOWN, passenger_mode
from ..errors import ConfigError, ControllerError
from ..model.passenger import ARRIVING, DONE, RIDING, STRANDED, WAITING, Passenger
from ..sdk.commands import Command
from ..sdk.controller import Controller
from ..sdk.state import CodeContext, DestinationCall, HallCall, State
from ..traffic.generator import generate_trips
from ..traffic.wing_choice import WingChooser
from ..util import sign
from .car import DOORS_CLOSING, DOORS_OPEN, DOORS_OPENING, IDLE, MOVING, OUT_OF_SERVICE, Car
from .events import generate_service_events
from .recorder import Recorder

EPS = 1e-9


@dataclass
class RunResult:
    metrics: dict
    event_hash: str
    event_count: int
    seed: int
    engine_version: str
    building_name: str
    building_hash: str
    scenario_name: str
    scenario_hash: str
    algorithm_name: str
    algorithm_hash: str | None
    sim_time_s: float
    wall_time_s: float
    controller_time_s: float
    warnings: list = field(default_factory=list)
    replication: int = 0
    traffic_info: dict = field(default_factory=dict)
    recorder: Recorder | None = field(default=None, repr=False)

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self) if f.name != "recorder"}


class Simulator:
    def __init__(self, building, scenario, controller: Controller, *, seed: int | None = None,
                 replication: int = 0, profiles: dict | None = None,
                 keep_events: bool = False, algorithm_name: str | None = None,
                 algorithm_hash: str | None = None):
        self.building = building
        self.scenario = scenario
        self.ctrl = controller
        self.algorithm_name = algorithm_name or getattr(controller, "name", type(controller).__name__)
        self.algorithm_hash = algorithm_hash
        self.seed = scenario.seed if seed is None else int(seed)
        self.replication = int(replication)

        # Replication i of master seed S is always the same day, whatever the number of
        # replications. Independent streams: traffic, keypad, wing choice, algorithm, events, runtime.
        root = np.random.SeedSequence(self.seed, spawn_key=(self.replication,))
        # (a 7th stream, freight, was added in phase 7: spawn(7) leaves the first six unchanged)
        s_traffic, s_keypad, s_wing, s_algo, s_events, s_runtime, s_freight = root.spawn(7)
        self.trips, self.unroutable, self.traffic_info = generate_trips(
            building, scenario, s_traffic, s_keypad, s_wing, profiles, freight_seed=s_freight)
        self.algo_rng = np.random.Generator(np.random.PCG64(s_algo))
        self.runtime_rng = np.random.Generator(np.random.PCG64(s_runtime))
        self.service_events = generate_service_events(
            building, scenario, np.random.Generator(np.random.PCG64(s_events)), scenario.duration_s + scenario.drain_s)
        self.next_event = 0
        self.wing_chooser = WingChooser(building, scenario.traffic.wing_choice)
        self.group_leader: dict[int, int] = {}            # group id -> leader passenger id
        self.followers: dict[int, list[Passenger]] = {}   # leader id -> followers waiting for them
        self.stranded = 0
        self.max_fast_forward_tick: int | None = None      # live mode: never jump past this tick

        wing_ids = {w.id for w in building.wings}
        unknown = set(scenario.call_mode_override) - wing_ids
        if unknown:
            raise ConfigError(f"call_mode_override: unknown wings {sorted(unknown)}")
        self.call_modes = {w.id: scenario.call_mode_override.get(w.id, w.call_mode) for w in building.wings}

        self.dt = scenario.tick_s
        self.tick = 0
        self.cars: dict[str, Car] = {e.id: Car(e, building.floor_height_m) for e in building.elevators}
        self.wing_cars = {w.id: [self.cars[e.id] for e in w.elevators] for w in building.wings}
        self.passengers: list[Passenger] = []
        self.waiting: dict[tuple[str, int], list[Passenger]] = {}
        self.typing: list[tuple[float, int]] = []          # heap of (input done at, passenger id)
        self.hall_calls: dict[tuple[str, int, int], float] = {}
        self.riding = 0
        self.next_trip = 0
        self.rec = Recorder(keep_events)
        self.stats = {"rejected_commands": 0, "rejected_assignments": 0, "refusals": 0, "invalid_entries": 0}
        self.ctrl_time = 0.0

        self.warnings = list(building.warnings)
        if self.traffic_info.get("default_profile_floors"):
            fs = self.traffic_info["default_profile_floors"]
            self.warnings.append(f"floors {fs} have people but no profile: using 'office'")
        supports = set(getattr(controller, "supports", CALL_MODES))
        for wing, mode in self.call_modes.items():
            if mode not in supports:
                self.warnings.append(f"algorithm doesn't declare support for '{mode}' (wing {wing})")

        self.state = State(self)
        self._call("setup", building, self.algo_rng)

    # ------------------------------------------------------------------ public API
    @property
    def t(self) -> float:
        return self.tick * self.dt

    def finished(self) -> bool:
        """True once the window and drain time are over, or everyone has been delivered after the window."""
        sc = self.scenario
        if self.t >= sc.duration_s + sc.drain_s - EPS:
            return True
        return self.t >= sc.duration_s and self.next_trip >= len(self.trips) and self._everyone_done()

    def run(self) -> RunResult:
        wall0 = time.perf_counter()
        while not self.finished():
            self.step()
        return self.result(time.perf_counter() - wall0)

    def result(self, wall_time_s: float = 0.0) -> RunResult:
        return self._result(wall_time_s)

    def step(self):
        t = self.t
        self._service_events_due(t)
        self._spawn_due(t)
        self._finish_inputs(t)
        cmds = self._call("on_tick", self.state)
        self._apply(cmds)
        for car in self.cars.values():
            self._step_car(car, t)
        self.tick += 1
        if self.scenario.fast_forward and not cmds and self._quiescent():
            self._fast_forward()

    def set_call_mode(self, wing: str, mode: str):
        """Switch a wing's call mode mid-run (people already waiting keep their way of calling)."""
        if wing not in self.call_modes:
            raise ConfigError(f"unknown wing {wing!r}")
        if mode not in CALL_MODES:
            raise ConfigError(f"call mode must be one of {list(CALL_MODES)}")
        self.call_modes[wing] = mode
        self.rec.emit(self.t, "mode_changed", wing=wing, mode=mode)
        self._apply(self._call("on_mode_changed", wing, mode, self.state))

    # -------- live interventions (recorded as events, so a replay reproduces them exactly)
    def take_out_of_service(self, car_id: str):
        if car_id not in self.cars:
            raise ConfigError(f"unknown elevator {car_id!r}")
        self.rec.emit(self.t, "intervention", what="car_out", car=car_id)
        self._take_out_of_service(self.cars[car_id], self.t)

    def return_to_service(self, car_id: str):
        if car_id not in self.cars:
            raise ConfigError(f"unknown elevator {car_id!r}")
        self.rec.emit(self.t, "intervention", what="car_back", car=car_id)
        self._return_to_service(self.cars[car_id], self.t)

    def inject_crowd(self, n: int, origin: int, destination: int | None = None) -> int:
        """`n` people appear now at `origin` (destination: given, or random by floor population).
        Returns how many could be routed."""
        if not self.building.lowest <= origin <= self.building.highest:
            raise ConfigError(f"floor {origin} is outside the building")
        self.rec.emit(self.t, "intervention", what="crowd", n=int(n), origin=origin, dest=destination)
        rng = self.runtime_rng
        floors = [f for f in self.building.floor_numbers if f != origin and self.building.floors[f].population > 0]
        weights = np.array([self.building.floors[f].population for f in floors], dtype=float)
        from ..traffic.generator import Trip
        made = 0
        new = []
        for _ in range(int(n)):
            d = destination
            if d is None:
                if not floors:
                    break
                d = int(floors[int(rng.choice(len(floors), p=weights / weights.sum()))])
            wing = self.wing_chooser.choose(origin, d, rng)
            if wing is None or d == origin:
                self.unroutable += 1
                continue
            new.append(Trip(self.t, origin, d, wing, 1.0, False, "0", None, "crowd"))
            made += 1
        self.trips[self.next_trip:self.next_trip] = new      # they spawn on the next step
        return made

    def waiting_keypad(self) -> list[Passenger]:
        return [p for lst in self.waiting.values() for p in lst if p.mode == KEYPAD]

    def destination_call(self, p: Passenger) -> DestinationCall:
        return DestinationCall(p.id, p.wing, p.origin, p.destination, p.direction, p.call_t,
                               p.code, dict(p.flags), p.assigned_car, p.is_freight, p.size)

    # ------------------------------------------------------------------ controller plumbing
    def _call(self, hook: str, *args):
        fn = getattr(self.ctrl, hook)
        start = time.perf_counter()
        try:
            return fn(*args)
        except ControllerError:
            raise
        except Exception as e:
            raise ControllerError(
                f"{type(self.ctrl).__name__}.{hook}() failed at t={self.t:.2f}s: {type(e).__name__}: {e}"
            ) from e
        finally:
            self.ctrl_time += time.perf_counter() - start

    def _apply(self, cmds):
        if not cmds:
            return
        if not isinstance(cmds, dict):
            raise ControllerError(f"hooks must return {{car_id: Command}}, got {type(cmds).__name__}")
        for cid, value in cmds.items():
            car = self.cars.get(cid)
            for cmd in value if isinstance(value, (list, tuple)) else [value]:
                if not isinstance(cmd, Command):
                    raise ControllerError(f"expected Command for car {cid!r}, got {type(cmd).__name__}")
                if car is None:
                    self._reject(cid, cmd, "unknown car")
                else:
                    self._apply_one(car, cmd)

    def _apply_one(self, car: Car, cmd: Command):
        f = cmd.floor
        if not car.spec.serves(f):
            return self._reject(car.id, cmd, "floor not served")
        if not car.in_service:
            return self._reject(car.id, cmd, "out of service")
        serving_here = car.at_floor == f and car.state in (DOORS_OPENING, DOORS_OPEN)
        if cmd.kind in ("add_stop", "go_to"):
            if serving_here:
                return
            if car.state in (IDLE, DOORS_CLOSING) and car.at_floor == f and not self._could_board_here(car, f):
                # Reopening here now would help nobody (full, or everyone here goes the other way
                # than the car will show): keep the stop for when the car comes back.
                car.deferred_assigned_stops.add(f)
                car.dirty = True
                return
            car.assigned_stops.add(f)
            if cmd.kind == "go_to":
                car.priority = f
        elif cmd.kind == "remove_stop":
            if f not in car.assigned_stops:
                return self._reject(car.id, cmd, "not a stop added by the algorithm")
            car.assigned_stops.discard(f)
            if car.priority == f:
                car.priority = None
        elif cmd.kind == "park":
            if car.at_floor == f and car.state != MOVING:
                return
            car.priority = f
        else:
            return self._reject(car.id, cmd, "unknown command")
        car.dirty = True

    def _reject(self, car_id, cmd: Command, reason: str):
        self.stats["rejected_commands"] += 1
        self.rec.emit(self.t, "rejected", car=str(car_id), cmd=cmd.kind, floor=cmd.floor, reason=reason)

    def _choose_next(self, car: Car):
        nxt = self._call("next_stop", self.state.car(car.id), self.state)
        if nxt is None:
            return None
        try:
            nxt = int(nxt)
        except (TypeError, ValueError):
            raise ControllerError(f"next_stop must return a floor number or None, got {nxt!r}") from None
        if not car.spec.serves(nxt):
            self._reject(car.id, Command("next_stop", nxt), "floor not served")
            return car.look_next_stop()
        return nxt

    # ------------------------------------------------------------------ passengers
    def _typing_time(self, p: Passenger, keys) -> float:
        return len(keys) * self.scenario.keypad.key_press_s * p.key_factor

    def _spawn_due(self, t: float):
        trips = self.trips
        while self.next_trip < len(trips) and trips[self.next_trip].t <= t + EPS:
            trip = trips[self.next_trip]
            self.next_trip += 1
            wing = self.building.wing(trip.wing)
            mode = passenger_mode(self.call_modes[trip.wing], trip.origin, wing.keypad_floors)
            p = Passenger(id=len(self.passengers), spawn_t=trip.t, origin=trip.origin,
                          destination=trip.via[0] if trip.via else trip.destination,
                          wing=trip.wing, mode=mode, key_factor=trip.key_factor, kind=trip.kind,
                          start_floor=trip.origin, size=trip.size)
            extra = {}
            if trip.via:
                p.final_destination = trip.destination
                p.legs = list(zip(trip.via[1:] + (trip.destination,), trip.wings_after))
                extra["final"] = trip.destination
            if trip.kind == "freight":
                extra.update(freight=True, size=trip.size)
            self.passengers.append(p)
            self.rec.emit(trip.t, "spawn", p=p.id, origin=p.origin, dest=p.destination, wing=p.wing, mode=mode, **extra)
            if trip.group >= 0 and trip.leader:
                self.group_leader[trip.group] = p.id
            leader_id = self.group_leader.get(trip.group) if trip.follows else None
            if leader_id is not None and self.passengers[leader_id].state == ARRIVING:
                p.leader_id = leader_id                       # the leader types/presses for them
                self.followers.setdefault(leader_id, []).append(p)
                continue
            if mode == KEYPAD:
                entry = (kp.keys_for_code(trip.special_code, trip.destination) if trip.special_code
                         else kp.keys_for_floor(p.destination))
                p.keys = ([trip.typo_key, kp.CANCEL] if trip.typo else []) + entry + [kp.CONFIRM]
                due = trip.t + self._typing_time(p, p.keys)
            else:
                due = trip.t + self.scenario.traffic.button_press_s
            heapq.heappush(self.typing, (due, p.id))

    def _finish_inputs(self, t: float):
        while self.typing and self.typing[0][0] <= t + EPS:
            _, pid = heapq.heappop(self.typing)
            p = self.passengers[pid]
            if p.mode == KEYPAD:
                self._register_keypad(p, t)
            else:
                self._register_updown(p, t)

    def _release_followers(self, leader: Passenger, t: float):
        for q in self.followers.pop(leader.id, ()):
            if q.state != ARRIVING:
                continue
            q.wing, q.mode = leader.wing, leader.mode     # they walk with the leader
            q.call_t, q.state = t, WAITING
            if q.mode == KEYPAD:
                q.assigned_car, q.code, q.flags = leader.assigned_car, leader.code, dict(leader.flags)
                self.rec.emit(t, "assign", p=q.id, car=q.assigned_car, code=q.code)
            self.waiting.setdefault((q.wing, q.origin), []).append(q)

    def _wing_works(self, wing: str, o: int, d: int, what: str = "people") -> bool:
        return any(c.in_service and c.spec.carries(what) and c.spec.serves(o) and c.spec.serves(d)
                   for c in self.wing_cars[wing])

    def _ensure_working_wing(self, p: Passenger, t: float) -> bool:
        """If no car of p's wing can take them right now (breakdown), walk to a wing that can.
        Returns False when p must type/press again at the new wing first."""
        if self._wing_works(p.wing, p.origin, p.destination, p.what):
            return True
        options = [w.id for w in self.building.wings if self._wing_works(w.id, p.origin, p.destination, p.what)]
        if not options:
            return True                         # nothing works: wait here for a repair
        p.wing = options[int(self.runtime_rng.integers(len(options)))]
        self.rec.emit(t, "changed_wing", p=p.id, wing=p.wing)
        mode = passenger_mode(self.call_modes[p.wing], p.origin, self.building.wing(p.wing).keypad_floors)
        p.mode = mode
        if mode == KEYPAD:
            p.keys = kp.keys_for_floor(p.destination) + [kp.CONFIRM]
            heapq.heappush(self.typing, (t + self._typing_time(p, p.keys), p.id))
        else:
            heapq.heappush(self.typing, (t + self.scenario.traffic.button_press_s, p.id))
        return False

    def _register_updown(self, p: Passenger, t: float):
        if not self._ensure_working_wing(p, t):
            return
        if p.call_t is None:
            p.call_t = t
        p.state = WAITING
        self.waiting.setdefault((p.wing, p.origin), []).append(p)
        self._release_followers(p, t)
        key = (p.wing, p.origin, p.direction)
        if key in self.hall_calls:
            return
        # A car standing here with open doors going this way: just walk in, no button needed.
        for c in self.wing_cars[p.wing]:
            if c.at_floor == p.origin and c.state in (DOORS_OPENING, DOORS_OPEN) and c.dir_decided \
                    and c.announced == p.direction:
                return
        self._light(key, t)

    def _light(self, key, t: float):
        self.hall_calls[key] = t
        self.rec.emit(t, "hall_call", wing=key[0], floor=key[1], dir=key[2])
        call = HallCall(key[0], key[1], key[2], t, (), self.eligible_cars_for_call(*key))
        self._apply(self._call("on_hall_call", call, self.state))

    def _register_keypad(self, p: Passenger, t: float):
        if not self._ensure_working_wing(p, t):
            return
        wing = self.building.wing(p.wing)
        entry = kp.parse_keys(p.keys, wing.keypad.keys)
        p.keys_pressed += entry.keys_pressed
        p.cancels += entry.cancels
        dest, flags, code = None, {}, None
        if entry.kind == "floor":
            dest = entry.floor
        elif entry.kind == "code":
            code = entry.code
            rule = self._call("resolve_code", code, CodeContext(p.wing, p.origin), self.state)
            if rule is None:
                rule = wing.keypad.resolve(code)
            if rule is not None:
                if not isinstance(rule, dict):
                    raise ControllerError(f"resolve_code must return a dict or None, got {type(rule).__name__}")
                rule = dict(rule)
                dest = rule.pop("destination", None)
                flags = rule
        try:
            dest = None if dest is None else int(dest)
        except (TypeError, ValueError):
            dest = None
        if dest is None or dest != p.destination or not wing.connects(p.origin, dest, p.what):
            p.invalid_entries += 1
            self.stats["invalid_entries"] += 1
            self.rec.emit(t, "invalid_entry", p=p.id, entry=entry.kind, code=code)
            p.keys = kp.keys_for_floor(p.destination) + [kp.CONFIRM]   # retype the plain floor
            heapq.heappush(self.typing, (t + self._typing_time(p, p.keys), p.id))
            return
        p.code, p.flags = code, flags
        if p.call_t is None:
            p.call_t = t
        p.state = WAITING
        self._assign(p, t)
        self.waiting.setdefault((p.wing, p.origin), []).append(p)
        self._release_followers(p, t)

    def _assign(self, p: Passenger, t: float):
        feasible = [c for c in self.wing_cars[p.wing]
                    if c.in_service and c.spec.carries(p.what) and c.spec.serves(p.origin) and c.spec.serves(p.destination)]
        if not feasible:                    # every suitable car is out of service: wait for a repair
            p.assigned_car = None
            self.rec.emit(t, "unassigned", p=p.id, wing=p.wing)
            return
        cid = self._call("assign", self.destination_call(p), self.state)
        car = self.cars.get(cid) if isinstance(cid, str) else None
        if car not in feasible:
            self.stats["rejected_assignments"] += 1
            self.rec.emit(t, "rejected", car=str(cid), cmd="assign", floor=p.origin, reason="car can't take this call")
            car = min(feasible, key=lambda c: (abs(c.position_floors - p.origin), c.id))
        p.assigned_car = car.id
        if not (car.at_floor == p.origin and car.state in (DOORS_OPENING, DOORS_OPEN)):
            car.keypad_stops.add(p.origin)
            car.dirty = True
        self.rec.emit(t, "assign", p=p.id, car=car.id, code=p.code)

    def _could_board_here(self, car: Car, f: int) -> bool:
        """Would reopening at f (the floor the car is standing at) let anyone board?"""
        if car.load >= car.spec.capacity or car.has_freight:
            return False
        if car.passengers:
            dirs = [sign(p.destination - f) for p in car.passengers]
            d = car.announced if car.announced in dirs else (car.last_dir if car.last_dir in dirs else dirs[0])
        else:
            d = self._decide_direction(car, f)
        return d != 0 and any(
            p.direction == d and self._matches_car(car, p) and self._fits(car, p)
            for p in self.waiting.get((car.spec.wing, f), ())
        )

    def eligible_cars_for_call(self, wing: str, floor: int, direction: int) -> tuple:
        """Cars that could take at least one person behind this up/down button (zone-aware)."""
        dests = {(p.destination, p.what) for p in self.waiting.get((wing, floor), ())
                 if p.mode == UP_DOWN and p.direction == direction}
        return tuple(c.id for c in self.wing_cars[wing]
                     if c.in_service and c.spec.serves(floor) and any(c.spec.carries(w) and c.spec.serves(d) for d, w in dests))

    def _matches_car(self, car: Car, p: Passenger) -> bool:
        """This car is one p would take (ignoring direction and room)."""
        if p.mode == KEYPAD:
            return p.assigned_car == car.id
        return car.spec.carries(p.what) and car.spec.serves(p.destination)

    def _fits(self, car: Car, p: Passenger) -> bool:
        """Room for p now? Freight rides alone; nobody joins a car carrying freight."""
        if p.is_freight:
            return not car.passengers
        return not car.has_freight and car.load + p.size <= car.spec.capacity

    def _eligible(self, car: Car, p: Passenger) -> bool:
        """Would board this car going this way if there were room."""
        return p.direction == car.announced and self._matches_car(car, p)

    # ------------------------------------------------------------------ cars
    def _step_car(self, car: Car, t: float):
        s = car.state
        if s == IDLE:
            if not car.has_targets() and car.has_deferred():
                car.activate_deferred()
                f = car.at_floor
                if f in car.assigned_stops and not car.keypad_stops and not self._could_board_here(car, f):
                    car.assigned_stops.discard(f)   # nothing left to do here: drop the useless stop
                    self._reject(car.id, Command.add_stop(f), "nobody can board here")
            if not car.has_targets():
                return
            f = car.at_floor
            if car.has_stop(f):
                self._open_doors(car, t)
                return
            nxt = self._choose_next(car)
            car.dirty = False
            if nxt is None:
                return
            if nxt == f:
                if car.priority == f:
                    car.priority = None
                return
            car.start_moving(nxt)
            self.rec.emit(t, "depart", car=car.id, floor=f, to=nxt, load=len(car.passengers))
        elif s == MOVING:
            if car.out_pending:
                if car.move(self.dt):
                    self._stop_broken_car(car, t)
                return
            if car.dirty:
                car.dirty = False
                nxt = self._choose_next(car)
                if nxt is not None and nxt != car.target and car.can_stop_at(nxt):
                    car.target = nxt
            if car.move(self.dt):
                f = car.at_floor
                if car.priority == f:
                    car.priority = None
                if car.has_stop(f):
                    self._open_doors(car, t)
                else:
                    self.rec.emit(t, "stop", car=car.id, floor=f)
                    if not car.has_targets():
                        self._apply(self._call("on_car_idle", self.state.car(car.id), self.state))
        elif s == DOORS_OPENING:
            car.timer -= self.dt
            if car.timer <= EPS:
                car.state = DOORS_OPEN
                car.transfer_acc = 0.0
                car.dwell = 0.0
                car.dir_decided = False
        elif s == DOORS_OPEN:
            self._doors_open_step(car, t)
        elif s == DOORS_CLOSING:
            car.timer -= self.dt
            if car.timer <= EPS:
                self._doors_closed(car, t)

    def _open_doors(self, car: Car, t: float):
        f = car.at_floor
        car.cabin_stops.discard(f)
        car.assigned_stops.discard(f)
        car.keypad_stops.discard(f)
        if car.priority == f:
            car.priority = None
        car.state = DOORS_OPENING
        car.timer = car.spec.door_open_s
        car.cycle_transfers = 0
        self.rec.emit(t, "doors_open", car=car.id, floor=f)
        self._apply(self._call("on_car_arrived", self.state.car(car.id), f, self.state))

    def _decide_direction(self, car: Car, f: int) -> int:
        """Collective-control rule for the direction shown when the doors open:
        1. people inside decide;  2. keep going if there are stops further on;
        3. otherwise take the direction of who's waiting here;  4. else towards the nearest stop."""
        last = car.last_dir
        onboard = [sign(p.destination - f) for p in car.passengers]
        if onboard:
            return last if last in onboard else onboard[0]
        others = [s for s in car.stops() if s != f]
        if car.priority is not None and car.priority != f:
            others.append(car.priority)
        if last and any(sign(s - f) == last for s in others):
            return last
        cands = [p.direction for p in self.waiting.get((car.spec.wing, f), ())
                 if self._matches_car(car, p)]
        if cands:
            return last if last != 0 and last in cands else cands[0]
        if others:
            return sign(min(others, key=lambda s: (abs(s - f), s)) - f)
        return 0

    def _next_transfer(self, car: Car, t: float):
        f = car.at_floor
        for p in car.passengers:
            if p.destination == f:
                return ("alight", p)
        if not car.dir_decided:
            car.announced = self._decide_direction(car, f)
            car.dir_decided = True
            if car.announced:
                key = (car.spec.wing, f, car.announced)
                if key in self.hall_calls:
                    del self.hall_calls[key]
                    self.rec.emit(t, "hall_call_answered", wing=key[0], floor=f, dir=key[2], car=car.id)
        if car.announced == 0 or car.load >= car.spec.capacity or car.has_freight:
            return None
        for p in self.waiting.get((car.spec.wing, f), ()):
            if self._eligible(car, p) and self._fits(car, p):
                return ("board", p)
        return None

    def _doors_open_step(self, car: Car, t: float):
        action = self._next_transfer(car, t)
        if action is None:
            car.transfer_acc = 0.0
            car.dwell += self.dt
            if car.dwell >= car.spec.min_dwell_s - EPS:
                car.state = DOORS_CLOSING
                car.timer = car.spec.door_close_s
                self.rec.emit(t, "doors_closing", car=car.id, floor=car.at_floor)
            return
        car.dwell = 0.0
        car.transfer_acc += self.dt
        while action is not None and car.transfer_acc >= self._transfer_s(car, action[1]) - EPS:
            car.transfer_acc -= self._transfer_s(car, action[1])
            car.cycle_transfers += 1
            kind, p = action
            if kind == "alight":
                self._alight(car, p, t)
            else:
                self._board(car, p, t)
            action = self._next_transfer(car, t)

    def _transfer_s(self, car: Car, p: Passenger) -> float:
        return car.spec.freight_load_s if p.is_freight else car.spec.boarding_s_per_person

    def _board(self, car: Car, p: Passenger, t: float):
        lst = self.waiting[(p.wing, p.origin)]
        lst.remove(p)
        car.passengers.append(p)
        if p.board_t is None:              # waiting time = until the FIRST boarding…
            p.board_t = t
        elif p.leg_start is not None:      # …plus the wait for the next elevator after a transfer
            p.extra_wait += t - p.leg_start
            p.leg_start = None
        p.car, p.state = car.id, RIDING
        car.cabin_stops.add(p.destination)
        car.dirty = True
        car.carried += 1
        self.riding += 1
        self.rec.emit(t, "board", p=p.id, car=car.id, floor=p.origin, load=len(car.passengers))
        if p.mode == UP_DOWN:
            key = (p.wing, p.origin, p.direction)
            if key in self.hall_calls and not any(q.mode == UP_DOWN and q.direction == p.direction for q in lst):
                del self.hall_calls[key]

    def _alight(self, car: Car, p: Passenger, t: float):
        car.passengers.remove(p)
        self.riding -= 1
        self.rec.emit(t, "alight", p=p.id, car=car.id, floor=p.destination)
        if p.legs:
            self._change_elevators(p, t)
            return
        p.arrive_t, p.state = t, DONE

    def _change_elevators(self, p: Passenger, t: float):
        """Sky lobby: walk to the second elevator's hall and call it."""
        p.transfers += 1
        nxt, wing = p.legs.pop(0)
        p.origin, p.destination = p.destination, nxt
        p.car, p.assigned_car, p.state = None, None, ARRIVING
        if wing is not None:
            p.wing = wing
        p.mode = passenger_mode(self.call_modes[p.wing], p.origin, self.building.wing(p.wing).keypad_floors)
        arrive = t + self.building.transfer_walk_s
        p.leg_start = arrive
        self.rec.emit(t, "transfer", p=p.id, floor=p.origin, wing=p.wing)
        if p.mode == KEYPAD:
            p.keys = kp.keys_for_floor(p.destination) + [kp.CONFIRM]
            due = arrive + self._typing_time(p, p.keys)
        else:
            due = arrive + self.scenario.traffic.button_press_s
        heapq.heappush(self.typing, (due, p.id))

    def _doors_closed(self, car: Car, t: float):
        f = car.at_floor
        lst = self.waiting.get((car.spec.wing, f), [])
        for p in list(lst):
            if self._eligible(car, p):            # matched this car but it was full
                p.refusals += 1
                self.stats["refusals"] += 1
                self.rec.emit(t, "refused", p=p.id, car=car.id, floor=f)
                if p.mode == KEYPAD:              # retype the destination -> new assignment
                    lst.remove(p)
                    p.assigned_car = None
                    p.reassignments += 1
                    p.state = ARRIVING
                    p.keys = kp.keys_for_floor(p.destination) + [kp.CONFIRM]
                    heapq.heappush(self.typing, (t + self._typing_time(p, p.keys), p.id))
            elif p.mode == KEYPAD and p.assigned_car == car.id:
                car.deferred_keypad_stops.add(f)  # wrong direction now: come back after leaving
        car.state = IDLE
        car.dirty = True
        if car.cycle_transfers == 0:
            car.empty_door_cycles += 1
        self.rec.emit(t, "doors_closed", car=car.id, floor=f, load=len(car.passengers))
        for p in lst:                              # people still here press the button again
            if p.mode == UP_DOWN:
                key = (p.wing, f, p.direction)
                if key not in self.hall_calls:
                    self._light(key, t)
        if not car.has_targets() and not car.has_deferred():
            self._apply(self._call("on_car_idle", self.state.car(car.id), self.state))

    # ------------------------------------------------------------------ breakdowns
    def _service_events_due(self, t: float):
        ev = self.service_events
        while self.next_event < len(ev) and ev[self.next_event][0] <= t + EPS:
            _, _, car_id, kind = ev[self.next_event]
            self.next_event += 1
            car = self.cars[car_id]
            if kind == "down":
                self._take_out_of_service(car, t)
            else:
                self._return_to_service(car, t)

    def _take_out_of_service(self, car: Car, t: float):
        car.down_count += 1
        if car.down_count > 1:
            return
        car.in_service = False
        car.breakdowns += 1
        car.assigned_stops.clear()
        car.deferred_assigned_stops.clear()
        car.keypad_stops.clear()
        car.deferred_keypad_stops.clear()
        car.priority = None
        self.rec.emit(t, "out_of_service", car=car.id)
        # keypad passengers waiting for this car get another one (or wait for a repair)
        for p in self.waiting_keypad():
            if p.assigned_car == car.id:
                p.reassignments += 1
                self._assign(p, t)
        if car.state == MOVING:
            ahead = [f for f in car.spec.served_floors if car.can_stop_at(f)]
            if ahead:
                car.target = min(ahead, key=lambda f: abs(f * car.h - car.pos))
            car.out_pending = True          # stop at the next floor, then let everyone out
        else:
            self._stop_broken_car(car, t)
        self._apply(self._call("on_breakdown", self.state.car(car.id), self.state))

    def _stop_broken_car(self, car: Car, t: float):
        f = car.at_floor
        car.out_pending = False
        car.state = OUT_OF_SERVICE
        for p in list(car.passengers):
            car.passengers.remove(p)
            self.riding -= 1
            if p.destination == f:
                if p.legs:
                    self.rec.emit(t, "alight", p=p.id, car=car.id, floor=f)
                    self._change_elevators(p, t)
                    continue
                p.arrive_t, p.state = t, DONE
                self.rec.emit(t, "alight", p=p.id, car=car.id, floor=f)
                continue
            p.evictions += 1
            p.car = None
            self.rec.emit(t, "evicted", p=p.id, car=car.id, floor=f)
            self._restart_trip(p, f, t)
        car.cabin_stops.clear()

    def _restart_trip(self, p: Passenger, floor: int, t: float):
        """Passenger left a broken car at `floor`: walk to a wing that can take them and call again."""
        p.origin = floor
        if not self._wing_works(p.wing, floor, p.destination, p.what):
            working = [w.id for w in self.building.wings if self._wing_works(w.id, floor, p.destination, p.what)]
            wing = self.wing_chooser.choose(floor, p.destination, self.runtime_rng, p.what)
            if working and wing not in working:
                wing = working[int(self.runtime_rng.integers(len(working)))]
            if wing is None:
                p.state = STRANDED
                self.stranded += 1
                self.rec.emit(t, "stranded", p=p.id, floor=floor)
                return
            p.wing = wing
        p.mode = passenger_mode(self.call_modes[p.wing], floor, self.building.wing(p.wing).keypad_floors)
        p.state, p.assigned_car = ARRIVING, None
        if p.mode == KEYPAD:
            p.keys = kp.keys_for_floor(p.destination) + [kp.CONFIRM]
            due = t + self._typing_time(p, p.keys)
        else:
            due = t + self.scenario.traffic.button_press_s
        heapq.heappush(self.typing, (due, p.id))

    def _return_to_service(self, car: Car, t: float):
        car.down_count = max(0, car.down_count - 1)
        if car.down_count > 0 or car.in_service:
            return
        car.in_service = True
        car.out_pending = False               # repaired before reaching the floor: carry on
        if car.state == OUT_OF_SERVICE:
            car.state = IDLE
        car.dirty = True
        self.rec.emit(t, "back_in_service", car=car.id)
        for p in self.waiting_keypad():
            if p.assigned_car is None and p.wing == car.spec.wing:
                self._assign(p, t)
        self._apply(self._call("on_repair", self.state.car(car.id), self.state))

    # ------------------------------------------------------------------ bookkeeping
    def _everyone_done(self) -> bool:
        return not self.typing and self.riding == 0 and not any(self.waiting.values())

    def _quiescent(self) -> bool:
        if not self._everyone_done():
            return False
        return all(c.state in (IDLE, OUT_OF_SERVICE) and not c.has_targets() and not c.has_deferred()
                   for c in self.cars.values())

    def _fast_forward(self):
        target = self.trips[self.next_trip].t if self.next_trip < len(self.trips) else self.scenario.duration_s
        if self.next_event < len(self.service_events):
            target = min(target, self.service_events[self.next_event][0])
        tick = math.ceil(target / self.dt - EPS)
        if self.max_fast_forward_tick is not None:
            tick = min(tick, self.max_fast_forward_tick)
        if tick > self.tick:
            self.tick = tick

    def _result(self, wall: float) -> RunResult:
        from ..scoring.metrics import compute_metrics
        return RunResult(
            metrics=compute_metrics(self),
            event_hash=self.rec.digest,
            event_count=self.rec.count,
            seed=self.seed,
            engine_version=ENGINE_VERSION,
            building_name=self.building.name,
            building_hash=self.building.config_hash,
            scenario_name=self.scenario.name,
            scenario_hash=self.scenario.config_hash,
            algorithm_name=self.algorithm_name,
            algorithm_hash=self.algorithm_hash,
            sim_time_s=self.t,
            wall_time_s=wall,
            controller_time_s=self.ctrl_time,
            warnings=self.warnings,
            replication=self.replication,
            traffic_info=self.traffic_info,
            recorder=self.rec,
        )


def run_simulation(building, scenario, algorithm, *, seed: int | None = None, replication: int = 0,
                   profiles: dict | None = None, keep_events: bool = False) -> RunResult:
    """`algorithm` is a Controller instance or a LoadedAlgorithm (from elevlab.sdk.loader)."""
    from ..sdk.loader import LoadedAlgorithm
    kw = dict(seed=seed, replication=replication, profiles=profiles, keep_events=keep_events)
    if isinstance(algorithm, LoadedAlgorithm):
        sim = Simulator(building, scenario, algorithm.controller, algorithm_name=algorithm.name,
                        algorithm_hash=algorithm.code_hash, **kw)
    else:
        sim = Simulator(building, scenario, algorithm, **kw)
    return sim.run()

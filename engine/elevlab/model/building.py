"""Building configuration: floors, wings, elevators, call modes, keypads, population."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..calls.keypad import STANDARD_KEYS, KeypadLayout, keypad_from_dict, MINUS
from ..calls.modes import CALL_MODES, HYBRID, KEYPAD, UP_DOWN
from ..errors import ConfigError
from ..population.occupancy import FloorInfo, expand_floor_groups
from ..util import load_yaml_file, stable_hash
from .floors import format_floor_set, parse_floor_set

ELEVATOR_DEFAULTS = {
    "capacity": 13,
    "speed_mps": 2.5,
    "acceleration_mps2": 1.0,
    "door_open_s": 2.0,
    "door_close_s": 2.0,
    "boarding_s_per_person": 1.2,
    "min_dwell_s": 1.0,
}
ELEVATOR_FIELDS = set(ELEVATOR_DEFAULTS) | {"id", "served_floors", "start_floor", "use", "freight_load_s"}
WING_FIELDS = {"id", "call_mode", "keypad", "keypad_floors", "elevators"}
BUILDING_FIELDS = {
    "name", "floors", "floor_height_m", "normal_capacity", "lobby_floors",
    "wings", "floor_groups", "defaults", "keypads", "profiles", "description",
    "restricted_floors", "transfer_floors", "transfer_walk_s",
}
# What an elevator carries. Freight (carts, deliveries) always rides alone, never with people.
USES = ("passengers", "freight", "both")
PEOPLE, FREIGHT = "people", "freight"           # what a trip moves


@dataclass(frozen=True)
class ElevatorSpec:
    id: str
    wing: str
    capacity: int
    speed_mps: float
    acceleration_mps2: float
    door_open_s: float
    door_close_s: float
    boarding_s_per_person: float
    min_dwell_s: float
    start_floor: int
    served_floors: tuple[int, ...]           # effective: restricted floors it may not stop at are removed
    served_set: frozenset = field(repr=False, compare=False, default=frozenset())
    use: str = "passengers"                  # passengers | freight | both
    freight_load_s: float = 20.0             # time to roll one freight load in or out

    def serves(self, floor: int) -> bool:
        return floor in self.served_set

    def carries(self, what: str) -> bool:
        """`what`: "people" or "freight"."""
        return self.use == "both" or (self.use == "freight") == (what == FREIGHT)


@dataclass(frozen=True)
class WingSpec:
    id: str
    call_mode: str
    keypad: KeypadLayout
    keypad_floors: tuple[int, ...]
    elevators: tuple[ElevatorSpec, ...]

    def serves(self, floor: int) -> bool:
        return any(e.serves(floor) for e in self.elevators)

    def connects(self, origin: int, destination: int, what: str = PEOPLE) -> bool:
        return any(e.carries(what) and e.serves(origin) and e.serves(destination) for e in self.elevators)


@dataclass(frozen=True)
class RestrictedZone:
    """Floors only some people may go to (badge readers), optionally only by some elevators."""
    floors: frozenset
    access: frozenset                        # home floors whose people may go there
    elevators: tuple[str, ...] | None        # None = every elevator serving them
    visitors: bool                           # may visitors come to these floors?


@dataclass(frozen=True)
class Building:
    name: str
    lowest: int
    highest: int
    floor_height_m: float
    normal_capacity: int
    lobby_floors: tuple[int, ...]
    wings: tuple[WingSpec, ...]
    floors: dict          # floor number -> FloorInfo
    warnings: tuple[str, ...]
    config_hash: str
    inline_profiles: dict = field(default_factory=dict, compare=False, repr=False)
    source: dict = field(default_factory=dict, compare=False, repr=False)
    restricted: tuple = ()                   # RestrictedZone, ...
    transfer_floors: tuple[int, ...] = ()    # sky lobbies: where people may change elevators
    transfer_walk_s: float = 20.0
    _routes: dict = field(default_factory=dict, compare=False, repr=False)

    def connects(self, origin: int, destination: int, what: str = PEOPLE) -> bool:
        return any(w.connects(origin, destination, what) for w in self.wings)

    def route(self, origin: int, destination: int, what: str = PEOPLE):
        """None (no way), () for a direct trip, or the transfer floors to change elevators at, in
        order: fewest changes first, then the shortest total ride, then the lowest floors."""
        key = (origin, destination, what)
        if key not in self._routes:
            self._routes[key] = self._find_route(origin, destination, what)
        return self._routes[key]

    def _find_route(self, o, d, what):
        if o == d:
            return None
        if self.connects(o, d, what):
            return ()
        hubs = [t for t in self.transfer_floors if t not in (o, d)]
        paths = [(o,)]
        for _ in range(len(hubs) + 1):                 # breadth first: one more change per round
            done, nxt = [], []
            for path in paths:
                here = path[-1]
                if len(path) > 1 and self.connects(here, d, what):
                    done.append(path)
                    continue
                nxt += [path + (t,) for t in hubs if t not in path and self.connects(here, t, what)]
            if done:
                best = min(done, key=lambda p: (sum(abs(a - b) for a, b in zip(p + (d,), (p + (d,))[1:])), p[1:]))
                return best[1:]
            paths = nxt
            if not paths:
                return None
        return None

    def may_visit(self, floor: int, home: int | None) -> bool:
        """Can someone whose home floor is `home` go to `floor`? (home None = a visitor)"""
        for z in self.restricted:
            if floor in z.floors:
                return z.visitors if home is None else (home in z.access or home in z.floors)
        return True

    @property
    def floor_numbers(self) -> tuple[int, ...]:
        return tuple(range(self.lowest, self.highest + 1))

    @property
    def elevators(self) -> tuple[ElevatorSpec, ...]:
        return tuple(e for w in self.wings for e in w.elevators)

    def wing(self, wing_id: str) -> WingSpec:
        for w in self.wings:
            if w.id == wing_id:
                return w
        raise KeyError(wing_id)

    def elevator(self, elevator_id: str) -> ElevatorSpec:
        for e in self.elevators:
            if e.id == elevator_id:
                return e
        raise KeyError(elevator_id)

    @property
    def total_population(self) -> int:
        return sum(f.population for f in self.floors.values())


def _number(value, ctx: str, *, integer=False, minimum=None, strict_min=False):
    try:
        num = int(value) if integer else float(value)
        if integer and float(value) != int(value):
            raise ValueError
    except (TypeError, ValueError):
        raise ConfigError(f"{ctx}: expected {'a whole number' if integer else 'a number'}, got {value!r}") from None
    if minimum is not None and (num <= minimum if strict_min else num < minimum):
        raise ConfigError(f"{ctx}: must be {'>' if strict_min else '>='} {minimum}, got {value!r}")
    return num


def _check_keys(data: dict, allowed: set, ctx: str):
    unknown = set(data) - allowed
    if unknown:
        raise ConfigError(f"{ctx}: unknown settings {sorted(unknown)} (allowed: {sorted(allowed)})")


def building_from_dict(data: dict) -> Building:
    if not isinstance(data, dict):
        raise ConfigError("building: expected a mapping")
    _check_keys(data, BUILDING_FIELDS, "building")
    name = str(data.get("name", "Unnamed building"))

    floors = data.get("floors")
    if isinstance(floors, dict):
        _check_keys(floors, {"lowest", "highest"}, "floors")
        lowest = _number(floors.get("lowest", 0), "floors.lowest", integer=True)
        highest = _number(floors.get("highest"), "floors.highest", integer=True)
    elif floors is not None:
        count = _number(floors, "floors", integer=True, minimum=2)
        lowest, highest = 0, count - 1
    else:
        raise ConfigError("building: 'floors' is required, e.g. floors: { lowest: -2, highest: 29 }")
    if highest <= lowest:
        raise ConfigError("floors: 'highest' must be above 'lowest'")

    floor_height = _number(data.get("floor_height_m", 3.5), "floor_height_m", minimum=0, strict_min=True)
    capacity_people = _number(data.get("normal_capacity", 0), "normal_capacity", integer=True, minimum=0)

    floor_infos, warnings = expand_floor_groups(data.get("floor_groups"), lowest, highest, capacity_people)

    if "lobby_floors" in data:
        lobby = parse_floor_set(data["lobby_floors"], lowest, highest, "lobby_floors")
    else:
        lobby = tuple(f for f, info in floor_infos.items() if info.profile == "lobby")
        if not lobby:
            lobby = (0,) if lowest <= 0 <= highest else (lowest,)

    keypads = {"standard": KeypadLayout("standard", STANDARD_KEYS, {})}
    for kname, kdata in (data.get("keypads") or {}).items():
        keypads[str(kname)] = keypad_from_dict(str(kname), kdata)

    defaults = dict(ELEVATOR_DEFAULTS)
    user_defaults = data.get("defaults") or {}
    _check_keys(user_defaults, set(ELEVATOR_DEFAULTS) | {"start_floor"}, "defaults")
    defaults.update(user_defaults)

    zones = _restricted_zones(data.get("restricted_floors"), lowest, highest)

    wings_data = data.get("wings")
    if not wings_data:
        raise ConfigError("building: needs at least one wing with elevators")
    wings: list[WingSpec] = []
    seen_wings: set[str] = set()
    seen_elevators: set[str] = set()
    for wi, wd in enumerate(wings_data):
        ctx = f"wings[{wi}]"
        if not isinstance(wd, dict):
            raise ConfigError(f"{ctx}: expected a mapping")
        _check_keys(wd, WING_FIELDS, ctx)
        wid = str(wd.get("id", chr(ord("A") + wi)))
        if wid in seen_wings:
            raise ConfigError(f"{ctx}: duplicate wing id {wid!r}")
        seen_wings.add(wid)
        ctx = f"wing {wid}"
        mode = wd.get("call_mode", UP_DOWN)
        if mode not in CALL_MODES:
            raise ConfigError(f"{ctx}: call_mode must be one of {list(CALL_MODES)}, got {mode!r}")
        kname = str(wd.get("keypad", "standard"))
        if kname not in keypads:
            raise ConfigError(f"{ctx}: keypad {kname!r} is not defined under 'keypads'")
        layout = keypads[kname]

        elevators: list[ElevatorSpec] = []
        for ei, ed in enumerate(wd.get("elevators") or []):
            ectx = f"{ctx} elevator[{ei}]"
            if not isinstance(ed, dict):
                raise ConfigError(f"{ectx}: expected a mapping")
            _check_keys(ed, ELEVATOR_FIELDS, ectx)
            eid = str(ed.get("id", f"{wid}{ei + 1}"))
            if eid in seen_elevators:
                raise ConfigError(f"{ectx}: duplicate elevator id {eid!r}")
            seen_elevators.add(eid)
            ectx = f"elevator {eid}"
            merged = {**defaults, **ed}
            served = parse_floor_set(merged.get("served_floors", "all"), lowest, highest, f"{ectx}.served_floors")
            blocked = {f for z in zones if z.elevators is not None and eid not in z.elevators for f in z.floors}
            served = tuple(f for f in served if f not in blocked)
            if len(served) < 2:
                raise ConfigError(f"{ectx}: must serve at least two floors"
                                  + (" (after removing restricted floors it may not stop at)" if blocked else ""))
            use = merged.get("use", "passengers")
            if use not in USES:
                raise ConfigError(f"{ectx}.use: must be one of {list(USES)}, got {use!r}")
            if "start_floor" in merged:
                start = _number(merged["start_floor"], f"{ectx}.start_floor", integer=True)
            else:
                start = next((f for f in lobby if f in served), served[0])
            if start not in served:
                raise ConfigError(f"{ectx}: start_floor {start} is not one of its served floors")
            elevators.append(ElevatorSpec(
                id=eid, wing=wid,
                capacity=_number(merged["capacity"], f"{ectx}.capacity", integer=True, minimum=1),
                speed_mps=_number(merged["speed_mps"], f"{ectx}.speed_mps", minimum=0, strict_min=True),
                acceleration_mps2=_number(merged["acceleration_mps2"], f"{ectx}.acceleration_mps2", minimum=0, strict_min=True),
                door_open_s=_number(merged["door_open_s"], f"{ectx}.door_open_s", minimum=0),
                door_close_s=_number(merged["door_close_s"], f"{ectx}.door_close_s", minimum=0),
                boarding_s_per_person=_number(merged["boarding_s_per_person"], f"{ectx}.boarding_s_per_person", minimum=0, strict_min=True),
                min_dwell_s=_number(merged["min_dwell_s"], f"{ectx}.min_dwell_s", minimum=0),
                start_floor=start,
                served_floors=served,
                served_set=frozenset(served),
                use=use,
                freight_load_s=_number(merged.get("freight_load_s", 20.0), f"{ectx}.freight_load_s", minimum=0, strict_min=True),
            ))
        if not elevators:
            raise ConfigError(f"{ctx}: needs at least one elevator")

        wing_served = sorted({f for e in elevators for f in e.served_floors})
        if "keypad_floors" in wd:
            keypad_floors = parse_floor_set(wd["keypad_floors"], lowest, highest, f"{ctx}.keypad_floors")
        else:
            keypad_floors = tuple(f for f in wing_served if f in lobby or f < 0)
        if mode in (KEYPAD, HYBRID):
            typed_floors = wing_served if mode == KEYPAD else keypad_floors
            if any(f < 0 for f in typed_floors) and MINUS not in layout.keys:
                raise ConfigError(f"{ctx}: keypad {kname!r} has no '-' key but the wing serves basements")
        wings.append(WingSpec(wid, mode, layout, tuple(keypad_floors), tuple(elevators)))

    known_ids = {e.id for w in wings for e in w.elevators}
    for z in zones:
        bad = [e for e in (z.elevators or ()) if e not in known_ids]
        if bad:
            raise ConfigError(f"restricted_floors: unknown elevators {bad}")
    transfer = (parse_floor_set(data["transfer_floors"], lowest, highest, "transfer_floors")
                if data.get("transfer_floors") not in (None, "", []) else ())
    walk = _number(data.get("transfer_walk_s", 20.0), "transfer_walk_s", minimum=0)

    # Reachability checks (warnings, not errors: you may be mid-edit)
    all_elevators = [e for w in wings for e in w.elevators if e.carries(PEOPLE)]
    if not all_elevators:
        warnings.append("no elevator carries people (every elevator has use: freight)")
    probe = Building(name, lowest, highest, floor_height, capacity_people, tuple(lobby), tuple(wings), floor_infos,
                     (), "", transfer_floors=tuple(transfer))

    def linked(a, b):
        return probe.route(a, b) is not None
    for f, info in floor_infos.items():
        served_by = [e for e in all_elevators if e.serves(f)]
        if info.population > 0 and not served_by:
            warnings.append(f"floor {f} has {info.population} people but no elevator serves it")
        elif info.population > 0 and f not in lobby and not any(linked(f, l) for l in lobby):
            warnings.append(f"floor {f}: no elevator connects it to a lobby floor {format_floor_set(lobby)}"
                            + (" (even with transfers)" if transfer else ""))

    # Floors people travel between that no single elevator connects: those trips get skipped
    key_floors = [f for f, info in floor_infos.items()
                  if (info.population > 0 or f in lobby or info.profile == "parking")
                  and any(e.serves(f) for e in all_elevators)]
    gaps: dict[tuple, list[int]] = {}
    for a in key_floors:
        unreachable = tuple(b for b in key_floors if b > a and not linked(a, b))
        if unreachable:
            gaps.setdefault(unreachable, []).append(a)
    if gaps:
        parts = [f"{format_floor_set(a_floors)} ↔ {format_floor_set(bs)}" for bs, a_floors in gaps.items()]
        more = f" (and {len(parts) - 3} more)" if len(parts) > 3 else ""
        hint = ("add a sky lobby to transfer_floors where elevators from both sides stop" if transfer
                else "set transfer_floors (sky lobbies) to let people change elevators")
        warnings.append(
            ("no elevators, even changing at transfer floors, connect floors " if transfer
             else "no single elevator connects floors ") + "; ".join(parts[:3]) + more +
            f". Trips between them are skipped: {hint}")

    return Building(
        name=name, lowest=lowest, highest=highest, floor_height_m=floor_height,
        normal_capacity=capacity_people, lobby_floors=tuple(lobby), wings=tuple(wings),
        floors=floor_infos, warnings=tuple(warnings), config_hash=stable_hash(data),
        inline_profiles=dict(data.get("profiles") or {}), source=data,
        restricted=tuple(zones), transfer_floors=tuple(transfer), transfer_walk_s=walk,
    )


def _restricted_zones(items, lowest, highest) -> list[RestrictedZone]:
    """restricted_floors:
         - floors: "28..29"
           access: "28..29"     # home floors whose people may go there (default: the floors themselves)
           elevators: [A3]      # only these elevators stop there (default: all that serve them)
           visitors: false      # default true
    """
    if items in (None, []):
        return []
    if not isinstance(items, list):
        raise ConfigError("restricted_floors: expected a list of {floors, access, elevators, visitors}")
    zones, seen = [], set()
    for i, z in enumerate(items):
        ctx = f"restricted_floors[{i}]"
        if not isinstance(z, dict) or "floors" not in z:
            raise ConfigError(f"{ctx}: needs 'floors'")
        _check_keys(z, {"floors", "access", "elevators", "visitors"}, ctx)
        floors = frozenset(parse_floor_set(z["floors"], lowest, highest, f"{ctx}.floors"))
        if floors & seen:
            raise ConfigError(f"{ctx}: floors {sorted(floors & seen)} are already in another restricted zone")
        seen |= floors
        access = frozenset(parse_floor_set(z["access"], lowest, highest, f"{ctx}.access")) if z.get("access") not in (None, "") else floors
        elev = z.get("elevators")
        if elev is not None:
            elev = tuple(str(e) for e in (elev if isinstance(elev, list) else [elev]))
        visitors = z.get("visitors", True)
        if not isinstance(visitors, bool):
            raise ConfigError(f"{ctx}.visitors: true or false")
        zones.append(RestrictedZone(floors, access | floors, elev, visitors))
    return zones


def load_building(path) -> Building:
    path = Path(path)
    data = load_yaml_file(path)
    try:
        return building_from_dict(data)
    except ConfigError as e:
        raise ConfigError(f"{path.name}: {e}") from None


__all__ = ["Building", "WingSpec", "ElevatorSpec", "FloorInfo", "RestrictedZone", "building_from_dict", "load_building",
           "PEOPLE", "FREIGHT"]

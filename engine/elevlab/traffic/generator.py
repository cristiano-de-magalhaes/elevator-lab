"""Monte Carlo trip generation.

Two models build *raw* trips (time, origin, destination, kind, group): the population model
(``population_model.py``) and the simple rates model (below). ``TripFactory`` then turns them into
``Trip`` objects in time order, drawing wing choice and keypad behaviour from their own streams.

Keypad behaviour is drawn for EVERY trip, even for passengers who end up on up/down buttons, so
switching a wing's call mode doesn't shift anyone else's random numbers.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..errors import ConfigError
from .wing_choice import WingChooser

INCOMING, OUTGOING, INTERFLOOR = 0, 1, 2


@dataclass(frozen=True, slots=True)
class Trip:
    t: float
    origin: int
    destination: int
    wing: str
    key_factor: float
    typo: bool
    typo_key: str
    special_code: str | None
    kind: str = "trip"
    group: int = -1          # -1 = travelling alone
    leader: bool = True      # first member of a group
    follows: bool = False    # keypad: lets the leader type for them
    via: tuple = ()               # change elevators at these floors (sky lobbies), in order
    wings_after: tuple = ()       # wing of each later leg
    size: int = 1                 # places taken in the car (freight loads take more)


@dataclass(frozen=True, slots=True)
class RawTrip:
    t: float
    origin: int
    destination: int
    kind: str
    group: int = -1
    leader: bool = True
    size: int = 1


def rng_from(seed_seq) -> np.random.Generator:
    return np.random.Generator(np.random.PCG64(seed_seq))


class TripFactory:
    def __init__(self, building, scenario, keypad_rng, wing_rng):
        self.kb = scenario.keypad
        self.rk, self.rw = keypad_rng, wing_rng
        self.chooser = WingChooser(building, scenario.traffic.wing_choice)
        self.building = building
        self.group_wing: dict[int, tuple] = {}
        self.unroutable = 0
        self.transfer_trips = 0

    def make(self, raw: RawTrip, t: float) -> Trip | None:
        kb, rk = self.kb, self.rk
        o, d = raw.origin, raw.destination
        what = "freight" if raw.kind == "freight" else "people"
        wing = self.chooser.choose(o, d, self.rw, what)
        via, wings_after = (), ()
        if wing is None and self.building.transfer_floors and o != d:
            path = self.building.route(o, d, what)
            if path:                                  # several elevators: extra draws only for these trips
                via = path
                stops = (o,) + path + (d,)
                legs = [self.chooser.choose(a, b, self.rw, what) for a, b in zip(stops, stops[1:])]
                wing, wings_after = legs[0], tuple(legs[1:])
        if raw.group >= 0:
            if raw.leader:
                self.group_wing[raw.group] = (wing, via, wings_after)
            else:
                wing, via, wings_after = self.group_wing.get(raw.group, (None, (), ()))
        key_factor = float(rk.lognormal(0.0, kb.key_time_sigma)) if kb.key_time_sigma > 0 else 1.0
        typo = bool(rk.random() < kb.typo_probability)
        typo_key = str(int(rk.integers(0, 10)))
        u_code = float(rk.random())
        u_follow = float(rk.random())
        code, acc = None, 0.0
        for use in kb.special_codes:
            if "{floor}" in use.code or use.destination == d:
                acc += use.probability
                if u_code < acc:
                    code = use.code
                    break
        if wing is None or o == d:
            self.unroutable += 1
            return None
        follows = raw.group >= 0 and not raw.leader and u_follow < kb.group_leader_types
        if via:
            self.transfer_trips += 1
            code = None                 # special codes are for direct trips
        return Trip(t, o, d, wing, key_factor, typo, typo_key, code, raw.kind, raw.group, raw.leader, follows,
                    via, wings_after, raw.size)

    def build(self, raws: list[RawTrip], offset: float = 0.0) -> list[Trip]:
        """Raw trips in generation order -> Trips sorted by time (leaders before their group)."""
        order = sorted(range(len(raws)), key=lambda i: (raws[i].t, i))
        trips = []
        for i in order:
            trip = self.make(raws[i], raws[i].t - offset)
            if trip is not None:
                trips.append(trip)
        return trips


# ---------------------------------------------------------------------------- rates model
def _floor_weights(building, scenario):
    served = {f for e in building.elevators for f in e.served_floors}
    tr = scenario.traffic
    if tr.entrance_floors:
        entrance = {f: w for f, w in tr.entrance_floors.items() if w > 0}
        bad = [f for f in entrance if f not in served]
        if bad:
            raise ConfigError(f"traffic.entrance_floors: floors {bad} are not served by any elevator")
    else:
        entrance = {f: 1.0 for f in building.lobby_floors if f in served}
    if not entrance:
        raise ConfigError("traffic: no entrance floor is served by an elevator")

    upper = [f for f in building.floor_numbers if f not in entrance and f in served]
    if tr.destination_weights == "population":
        weights = {f: float(building.floors[f].population) for f in upper}
        if sum(weights.values()) <= 0:
            weights = {f: 1.0 for f in upper}
    else:
        weights = {f: 1.0 for f in upper}
    weights = {f: w for f, w in weights.items() if w > 0}
    if not weights:
        raise ConfigError("traffic: there are no destination floors (all served floors are entrances?)")

    def arrays(d):
        floors = np.array(sorted(d), dtype=int)
        w = np.array([d[f] for f in floors], dtype=float)
        return floors, w / w.sum()

    return arrays(entrance), arrays(weights)


def rates_raw_trips(building, scenario, rt) -> list[RawTrip]:
    tr = scenario.traffic
    chunks = []
    for seg in tr.segments:
        lam = seg.per_min * (seg.end_s - seg.start_s) / 60.0 * scenario.stress_multiplier
        n = int(rt.poisson(lam))
        if n:
            chunks.append(rt.uniform(seg.start_s, seg.end_s, n))
    times = np.sort(np.concatenate(chunks)) if chunks else np.empty(0)
    (ent_f, ent_p), (up_f, up_p) = _floor_weights(building, scenario)
    kinds = rt.choice(3, size=len(times), p=np.array(tr.mix)) if len(times) else []
    raws = []
    for t, kind in zip(times, kinds):
        kind = int(kind)
        if kind == INTERFLOOR and len(up_f) < 2:
            kind = INCOMING
        if kind == INCOMING:
            o = int(ent_f[rt.choice(len(ent_f), p=ent_p)])
            d = int(up_f[rt.choice(len(up_f), p=up_p)])
        elif kind == OUTGOING:
            o = int(up_f[rt.choice(len(up_f), p=up_p)])
            d = int(ent_f[rt.choice(len(ent_f), p=ent_p)])
        else:
            i = int(rt.choice(len(up_f), p=up_p))
            p2 = up_p.copy()
            p2[i] = 0.0
            o, d = int(up_f[i]), int(up_f[rt.choice(len(up_f), p=p2 / p2.sum())])
        raws.append(RawTrip(float(t), o, d, ("incoming", "outgoing", "interfloor")[kind]))
    return raws


def generate_trips(building, scenario, traffic_seed, keypad_seed, wing_seed, profiles=None, freight_seed=None):
    """Returns (list[Trip] sorted by time, number of unroutable trips skipped, info dict).

    Freight comes from its own random stream (`freight_seed`), so adding or changing freight
    never changes who travels when."""
    rt = rng_from(traffic_seed)
    factory = TripFactory(building, scenario, rng_from(keypad_seed), rng_from(wing_seed))
    info: dict = {}
    if scenario.model == "population":
        from .population_model import population_raw_trips
        raws, info = population_raw_trips(building, scenario, profiles, rt)
        trips = factory.build(raws, offset=scenario.window_start)
    else:
        raws = rates_raw_trips(building, scenario, rt)
        if building.restricted:
            kept = [r for r in raws if building.may_visit(r.destination, r.origin if r.kind == "interfloor" else r.destination)]
            if len(kept) < len(raws):
                info["restricted_blocked"] = len(raws) - len(kept)
            raws = kept
        trips = factory.build(raws)
    unroutable = factory.unroutable
    if factory.transfer_trips:
        info["transfer_trips"] = factory.transfer_trips
    if scenario.freight is not None and freight_seed is not None:
        from .freight import freight_raw_trips
        s_raw, s_key, s_wing = freight_seed.spawn(3)
        f_factory = TripFactory(building, scenario, rng_from(s_key), rng_from(s_wing))
        f_raws = freight_raw_trips(building, scenario, rng_from(s_raw))
        f_trips = f_factory.build(f_raws)
        info["freight_trips"] = len(f_trips)
        unroutable += f_factory.unroutable
        if f_factory.unroutable:
            info["freight_unroutable"] = f_factory.unroutable
        trips = sorted(trips + f_trips, key=lambda tr: (tr.t, tr.kind == "freight"))   # stable: people first
    return trips, unroutable, info

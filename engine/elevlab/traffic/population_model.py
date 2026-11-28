"""Population-based traffic: every person on every floor lives a (random) day.

For each floor with people, following its usage profile:
  1. attendance: a daily share is drawn (mean ± sd), then who shows up (binomial)
  2. each person gets arrival/departure times (work) or leave/return times (home)
  3. lunch: participants are grouped (group_size); each group goes out and back together
  4. interfloor trips (meetings, gym…) while present, not overlapping other outings
  5. visitors arrive per floor (Poisson per hour), in groups, and leave after their stay
The whole day is generated, then only trips inside the scenario's time window are kept, so a
"07:30–10:00" window still sees people who arrived earlier leave for an early meeting, etc.
"""

from __future__ import annotations

from ..errors import ConfigError
from ..population.profiles import load_profiles
from .generator import RawTrip

DAY = 24 * 3600.0
MIN_STAY_S = 60.0


class Roles:
    """Resolves floor roles (lobby, profile names, floor numbers, same_profile, any) to floors."""

    def __init__(self, building):
        self.b = building
        self.served = {f for e in building.elevators for f in e.served_floors}
        self.by_profile: dict[str, list[int]] = {}
        for f in building.floor_numbers:
            prof = building.floors[f].profile
            if prof and f in self.served:
                self.by_profile.setdefault(prof, []).append(f)
        self.population = {f: building.floors[f].population for f in building.floor_numbers if f in self.served}

    def _options(self, role, home, home_profile):
        opts = self._all_options(role, home, home_profile)
        if self.b.restricted:                      # badge readers: only floors this person may enter
            opts = [(f, w) for f, w in opts if self.b.may_visit(f, home)]
        return opts

    def _all_options(self, role, home, home_profile):
        if isinstance(role, int):
            return [(role, 1.0)] if role in self.served and role != home else []
        if role == "lobby":
            fs = [f for f in self.b.lobby_floors if f in self.served and f != home]
            return [(f, 1.0) for f in fs]
        if role in ("any", "same_profile"):
            pool = (self.population if role == "any"
                    else {f: self.population[f] for f in self.by_profile.get(home_profile, [])})
            return [(f, float(p)) for f, p in pool.items() if p > 0 and f != home]
        return [(f, 1.0) for f in self.by_profile.get(role, []) if f != home]

    def choose(self, weights: dict, rng, home=None, home_profile=None):
        u = float(rng.random())  # always draw: keeps the stream aligned
        options = []
        for role, w in weights.items():
            opts = self._options(role, home, home_profile)
            total = sum(x for _, x in opts)
            if w > 0 and total > 0:
                options.extend((f, w * x / total) for f, x in opts)
        if not options:
            return None
        total = sum(w for _, w in options)
        acc = 0.0
        for f, w in options:
            acc += w
            if u * total < acc:
                return f
        return options[-1][0]


def _free(busy, a, b):
    return all(b <= x or a >= y for x, y in busy)


def _present(presence, a, b):
    return any(x <= a and b <= y for x, y in presence)


def population_raw_trips(building, scenario, profiles, rt):
    """Returns (raw trips inside the time window, info dict)."""
    if profiles is None:
        profiles = load_profiles(inline=building.inline_profiles)
    used = {building.floors[f].profile for f in building.floor_numbers
            if building.floors[f].profile is not None}
    missing = sorted(p for p in used if p not in profiles)
    if missing:
        raise ConfigError(f"floors use unknown usage profiles {missing} (available: {sorted(profiles)})")
    roles = Roles(building)
    stress = scenario.stress_multiplier
    raws: list[RawTrip] = []
    next_group = [0]
    info = {"present": {}, "people": 0, "visitors": 0, "trips_all_day": 0, "default_profile_floors": []}

    def group(size):
        if size < 2:
            return -1
        next_group[0] += 1
        return next_group[0] - 1

    for f in building.floor_numbers:
        fi = building.floors[f]
        name = fi.profile
        if name is None:
            if fi.population <= 0:
                continue
            name = "office"
            info["default_profile_floors"].append(f)
        P = profiles[name]

        people = []   # (presence intervals, busy intervals)
        if fi.population > 0:
            eff = fi.population * stress
            n_total = int(eff) + (1 if rt.random() < eff - int(eff) else 0)
            if scenario.attendance_override is not None:
                share = scenario.attendance_override
            else:
                share = P.attendance_mean if P.attendance_sd <= 0 else float(rt.normal(P.attendance_mean, P.attendance_sd))
                share = min(1.0, max(0.0, share))
            if P.schedule == "work":
                n = int(rt.binomial(n_total, share)) if n_total > 0 else 0
                for _ in range(n):
                    if P.arrival is None:
                        people.append(([(0.0, DAY)], []))
                        continue
                    arr = P.arrival.sample(rt)
                    dep = max(P.departure.sample(rt), arr + 1800.0)
                    ent = roles.choose(P.arrive_from, rt, home=f)
                    if ent is not None:
                        raws.append(RawTrip(arr, ent, f, "arrival"))
                        raws.append(RawTrip(dep, f, ent, "departure"))
                    people.append(([(arr, dep)], []))
            else:  # home
                for _ in range(n_total):
                    if rt.random() < share:
                        lv = P.leave.sample(rt)
                        back = max(P.return_.sample(rt), lv + 1800.0)
                        ent = roles.choose(P.arrive_from, rt, home=f)
                        if ent is not None:
                            raws.append(RawTrip(lv, f, ent, "leave"))
                            raws.append(RawTrip(back, ent, f, "return"))
                        people.append(([(0.0, lv), (back, DAY)], []))
                    else:
                        people.append(([(0.0, DAY)], []))
            info["present"][name] = info["present"].get(name, 0) + len(people)
            info["people"] += len(people)

        L = P.lunch
        if L and people:
            part = [i for i in range(len(people)) if rt.random() < L.probability]
            order = rt.permutation(len(part)) if part else []
            idx = 0
            while idx < len(part):
                k = max(1, int(L.group_size.sample(rt)))
                members = [part[int(j)] for j in order[idx:idx + k]]
                idx += k
                t = L.time.sample(rt)
                dur = max(300.0, L.duration.sample(rt))
                dest = roles.choose(L.goes_to, rt, home=f)
                members = [m for m in members if _present(people[m][0], t, t + dur) and _free(people[m][1], t, t + dur)]
                if dest is None or not members:
                    continue
                g_out, g_back = group(len(members)), group(len(members))
                for j, m in enumerate(members):
                    raws.append(RawTrip(t, f, dest, "lunch_out", g_out, j == 0))
                    raws.append(RawTrip(t + dur, dest, f, "lunch_back", g_back, j == 0))
                    people[m][1].append((t, t + dur))

        I = P.interfloor
        if I and I.trips_per_hour > 0:
            rate = I.trips_per_hour / 3600.0
            for presence, busy in people:
                for a, b in presence:
                    n = int(rt.poisson(rate * (b - a))) if b > a else 0
                    for t in sorted(float(x) for x in rt.uniform(a, b, n)):
                        stay = max(MIN_STAY_S, I.stay.sample(rt))
                        tgt = roles.choose(I.targets, rt, home=f, home_profile=P.name)
                        if tgt is None or t + stay > b or not _free(busy, t, t + stay):
                            continue
                        raws.append(RawTrip(t, f, tgt, "interfloor"))
                        raws.append(RawTrip(t + stay, tgt, f, "interfloor_back"))
                        busy.append((t, t + stay))

        V = P.visitors
        if V and V.per_hour > 0 and building.may_visit(f, None):
            n = int(rt.poisson(V.per_hour * stress * (V.end - V.start) / 3600.0))
            for t in sorted(float(x) for x in rt.uniform(V.start, V.end, n)):
                k = max(1, int(V.group_size.sample(rt)))
                stay = max(300.0, V.stay.sample(rt))
                ent = roles.choose(V.arrive_from, rt, home=f)
                if ent is None:
                    continue
                g_in, g_out = group(k), group(k)
                for j in range(k):
                    raws.append(RawTrip(t, ent, f, "visitor_in", g_in, j == 0))
                    raws.append(RawTrip(t + stay, f, ent, "visitor_out", g_out, j == 0))
                info["visitors"] += k

    info["trips_all_day"] = len(raws)
    start, end = scenario.window_start, scenario.window_start + scenario.duration_s
    return [r for r in raws if start <= r.t < end], info

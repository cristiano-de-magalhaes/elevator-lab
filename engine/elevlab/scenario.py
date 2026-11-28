"""Scenario: how the building is stressed.

Two traffic models:

- ``population`` (default when ``time_window`` is set): trips come from the people in the building,
  each following their floor's usage profile (arrival, lunch, meetings, visitors, departure).
- ``rates`` (phase 1 model): Poisson arrivals at given rates with a trip mix. Used when the
  traffic section has ``per_min`` or ``arrivals``.

Plus random events (breakdowns, scheduled out-of-service), Monte Carlo replications and the
score profile used to grade runs.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .calls.modes import CALL_MODES
from .errors import ConfigError
from .population.distributions import Dist, dist_from_spec
from .util import load_yaml_file, parse_time, stable_hash

SCENARIO_FIELDS = {
    "name", "description", "duration_s", "time_window", "drain_s", "tick_s", "seed", "replications",
    "long_wait_s", "stress_multiplier", "attendance_override", "call_mode_override", "traffic",
    "keypad_behavior", "random_events", "score_profile", "fast_forward", "freight",
}
FREIGHT_FIELDS = {"per_hour", "from", "to", "size", "round_trip", "stay", "hours"}
RATES_FIELDS = {"model", "per_min", "arrivals", "mix", "entrance_floors", "destination_weights",
                "button_press_s", "wing_choice"}
POPULATION_FIELDS = {"model", "button_press_s", "wing_choice"}
# Settings that don't change what happens on a simulated day (so results stay comparable)
NOT_DAY_SHAPING = {"name", "description", "replications", "score_profile", "seed"}
KEYPAD_FIELDS = {"key_press_s", "key_time_sigma", "typo_probability", "special_codes", "group_leader_types"}


@dataclass(frozen=True)
class Segment:
    start_s: float
    end_s: float
    per_min: float


@dataclass(frozen=True)
class TrafficSpec:
    model: str                               # "population" | "rates"
    segments: tuple[Segment, ...] = ()
    mix: tuple[float, float, float] = (1.0, 0.0, 0.0)   # incoming, outgoing, interfloor
    entrance_floors: dict | None = None
    destination_weights: str = "population"
    button_press_s: float = 1.0
    wing_choice: object = "equal"            # "equal" | "by_elevators" | {wing: weight}


@dataclass(frozen=True)
class SpecialCodeUse:
    code: str
    probability: float
    destination: int | None


@dataclass(frozen=True)
class KeypadBehavior:
    key_press_s: float = 0.6
    key_time_sigma: float = 0.3
    typo_probability: float = 0.03
    special_codes: tuple[SpecialCodeUse, ...] = ()
    group_leader_types: float = 0.7          # chance that only the group leader types


@dataclass(frozen=True)
class EventSpec:
    kind: str                                # "breakdown" | "out_of_service"
    elevators: tuple[str, ...] | None        # None = every elevator
    probability_per_hour: float = 0.0        # breakdown
    duration: Dist | None = None             # breakdown repair time
    start_s: float = 0.0                     # out_of_service (simulation seconds)
    end_s: float = 0.0


@dataclass(frozen=True)
class FreightSpec:
    per_hour: float
    docks: tuple[int, ...]           # () = lowest floor a freight elevator serves
    targets: tuple[int, ...]         # () = weighted by population
    size: Dist
    round_trip: bool
    stay: Dist
    hours: tuple[float, float] | None


@dataclass(frozen=True)
class Scenario:
    name: str
    duration_s: float
    window_start: float                      # clock time (s) of simulation t = 0
    drain_s: float
    tick_s: float
    seed: int
    replications: int
    long_wait_s: float
    stress_multiplier: float
    attendance_override: float | None
    call_mode_override: dict
    traffic: TrafficSpec
    keypad: KeypadBehavior
    events: tuple[EventSpec, ...]
    score_profile: str
    fast_forward: bool
    config_hash: str
    source: dict
    days_hash: str = ""          # fingerprint of what shapes the simulated days (not name/replications/score)
    freight: FreightSpec | None = None

    @property
    def model(self) -> str:
        return self.traffic.model


def _f(d, key, default, ctx, minimum=None, strict=False):
    v = d.get(key, default)
    if isinstance(v, bool):
        raise ConfigError(f"{ctx}.{key}: expected a number, got {v!r}")
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ConfigError(f"{ctx}.{key}: expected a number, got {v!r}") from None
    if minimum is not None and (v <= minimum if strict else v < minimum):
        raise ConfigError(f"{ctx}.{key}: must be {'>' if strict else '>='} {minimum}")
    return v


def _check(d, allowed, ctx):
    if not isinstance(d, dict):
        raise ConfigError(f"{ctx}: expected a mapping")
    unknown = set(d) - allowed
    if unknown:
        raise ConfigError(f"{ctx}: unknown settings {sorted(unknown)} (allowed: {sorted(allowed)})")


def _share(v, ctx):
    v = _f({"v": v}, "v", 0, ctx)
    if not 0 <= v <= 1:
        raise ConfigError(f"{ctx}: must be between 0 and 1")
    return v


def _wing_choice(t):
    wc = t.get("wing_choice", "equal")
    if isinstance(wc, dict):
        return {str(w): _f(wc, w, 1.0, "traffic.wing_choice", 0) for w in wc}
    if wc not in ("equal", "by_elevators"):
        raise ConfigError("traffic.wing_choice: 'equal', 'by_elevators' or {wing: weight}")
    return wc


def _rates_traffic(t, duration) -> TrafficSpec:
    _check(t, RATES_FIELDS, "traffic")
    if "arrivals" in t:
        segs = []
        for i, s in enumerate(t["arrivals"]):
            ctx = f"traffic.arrivals[{i}]"
            _check(s, {"from_s", "to_s", "per_min"}, ctx)
            a, b = _f(s, "from_s", 0, ctx, 0), _f(s, "to_s", duration, ctx, 0)
            if b <= a:
                raise ConfigError(f"{ctx}: to_s must be after from_s")
            if a >= duration:
                raise ConfigError(f"{ctx}: starts after the scenario ends ({duration} s)")
            segs.append(Segment(a, min(b, duration), _f(s, "per_min", 0, ctx, 0)))
    elif "per_min" in t:
        segs = [Segment(0.0, duration, _f(t, "per_min", 0, "traffic", 0))]
    else:
        raise ConfigError("traffic: set 'per_min' (constant) or 'arrivals' (list of {from_s, to_s, per_min})")

    mix_d = t.get("mix") or {"incoming": 1.0}
    _check(mix_d, {"incoming", "outgoing", "interfloor"}, "traffic.mix")
    mix = tuple(_f(mix_d, k, 0, "traffic.mix", 0) for k in ("incoming", "outgoing", "interfloor"))
    if sum(mix) <= 0:
        raise ConfigError("traffic.mix: at least one share must be above 0")
    mix = tuple(m / sum(mix) for m in mix)

    entrance = t.get("entrance_floors")
    if entrance is not None:
        if isinstance(entrance, list):
            entrance = {int(f): 1.0 for f in entrance}
        elif isinstance(entrance, dict):
            entrance = {int(f): float(w) for f, w in entrance.items()}
        else:
            raise ConfigError("traffic.entrance_floors: use a list of floors or {floor: weight}")
    dw = t.get("destination_weights", "population")
    if dw not in ("population", "uniform"):
        raise ConfigError("traffic.destination_weights: 'population' or 'uniform'")
    return TrafficSpec("rates", tuple(segs), mix, entrance, dw,
                       _f(t, "button_press_s", 1.0, "traffic", 0), _wing_choice(t))


def _events(items, window_start) -> tuple[EventSpec, ...]:
    out = []
    for i, e in enumerate(items or []):
        ctx = f"random_events[{i}]"
        if not isinstance(e, dict) or "type" not in e:
            raise ConfigError(f"{ctx}: needs a 'type' (breakdown or out_of_service)")
        kind = e["type"]
        if kind == "breakdown":
            _check(e, {"type", "probability_per_hour", "duration", "elevators"}, ctx)
            elev = e.get("elevators", "all")
            out.append(EventSpec(
                "breakdown",
                None if elev == "all" else tuple(str(x) for x in (elev if isinstance(elev, list) else [elev])),
                probability_per_hour=_f(e, "probability_per_hour", 0, ctx, 0),
                duration=dist_from_spec(e.get("duration", {"dist": "exponential", "mean": "00:20"}), f"{ctx}.duration"),
            ))
        elif kind == "out_of_service":
            _check(e, {"type", "elevator", "from", "to"}, ctx)
            if "elevator" not in e:
                raise ConfigError(f"{ctx}: needs 'elevator'")
            a = parse_time(e.get("from", 0), f"{ctx}.from") - window_start
            b = parse_time(e.get("to"), f"{ctx}.to") - window_start if "to" in e else float("inf")
            if b <= a:
                raise ConfigError(f"{ctx}: 'to' must be after 'from'")
            elev = e["elevator"]
            out.append(EventSpec("out_of_service", tuple(str(x) for x in (elev if isinstance(elev, list) else [elev])),
                                 start_s=a, end_s=b))
        else:
            raise ConfigError(f"{ctx}: type must be 'breakdown' or 'out_of_service', got {kind!r}")
    return tuple(out)


def _floors(v, ctx) -> tuple[int, ...]:
    """Floor list for scenario settings: "-1", -1, [0, 1], "2..5,7" (checked against the building later)."""
    from .model.floors import parse_floor_set
    return parse_floor_set(v, -1000, 1000, ctx)


def _freight(f) -> FreightSpec | None:
    if not f:
        return None
    _check(f, FREIGHT_FIELDS, "freight")
    to = f.get("to", "population")
    hours = None
    if "hours" in f:
        _check(f["hours"], {"from", "to"}, "freight.hours")
        a, b = parse_time(f["hours"].get("from", "00:00"), "freight.hours.from"), parse_time(f["hours"].get("to", "24:00"), "freight.hours.to")
        if b <= a:
            raise ConfigError("freight.hours: 'to' must be after 'from'")
        hours = (a, b)
    rt = f.get("round_trip", True)
    if not isinstance(rt, bool):
        raise ConfigError("freight.round_trip: true or false")
    return FreightSpec(
        per_hour=_f(f, "per_hour", 4, "freight", 0),
        docks=_floors(f["from"], "freight.from") if f.get("from") not in (None, "") else (),
        targets=() if to == "population" else _floors(to, "freight.to"),
        size=dist_from_spec(f.get("size", 6), "freight.size", time=False, minimum=1),
        round_trip=rt,
        stay=dist_from_spec(f.get("stay", {"dist": "exponential", "mean": "00:15"}), "freight.stay"),
        hours=hours,
    )


def scenario_from_dict(data: dict) -> Scenario:
    if not isinstance(data, dict):
        raise ConfigError("scenario: expected a mapping")
    _check(data, SCENARIO_FIELDS, "scenario")

    window_start = 0.0
    if "time_window" in data:
        if "duration_s" in data:
            raise ConfigError("scenario: use either 'time_window' or 'duration_s', not both")
        tw = data["time_window"]
        _check(tw, {"from", "to"}, "time_window")
        window_start = parse_time(tw.get("from", "00:00"), "time_window.from")
        end = parse_time(tw.get("to", "24:00"), "time_window.to")
        if end <= window_start:
            raise ConfigError("time_window: 'to' must be after 'from'")
        duration = end - window_start
    elif "duration_s" in data:
        duration = _f(data, "duration_s", None, "scenario", 0, strict=True)
    else:
        raise ConfigError("scenario: set 'time_window' (e.g. {from: \"07:30\", to: \"10:00\"}) or 'duration_s'")

    tick = _f(data, "tick_s", 0.25, "scenario", 0, strict=True)
    if tick > 2:
        raise ConfigError("scenario.tick_s: keep it at 2 s or less for realistic physics")

    t = data.get("traffic") or {}
    _check(t, RATES_FIELDS | POPULATION_FIELDS, "traffic")
    model = t.get("model") or ("rates" if ("per_min" in t or "arrivals" in t) else "population")
    if model == "rates":
        traffic = _rates_traffic(t, duration)
    elif model == "population":
        _check(t, POPULATION_FIELDS, "traffic (population model)")
        traffic = TrafficSpec("population", button_press_s=_f(t, "button_press_s", 1.0, "traffic", 0),
                              wing_choice=_wing_choice(t))
    else:
        raise ConfigError("traffic.model: 'population' or 'rates'")

    k = data.get("keypad_behavior") or {}
    _check(k, KEYPAD_FIELDS, "keypad_behavior")
    codes = []
    for i, c in enumerate(k.get("special_codes") or []):
        ctx = f"keypad_behavior.special_codes[{i}]"
        _check(c, {"code", "probability", "destination"}, ctx)
        code = str(c.get("code", ""))
        if not code.startswith("*"):
            raise ConfigError(f"{ctx}: code must start with '*'")
        dest = c.get("destination")
        if "{floor}" not in code and dest is None:
            raise ConfigError(f"{ctx}: fixed code {code!r} needs 'destination' (who uses it)")
        codes.append(SpecialCodeUse(code, _f(c, "probability", 0, ctx, 0), None if dest is None else int(dest)))
    keypad = KeypadBehavior(
        key_press_s=_f(k, "key_press_s", 0.6, "keypad_behavior", 0),
        key_time_sigma=_f(k, "key_time_sigma", 0.3, "keypad_behavior", 0),
        typo_probability=_share(k.get("typo_probability", 0.03), "keypad_behavior.typo_probability"),
        special_codes=tuple(codes),
        group_leader_types=_share(k.get("group_leader_types", 0.7), "keypad_behavior.group_leader_types"),
    )

    override = data.get("call_mode_override") or {}
    for wing, mode in override.items():
        if mode not in CALL_MODES:
            raise ConfigError(f"call_mode_override.{wing}: must be one of {list(CALL_MODES)}")

    seed = data.get("seed", 0)
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ConfigError("scenario.seed: must be a whole number >= 0")
    reps = data.get("replications", 30)
    if not isinstance(reps, int) or reps < 1:
        raise ConfigError("scenario.replications: must be a whole number >= 1")
    att = data.get("attendance_override")

    return Scenario(
        name=str(data.get("name", "Unnamed scenario")),
        duration_s=duration,
        window_start=window_start,
        drain_s=_f(data, "drain_s", 900, "scenario", 0),
        tick_s=tick,
        seed=seed,
        replications=reps,
        long_wait_s=_f(data, "long_wait_s", 60, "scenario", 0),
        stress_multiplier=_f(data, "stress_multiplier", 1.0, "scenario", 0),
        attendance_override=None if att is None else _share(att, "attendance_override"),
        call_mode_override={str(w): m for w, m in override.items()},
        traffic=traffic,
        keypad=keypad,
        events=_events(data.get("random_events"), window_start),
        score_profile=str(data.get("score_profile", "comfort_first")),
        fast_forward=bool(data.get("fast_forward", True)),
        config_hash=stable_hash(data),
        source=data,
        days_hash=stable_hash({k: v for k, v in data.items() if k not in NOT_DAY_SHAPING}),
        freight=_freight(data.get("freight")),
    )


def load_scenario(path) -> Scenario:
    path = Path(path)
    data = load_yaml_file(path)
    try:
        return scenario_from_dict(data)
    except ConfigError as e:
        raise ConfigError(f"{path.name}: {e}") from None

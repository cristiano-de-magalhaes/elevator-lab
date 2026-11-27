"""Usage profiles: the daily behaviour of the people on a floor.

A profile is a YAML file (built-ins live in ``builtin_profiles/``). Floors reference profiles by
name in the building's ``floor_groups``. Buildings can add or override profiles inline under
``profiles:``, and the CLI can load extra folders with ``--profiles DIR``.

Floor *roles* used in ``arrive_from`` / ``goes_to`` / ``targets``:
  - ``lobby``         -> the building's lobby floors
  - any profile name  -> floors that use that profile (e.g. ``parking``, ``restaurant``, ``gym``)
  - a floor number    -> that floor
  - ``same_profile`` / ``any`` (interfloor targets only) -> floors with the same profile / any
    populated floor
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..errors import ConfigError
from ..util import load_yaml_file, parse_time, stable_hash
from .distributions import Dist, dist_from_spec

BUILTIN_DIR = Path(__file__).parent / "builtin_profiles"
SCHEDULES = ("work", "home")

PROFILE_FIELDS = {"name", "description", "schedule", "attendance", "arrival", "departure", "leave",
                  "return", "arrive_from", "lunch", "interfloor", "visitors"}


@dataclass(frozen=True)
class LunchSpec:
    probability: float
    time: Dist
    duration: Dist
    goes_to: dict
    group_size: Dist


@dataclass(frozen=True)
class InterfloorSpec:
    trips_per_hour: float
    targets: dict
    stay: Dist


@dataclass(frozen=True)
class VisitorSpec:
    per_hour: float          # per floor
    start: float
    end: float
    stay: Dist
    arrive_from: dict
    group_size: Dist


@dataclass(frozen=True)
class UsageProfile:
    name: str
    description: str
    schedule: str            # "work": arrive then depart; "home": start at home, leave, return
    attendance_mean: float   # work: share present that day; home: share who go out that day
    attendance_sd: float
    arrival: Dist | None
    departure: Dist | None
    leave: Dist | None
    return_: Dist | None
    arrive_from: dict
    lunch: LunchSpec | None
    interfloor: InterfloorSpec | None
    visitors: VisitorSpec | None
    config_hash: str


def _roles(spec, ctx: str) -> dict:
    if spec is None:
        return {}
    if not isinstance(spec, dict):
        raise ConfigError(f"{ctx}: expected {{role: weight}}, e.g. {{lobby: 0.8, parking: 0.2}}")
    out = {}
    for k, w in spec.items():
        key = k
        if isinstance(k, str):
            try:
                key = int(k)
            except ValueError:
                key = k
        try:
            w = float(w)
        except (TypeError, ValueError):
            raise ConfigError(f"{ctx}.{k}: weight must be a number") from None
        if w < 0:
            raise ConfigError(f"{ctx}.{k}: weight can't be negative")
        out[key] = w
    return out


def _check(d, allowed, ctx):
    if not isinstance(d, dict):
        raise ConfigError(f"{ctx}: expected a mapping")
    unknown = set(d) - allowed
    if unknown:
        raise ConfigError(f"{ctx}: unknown settings {sorted(unknown)} (allowed: {sorted(allowed)})")


def _share(v, ctx):
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ConfigError(f"{ctx}: expected a share between 0 and 1") from None
    if not 0 <= v <= 1:
        raise ConfigError(f"{ctx}: expected a share between 0 and 1, got {v}")
    return v


def profile_from_dict(data: dict, default_name: str = "profile") -> UsageProfile:
    name = str(data.get("name", default_name))
    ctx = f"profile {name!r}"
    _check(data, PROFILE_FIELDS, ctx)
    schedule = data.get("schedule", "work")
    if schedule not in SCHEDULES:
        raise ConfigError(f"{ctx}: schedule must be one of {list(SCHEDULES)}")

    att = data.get("attendance", 1.0)
    if isinstance(att, dict):
        _check(att, {"mean", "sd"}, f"{ctx}.attendance")
        att_mean, att_sd = _share(att.get("mean", 1.0), f"{ctx}.attendance.mean"), float(att.get("sd", 0))
    else:
        att_mean, att_sd = _share(att, f"{ctx}.attendance"), 0.0

    def dist(key, **kw):
        return dist_from_spec(data[key], f"{ctx}.{key}", **kw) if key in data else None

    arrival, departure, leave, ret = dist("arrival"), dist("departure"), dist("leave"), dist("return")
    if schedule == "work" and (arrival is None) != (departure is None):
        raise ConfigError(f"{ctx}: a work schedule needs both 'arrival' and 'departure' (or neither)")
    if schedule == "home" and (leave is None or ret is None):
        raise ConfigError(f"{ctx}: a home schedule needs 'leave' and 'return'")

    lunch = None
    if data.get("lunch"):
        ld = data["lunch"]
        lctx = f"{ctx}.lunch"
        _check(ld, {"probability", "time", "duration", "goes_to", "group_size"}, lctx)
        for k in ("time", "duration"):
            if k not in ld:
                raise ConfigError(f"{lctx}: needs '{k}'")
        lunch = LunchSpec(
            probability=_share(ld.get("probability", 0.5), f"{lctx}.probability"),
            time=dist_from_spec(ld["time"], f"{lctx}.time"),
            duration=dist_from_spec(ld["duration"], f"{lctx}.duration"),
            goes_to=_roles(ld.get("goes_to", {"lobby": 1.0}), f"{lctx}.goes_to"),
            group_size=dist_from_spec(ld.get("group_size", 1), f"{lctx}.group_size", time=False, minimum=1),
        )

    inter = None
    if data.get("interfloor"):
        idd = data["interfloor"]
        ictx = f"{ctx}.interfloor"
        _check(idd, {"trips_per_hour", "targets", "stay"}, ictx)
        inter = InterfloorSpec(
            trips_per_hour=float(idd.get("trips_per_hour", 0)),
            targets=_roles(idd.get("targets", {"any": 1.0}), f"{ictx}.targets"),
            stay=dist_from_spec(idd.get("stay", {"dist": "exponential", "mean": "00:20"}), f"{ictx}.stay"),
        )

    visitors = None
    if data.get("visitors"):
        vd = data["visitors"]
        vctx = f"{ctx}.visitors"
        _check(vd, {"per_hour", "hours", "stay", "arrive_from", "group_size"}, vctx)
        hours = vd.get("hours", {"from": "09:00", "to": "17:00"})
        _check(hours, {"from", "to"}, f"{vctx}.hours")
        start, end = parse_time(hours["from"], f"{vctx}.hours.from"), parse_time(hours["to"], f"{vctx}.hours.to")
        if end <= start:
            raise ConfigError(f"{vctx}.hours: 'to' must be after 'from'")
        visitors = VisitorSpec(
            per_hour=float(vd.get("per_hour", 0)),
            start=start, end=end,
            stay=dist_from_spec(vd.get("stay", "00:45"), f"{vctx}.stay"),
            arrive_from=_roles(vd.get("arrive_from", {"lobby": 1.0}), f"{vctx}.arrive_from"),
            group_size=dist_from_spec(vd.get("group_size", 1), f"{vctx}.group_size", time=False, minimum=1),
        )

    return UsageProfile(
        name=name, description=str(data.get("description", "")), schedule=schedule,
        attendance_mean=att_mean, attendance_sd=max(0.0, att_sd),
        arrival=arrival, departure=departure, leave=leave, return_=ret,
        arrive_from=_roles(data.get("arrive_from", {"lobby": 1.0}), f"{ctx}.arrive_from"),
        lunch=lunch, interfloor=inter, visitors=visitors, config_hash=stable_hash(data),
    )


def _load_dir(path: Path, into: dict):
    for file in sorted(Path(path).glob("*.yaml")) + sorted(Path(path).glob("*.yml")):
        data = load_yaml_file(file)
        if not isinstance(data, dict):
            raise ConfigError(f"{file.name}: expected a profile mapping")
        try:
            p = profile_from_dict(data, default_name=file.stem)
        except ConfigError as e:
            raise ConfigError(f"{file.name}: {e}") from None
        into[p.name] = p


def load_profiles(extra_dirs=(), inline: dict | None = None) -> dict[str, UsageProfile]:
    """Built-in profiles, then extra folders, then inline ones (later ones override by name)."""
    lib: dict[str, UsageProfile] = {}
    _load_dir(BUILTIN_DIR, lib)
    for d in extra_dirs or ():
        if not Path(d).is_dir():
            raise ConfigError(f"profiles folder not found: {d}")
        _load_dir(Path(d), lib)
    for name, data in (inline or {}).items():
        lib[str(name)] = profile_from_dict({"name": str(name), **(data or {})})
    return lib

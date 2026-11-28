"""Score profiles: turn raw metrics into one number (0-100, minus penalties).

```yaml
name: comfort_first
metrics:                                      # each metric -> 0..100 points, then weighted average
  - { metric: wait_avg, target: 25, worst: 120, weight: 0.35 }   # 25 s or less = 100, 120 s or more = 0
  - { metric: wait_p95, target: 60, worst: 240, weight: 0.25 }
penalties:                                    # subtracted from the weighted average
  - { metric: unserved, per_unit: 0.5 }       # -0.5 points per person not delivered
custom_python: |                              # optional, for rules the form can't express
  def score(metrics, base):                   # base = weighted average - penalties
      return base - 5 * metrics["stranded"]
```

``target`` may be above ``worst`` for metrics where higher is better. A missing metric value (e.g.
no passengers) scores 0 points. Built-in profiles live in ``builtin_scores/``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..errors import ConfigError
from ..util import load_yaml_file, stable_hash

BUILTIN_DIR = Path(__file__).parent / "builtin_scores"

SCORABLE = (
    "wait_avg", "wait_p50", "wait_p95", "wait_max", "ttd_avg", "ttd_p95", "ttd_max", "long_wait_share",
    "crowding_avg_load", "full_car_refusals", "energy_distance_m", "energy_starts", "energy_m_per_passenger",
    "empty_door_cycles", "unserved", "unserved_waiting", "unserved_riding", "stranded", "evictions",
    "keypad_keys_pressed", "keypad_cancels", "keypad_invalid_entries", "keypad_reassignments",
    "rejected_commands", "rejected_assignments", "served", "passengers", "unroutable_trips",
    "transfers", "transfer_trips", "transfer_ttd_avg", "freight_trips", "freight_wait_avg", "freight_wait_p95",
    "freight_undelivered",
)


@dataclass(frozen=True)
class MetricRule:
    metric: str
    target: float
    worst: float
    weight: float

    def points(self, value) -> float:
        if value is None:
            return 0.0
        frac = (self.worst - value) / (self.worst - self.target)
        return 100.0 * min(1.0, max(0.0, frac))


@dataclass(frozen=True)
class Penalty:
    metric: str
    per_unit: float


@dataclass(frozen=True)
class ScoreProfile:
    name: str
    description: str
    metrics: tuple[MetricRule, ...]
    penalties: tuple[Penalty, ...]
    custom_python: str | None
    config_hash: str

    def score(self, metrics: dict) -> dict:
        """Returns {"score": float, "parts": {metric: points}, "penalty": float}."""
        total_w = sum(r.weight for r in self.metrics)
        parts = {r.metric: round(r.points(metrics.get(r.metric)), 3) for r in self.metrics}
        base = sum(r.weight * parts[r.metric] for r in self.metrics) / total_w if total_w else 0.0
        penalty = sum(p.per_unit * float(metrics.get(p.metric) or 0) for p in self.penalties)
        value = base - penalty
        if self.custom_python:
            value = float(_custom_fn(self)(dict(metrics), value))
        return {"score": round(value, 3), "parts": parts, "penalty": round(penalty, 3)}


_CUSTOM_CACHE: dict[str, object] = {}


def _custom_fn(profile: ScoreProfile):
    fn = _CUSTOM_CACHE.get(profile.config_hash)
    if fn is None:
        ns: dict = {}
        try:
            exec(compile(profile.custom_python, f"<score profile {profile.name}>", "exec"), ns)
        except Exception as e:
            raise ConfigError(f"score profile {profile.name!r}: custom_python failed to load: {e}") from e
        fn = ns.get("score")
        if not callable(fn):
            raise ConfigError(f"score profile {profile.name!r}: custom_python must define score(metrics, base)")
        _CUSTOM_CACHE[profile.config_hash] = fn
    return fn


def _num(d, key, ctx):
    v = d.get(key)
    if isinstance(v, bool) or v is None:
        raise ConfigError(f"{ctx}: '{key}' must be a number")
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ConfigError(f"{ctx}: '{key}' must be a number") from None


def score_profile_from_dict(data: dict, default_name: str = "score") -> ScoreProfile:
    if not isinstance(data, dict):
        raise ConfigError("score profile: expected a mapping")
    name = str(data.get("name", default_name))
    ctx = f"score profile {name!r}"
    unknown = set(data) - {"name", "description", "metrics", "penalties", "custom_python"}
    if unknown:
        raise ConfigError(f"{ctx}: unknown settings {sorted(unknown)}")
    rules = []
    for i, m in enumerate(data.get("metrics") or []):
        mctx = f"{ctx} metrics[{i}]"
        if set(m) - {"metric", "target", "worst", "weight"}:
            raise ConfigError(f"{mctx}: unknown settings {sorted(set(m) - {'metric', 'target', 'worst', 'weight'})}")
        metric = m.get("metric")
        if metric not in SCORABLE:
            raise ConfigError(f"{mctx}: unknown metric {metric!r} (choose from {list(SCORABLE)})")
        target, worst = _num(m, "target", mctx), _num(m, "worst", mctx)
        if target == worst:
            raise ConfigError(f"{mctx}: target and worst must differ")
        weight = float(m.get("weight", 1.0))
        if weight < 0:
            raise ConfigError(f"{mctx}: weight can't be negative")
        rules.append(MetricRule(metric, target, worst, weight))
    pens = []
    for i, p in enumerate(data.get("penalties") or []):
        pctx = f"{ctx} penalties[{i}]"
        if p.get("metric") not in SCORABLE:
            raise ConfigError(f"{pctx}: unknown metric {p.get('metric')!r}")
        pens.append(Penalty(p["metric"], _num(p, "per_unit", pctx)))
    if not rules and not data.get("custom_python"):
        raise ConfigError(f"{ctx}: needs at least one entry under 'metrics' (or custom_python)")
    prof = ScoreProfile(name, str(data.get("description", "")), tuple(rules), tuple(pens),
                        data.get("custom_python"), stable_hash(data))
    if prof.custom_python:
        _custom_fn(prof)   # fail early on syntax errors
    return prof


def load_score_profile(name_or_path) -> ScoreProfile:
    """A built-in name (e.g. "comfort_first") or a path to a .yaml file."""
    path = Path(str(name_or_path))
    if not path.suffix:
        path = BUILTIN_DIR / f"{name_or_path}.yaml"
        if not path.exists():
            names = sorted(p.stem for p in BUILTIN_DIR.glob("*.yaml"))
            raise ConfigError(f"unknown score profile {name_or_path!r} (built-in: {names}, or give a .yaml path)")
    elif not path.exists():
        raise ConfigError(f"score profile file not found: {path}")
    try:
        return score_profile_from_dict(load_yaml_file(path), default_name=path.stem)
    except ConfigError as e:
        raise ConfigError(f"{path.name}: {e}") from None

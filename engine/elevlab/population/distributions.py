"""Random distributions used by usage profiles.

YAML forms::

    { dist: normal, mean: "08:30", sd: "00:25" }      # times/durations as "HH:MM" or seconds
    { dist: uniform, from: "09:00", to: "10:00" }
    { dist: exponential, mean: "00:20" }
    { dist: fixed, value: "00:45" }
    { dist: poisson, mean: 0.3, offset: 1 }           # counts: 1 + Poisson(0.3)
    "00:45"                                           # shorthand for fixed
"""

from __future__ import annotations

from dataclasses import dataclass

from ..errors import ConfigError
from ..util import parse_time

KINDS = ("fixed", "normal", "uniform", "exponential", "poisson")


@dataclass(frozen=True)
class Dist:
    kind: str
    a: float = 0.0          # mean / value / from
    b: float = 0.0          # sd / to
    offset: int = 0         # poisson only
    minimum: float | None = None

    def sample(self, rng) -> float:
        k = self.kind
        if k == "fixed":
            v = self.a
        elif k == "normal":
            v = float(rng.normal(self.a, self.b)) if self.b > 0 else self.a
        elif k == "uniform":
            v = float(rng.uniform(self.a, self.b))
        elif k == "exponential":
            v = float(rng.exponential(self.a)) if self.a > 0 else 0.0
        else:  # poisson
            v = float(self.offset + int(rng.poisson(self.a)))
        if self.minimum is not None and v < self.minimum:
            v = self.minimum
        return v

    @property
    def mean(self) -> float:
        if self.kind == "uniform":
            return (self.a + self.b) / 2
        if self.kind == "poisson":
            return self.offset + self.a
        return self.a


def dist_from_spec(spec, ctx: str, *, time: bool = True, minimum: float | None = 0.0) -> Dist:
    """`time=True`: values are clock times/durations; otherwise plain numbers."""
    num = (lambda v, c: parse_time(v, c)) if time else _number
    if not isinstance(spec, dict):
        return Dist("fixed", num(spec, ctx), minimum=minimum)
    kind = spec.get("dist", "fixed" if "value" in spec else "normal")
    if kind not in KINDS:
        raise ConfigError(f"{ctx}: dist must be one of {list(KINDS)}, got {kind!r}")
    allowed = {"fixed": {"value"}, "normal": {"mean", "sd"}, "uniform": {"from", "to"},
               "exponential": {"mean"}, "poisson": {"mean", "offset"}}[kind] | {"dist"}
    unknown = set(spec) - allowed
    if unknown:
        raise ConfigError(f"{ctx}: unknown settings {sorted(unknown)} for a {kind} distribution")
    try:
        if kind == "fixed":
            return Dist("fixed", num(spec["value"], ctx), minimum=minimum)
        if kind == "normal":
            sd = num(spec.get("sd", 0), ctx)
            if sd < 0:
                raise ConfigError(f"{ctx}: sd can't be negative")
            return Dist("normal", num(spec["mean"], ctx), sd, minimum=minimum)
        if kind == "uniform":
            a, b = num(spec["from"], ctx), num(spec["to"], ctx)
            if b < a:
                raise ConfigError(f"{ctx}: 'to' must not be before 'from'")
            return Dist("uniform", a, b, minimum=minimum)
        if kind == "exponential":
            return Dist("exponential", num(spec["mean"], ctx), minimum=minimum)
        mean = _number(spec.get("mean", 0), ctx)
        if mean < 0:
            raise ConfigError(f"{ctx}: mean can't be negative")
        return Dist("poisson", mean, offset=int(_number(spec.get("offset", 0), ctx)), minimum=minimum)
    except KeyError as e:
        raise ConfigError(f"{ctx}: a {kind} distribution needs {e.args[0]!r}") from None


def _number(v, ctx):
    if isinstance(v, bool):
        raise ConfigError(f"{ctx}: expected a number, got {v!r}")
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ConfigError(f"{ctx}: expected a number, got {v!r}") from None

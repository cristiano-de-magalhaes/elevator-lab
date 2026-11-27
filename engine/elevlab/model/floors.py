"""Floor-set notation: "0", "-2..15", "0,16..29", "all", or a YAML list of these."""

from __future__ import annotations

from ..errors import ConfigError


def parse_floor_set(spec, lowest: int, highest: int, ctx: str = "floors") -> tuple[int, ...]:
    floors: set[int] = set()
    if spec is None:
        raise ConfigError(f"{ctx}: missing floor list")
    if isinstance(spec, bool):
        raise ConfigError(f"{ctx}: invalid floor list {spec!r}")
    if isinstance(spec, int):
        floors.add(spec)
    elif isinstance(spec, (list, tuple)):
        for item in spec:
            floors.update(parse_floor_set(item, lowest, highest, ctx))
    else:
        text = str(spec).strip()
        if text.lower() == "all":
            floors.update(range(lowest, highest + 1))
        else:
            for part in text.split(","):
                part = part.strip()
                if not part:
                    continue
                try:
                    if ".." in part:
                        a, b = (int(x) for x in part.split("..", 1))
                    else:
                        a = b = int(part)
                except ValueError:
                    raise ConfigError(
                        f"{ctx}: can't read {part!r} (use e.g. \"0\", \"-2..15\", \"0,16..29\")"
                    ) from None
                if a > b:
                    raise ConfigError(f"{ctx}: range {part!r} goes backwards")
                floors.update(range(a, b + 1))
    outside = sorted(f for f in floors if f < lowest or f > highest)
    if outside:
        raise ConfigError(f"{ctx}: floors {outside} are outside the building ({lowest}..{highest})")
    return tuple(sorted(floors))


def format_floor_set(floors) -> str:
    """Compact text form, e.g. (-2,-1,0,5,6,7) -> "-2..0,5..7"."""
    fs = sorted(set(floors))
    if not fs:
        return ""
    parts, start, prev = [], fs[0], fs[0]
    for f in fs[1:] + [None]:
        if f is not None and f == prev + 1:
            prev = f
            continue
        parts.append(str(start) if start == prev else f"{start}..{prev}")
        if f is not None:
            start = prev = f
    return ",".join(parts)

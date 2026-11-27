import hashlib
import json
import re

import yaml

from .errors import ConfigError


def sign(x: float) -> int:
    return (x > 0) - (x < 0)


def _canonical(obj):
    """1.0 and 1 are the same number (JavaScript can't tell them apart): hash them the same."""
    if isinstance(obj, float) and obj.is_integer():
        return int(obj)
    if isinstance(obj, dict):
        return {str(k): _canonical(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_canonical(v) for v in obj]
    return obj


def stable_hash(obj) -> str:
    """SHA-256 of a canonical JSON dump: same content -> same hash, on any machine or in the browser."""
    text = json.dumps(_canonical(obj), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class _Loader(yaml.SafeLoader):
    """SafeLoader without YAML 1.1 base-60 numbers: `12:30` stays the string "12:30"
    instead of silently becoming the integer 750."""


_Loader.yaml_implicit_resolvers = {
    ch: [(tag, rx) for tag, rx in resolvers if tag not in ("tag:yaml.org,2002:int", "tag:yaml.org,2002:float")]
    for ch, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:int",
    re.compile(r"^(?:[-+]?0b[0-1_]+|[-+]?0[0-7_]+|[-+]?(?:0|[1-9][0-9_]*)|[-+]?0x[0-9a-fA-F_]+)$"),
    list("-+0123456789"),
)
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:float",
    re.compile(r"^(?:[-+]?(?:[0-9][0-9_]*)\.[0-9_]*(?:[eE][-+][0-9]+)?|\.[0-9_]+(?:[eE][-+][0-9]+)?"
               r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$"),
    list("-+0123456789."),
)


def yaml_load(text: str):
    return yaml.load(text, Loader=_Loader)


def load_yaml_file(path):
    from pathlib import Path
    path = Path(path)
    try:
        return yaml_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigError(f"{path}: not valid YAML: {e}") from None


def parse_time(value, ctx: str) -> float:
    """Clock time or duration -> seconds. Accepts 90 (seconds), "08:30", "08:30:15"."""
    if isinstance(value, bool):
        raise ConfigError(f"{ctx}: expected a time like \"08:30\" or seconds, got {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    m = re.fullmatch(r"\s*(\d{1,3}):([0-5]\d)(?::([0-5]\d(?:\.\d+)?))?\s*", str(value))
    if not m:
        raise ConfigError(f"{ctx}: expected a time like \"08:30\" or \"00:25\" (or seconds), got {value!r}")
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + (float(s) if s else 0.0)


def format_clock(seconds: float) -> str:
    seconds = int(round(seconds))
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}"

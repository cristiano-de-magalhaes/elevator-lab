"""Destination keypad: key layouts, parsing key sequences, special-code rules.

Standard layout (14 keys)::

    [1] [2] [3]
    [4] [5] [6]
    [7] [8] [9]
    [-] [0] [*]
    [Cancel] [Confirm]

Entries:
- ``1 2 Confirm``      -> floor 12
- ``- 2 Confirm``      -> floor -2 (basement)
- ``* ... Confirm``    -> special code (e.g. "*", "*12"), resolved by rules
- ``Cancel``           -> clears what was typed so far

Special codes are resolved first by the algorithm's ``resolve_code`` (Python rules) and then by
the building's YAML rules, e.g.::

    keypads:
      standard:
        special_codes:
          "*": { destination: 0 }              # lobby shortcut
          "*{floor}": { priority: true }       # "* 1 2 Confirm" = priority trip to floor 12

A rule's keys other than ``destination`` become the call's ``flags`` (visible to the algorithm).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..errors import ConfigError

DIGITS = tuple("0123456789")
CANCEL = "Cancel"
CONFIRM = "Confirm"
STAR = "*"
MINUS = "-"
STANDARD_KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "9", MINUS, "0", STAR, CANCEL, CONFIRM)

FLOOR_PLACEHOLDER = "{floor}"


@dataclass(frozen=True)
class KeypadEntry:
    kind: str                 # "floor" | "code" | "invalid" | "incomplete"
    floor: int | None = None
    code: str | None = None
    keys_pressed: int = 0
    cancels: int = 0


def keys_for_floor(floor: int) -> list[str]:
    return list(str(int(floor)))


def keys_for_code(code: str, floor: int | None = None) -> list[str]:
    text = code.replace(FLOOR_PLACEHOLDER, str(floor)) if floor is not None else code
    return list(text)


def parse_keys(keys, layout_keys=STANDARD_KEYS) -> KeypadEntry:
    """Run a key sequence through the keypad; returns the first confirmed entry."""
    buf: list[str] = []
    cancels = 0
    pressed = 0
    allowed = set(layout_keys)
    for key in keys:
        pressed += 1
        if key not in allowed:
            return KeypadEntry("invalid", keys_pressed=pressed, cancels=cancels)
        if key == CANCEL:
            buf.clear()
            cancels += 1
            continue
        if key == CONFIRM:
            return _interpret("".join(buf), pressed, cancels)
        buf.append(key)
    return KeypadEntry("incomplete", keys_pressed=pressed, cancels=cancels)


def _interpret(text: str, pressed: int, cancels: int) -> KeypadEntry:
    if text.startswith(STAR):
        return KeypadEntry("code", code=text, keys_pressed=pressed, cancels=cancels)
    if re.fullmatch(r"-?\d+", text):
        return KeypadEntry("floor", floor=int(text), keys_pressed=pressed, cancels=cancels)
    return KeypadEntry("invalid", keys_pressed=pressed, cancels=cancels)


@dataclass(frozen=True)
class KeypadLayout:
    name: str
    keys: tuple[str, ...] = STANDARD_KEYS
    special_codes: dict = field(default_factory=dict)   # code or pattern -> rule dict

    def can_type_floor(self, floor: int) -> bool:
        needed = set(keys_for_floor(floor)) | {CONFIRM}
        return needed <= set(self.keys)

    def resolve(self, code: str) -> dict | None:
        """YAML rule for a typed code: exact match first, then patterns with {floor}."""
        if code in self.special_codes:
            return dict(self.special_codes[code])
        for pattern, rule in self.special_codes.items():
            if FLOOR_PLACEHOLDER not in pattern:
                continue
            regex = re.escape(pattern).replace(re.escape(FLOOR_PLACEHOLDER), r"(?P<floor>-?\d+)")
            m = re.fullmatch(regex, code)
            if m:
                out = dict(rule)
                out.setdefault("destination", int(m.group("floor")))
                return out
        return None


def keypad_from_dict(name: str, data: dict | None) -> KeypadLayout:
    data = data or {}
    unknown = set(data) - {"keys", "special_codes"}
    if unknown:
        raise ConfigError(f"keypad {name!r}: unknown settings {sorted(unknown)}")
    keys = tuple(str(k) for k in data.get("keys", STANDARD_KEYS))
    if CONFIRM not in keys or not set(DIGITS) <= set(keys):
        raise ConfigError(f"keypad {name!r}: needs all digits 0-9 and a Confirm key")
    codes = {}
    for code, rule in (data.get("special_codes") or {}).items():
        code = str(code)
        if not code.startswith(STAR):
            raise ConfigError(f"keypad {name!r}: special code {code!r} must start with '*'")
        typed = code.replace(FLOOR_PLACEHOLDER, "")
        missing = set(typed) - set(keys)
        if missing:
            raise ConfigError(f"keypad {name!r}: code {code!r} uses keys not on the keypad: {sorted(missing)}")
        rule = dict(rule or {})
        if "destination" in rule:
            try:
                rule["destination"] = int(rule["destination"])
            except (TypeError, ValueError):
                raise ConfigError(f"keypad {name!r}: code {code!r} destination must be a floor number") from None
        codes[code] = rule
    return KeypadLayout(name=name, keys=keys, special_codes=codes)

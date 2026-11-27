import pytest

from elevlab.calls.keypad import STANDARD_KEYS, keypad_from_dict, keys_for_code, keys_for_floor, parse_keys
from elevlab.errors import ConfigError


def test_standard_layout_has_14_keys():
    assert len(STANDARD_KEYS) == 14
    assert set("0123456789") | {"-", "*", "Cancel", "Confirm"} == set(STANDARD_KEYS)


@pytest.mark.parametrize("keys, kind, floor", [
    (["1", "2", "Confirm"], "floor", 12),
    (["-", "2", "Confirm"], "floor", -2),
    (["0", "Confirm"], "floor", 0),
    (["5", "Cancel", "7", "Confirm"], "floor", 7),
    (["2", "-", "Confirm"], "invalid", None),
    (["Confirm"], "invalid", None),
    (["1", "2"], "incomplete", None),
])
def test_parse_floors(keys, kind, floor):
    e = parse_keys(keys)
    assert e.kind == kind and e.floor == floor


def test_parse_counts_keys_and_cancels():
    e = parse_keys(["9", "Cancel", "-", "1", "Confirm"])
    assert (e.kind, e.floor, e.keys_pressed, e.cancels) == ("floor", -1, 5, 1)


def test_parse_codes():
    assert parse_keys(["*", "Confirm"]).code == "*"
    assert parse_keys(["*", "1", "2", "Confirm"]).code == "*12"
    assert parse_keys(["X", "Confirm"]).kind == "invalid"   # key not on the keypad


def test_code_rules_exact_then_pattern():
    layout = keypad_from_dict("k", {"special_codes": {
        "*": {"destination": 0},
        "*{floor}": {"priority": True},
        "*99": {"destination": 3, "vip": True},
    }})
    assert layout.resolve("*") == {"destination": 0}
    assert layout.resolve("*12") == {"priority": True, "destination": 12}
    assert layout.resolve("*-2") == {"priority": True, "destination": -2}
    assert layout.resolve("*99") == {"destination": 3, "vip": True}   # exact beats pattern
    assert layout.resolve("**") is None


def test_keys_helpers():
    assert keys_for_floor(-2) == ["-", "2"]
    assert keys_for_code("*{floor}", 12) == ["*", "1", "2"]


def test_keypad_config_errors():
    with pytest.raises(ConfigError, match="start with"):
        keypad_from_dict("k", {"special_codes": {"12": {}}})
    with pytest.raises(ConfigError, match="digits"):
        keypad_from_dict("k", {"keys": ["1", "Confirm"]})

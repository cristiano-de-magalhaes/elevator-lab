from pathlib import Path

import pytest

from elevlab.model.building import building_from_dict, load_building
from elevlab.scenario import load_scenario, scenario_from_dict
from elevlab.sdk.loader import load_controller

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
ALGORITHMS = ROOT / "algorithms"


@pytest.fixture
def tower():
    return load_building(EXAMPLES / "tower_a.yaml")


@pytest.fixture
def morning():
    return load_scenario(EXAMPLES / "morning_peak.yaml")


@pytest.fixture
def nearest():
    return lambda: load_controller(ALGORITHMS / "nearest_car.py")


def small_building(**wing_overrides):
    wing = {"id": "A", "call_mode": "up_down",
            "elevators": [{"id": "E1", "capacity": 8, "served_floors": "all"},
                          {"id": "E2", "capacity": 8, "served_floors": "all"}]}
    wing.update(wing_overrides)
    return building_from_dict({
        "name": "Test", "floors": {"lowest": -1, "highest": 10}, "normal_capacity": 200,
        "wings": [wing],
        "floor_groups": [{"floors": "0", "profile": "lobby"}, {"floors": "1..10", "population": 20}],
    })


def light_scenario(**overrides):
    data = {"name": "light", "duration_s": 600, "seed": 3,
            "traffic": {"per_min": 4, "mix": {"incoming": 0.5, "outgoing": 0.3, "interfloor": 0.2}}}
    data.update(overrides)
    return scenario_from_dict(data)

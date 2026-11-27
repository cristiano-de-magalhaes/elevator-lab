import dataclasses

import numpy as np
import pytest

from elevlab.errors import ConfigError
from elevlab.model.building import building_from_dict
from elevlab.population.distributions import dist_from_spec
from elevlab.population.profiles import load_profiles, profile_from_dict
from elevlab.scenario import scenario_from_dict
from elevlab.sim.simulator import Simulator, run_simulation
from elevlab.util import parse_time, yaml_load

from conftest import ALGORITHMS, EXAMPLES
from elevlab.scenario import load_scenario
from elevlab.sdk.loader import load_controller


def nearest():
    return load_controller(ALGORITHMS / "nearest_car.py")


def test_times_and_yaml_base60_safety():
    assert yaml_load("t: 12:30\nn: 7\nx: 1.5") == {"t": "12:30", "n": 7, "x": 1.5}   # not 750!
    assert parse_time("08:30", "t") == 30600
    assert parse_time("00:25", "t") == 1500
    assert parse_time("01:02:03", "t") == 3723
    assert parse_time(90, "t") == 90
    with pytest.raises(ConfigError):
        parse_time("8h30", "t")


def test_distributions():
    rng = np.random.default_rng(1)
    u = dist_from_spec({"dist": "uniform", "from": "09:00", "to": "10:00"}, "x")
    assert all(32400 <= u.sample(rng) <= 36000 for _ in range(100))
    p = dist_from_spec({"dist": "poisson", "mean": 0.5, "offset": 1}, "x", time=False, minimum=1)
    assert all(p.sample(rng) >= 1 for _ in range(100))
    assert dist_from_spec("00:45", "x").sample(rng) == 2700
    n = dist_from_spec({"dist": "normal", "mean": "00:01", "sd": "00:30"}, "x")   # clipped at 0
    assert all(n.sample(rng) >= 0 for _ in range(200))
    with pytest.raises(ConfigError, match="unknown settings"):
        dist_from_spec({"dist": "normal", "mean": 1, "sigma": 2}, "x")
    with pytest.raises(ConfigError, match="dist must be"):
        dist_from_spec({"dist": "gamma", "mean": 1}, "x")


def test_builtin_profiles_and_validation():
    lib = load_profiles()
    assert {"office", "restaurant", "lobby", "parking", "residential", "gym"} <= set(lib)
    assert lib["office"].lunch.goes_to == {"lobby": 0.6, "restaurant": 0.4}
    assert lib["residential"].schedule == "home"
    with pytest.raises(ConfigError, match="unknown settings"):
        profile_from_dict({"name": "x", "lunchh": {}})
    with pytest.raises(ConfigError, match="leave"):
        profile_from_dict({"name": "x", "schedule": "home"})
    inline = load_profiles(inline={"office": {"attendance": 0.5, "arrival": "08:00", "departure": "17:00"}})
    assert inline["office"].attendance_mean == 0.5 and inline["office"].lunch is None


def test_population_day(tower):
    sc = load_scenario(EXAMPLES / "workday_morning.yaml")
    sim = Simulator(tower, sc, nearest().controller)
    kinds = {t.kind for t in sim.trips}
    assert "arrival" in kinds and "interfloor" in kinds
    assert all(0 <= t.t < sc.duration_s for t in sim.trips)
    arrivals = [t for t in sim.trips if t.kind == "arrival"]
    assert sum(1 for t in arrivals if t.origin < 0) > 0           # some come from parking
    assert all(t.destination >= 0 for t in arrivals)              # people arrive at their own floor
    assert all(t.origin != t.destination for t in sim.trips)      # lobby staff entering at 0 don't ride
    assert any(t.destination == 0 and t.origin < 0 for t in arrivals)   # ...but parked staff do
    r = sim.run()
    assert r.metrics["served"] == r.metrics["passengers"] > 1000


def test_attendance_and_stress(tower):
    sc = load_scenario(EXAMPLES / "workday_morning.yaml")
    full = Simulator(tower, dataclasses.replace(sc, attendance_override=1.0), nearest().controller)
    assert full.traffic_info["people"] == tower.total_population == 1200
    double = Simulator(tower, dataclasses.replace(sc, attendance_override=1.0, stress_multiplier=2.0),
                       nearest().controller)
    assert double.traffic_info["people"] == 2400


def test_lunch_groups_travel_together_and_leader_types(tower):
    sc = load_scenario(EXAMPLES / "workday_lunch.yaml")
    sim = Simulator(tower, sc, nearest().controller, keep_events=True)
    assert any(t.group >= 0 for t in sim.trips if t.kind == "lunch_out")
    groups = {}
    for t in sim.trips:
        if t.group >= 0:
            groups.setdefault(t.group, []).append(t)
    for members in groups.values():
        assert len({(m.t, m.origin, m.destination, m.wing) for m in members}) == 1
    sim.run()
    followers = [p for p in sim.passengers if p.leader_id is not None]
    assert followers, "expected some group members to let their leader type"
    for p in followers:
        leader = sim.passengers[p.leader_id]
        assert p.call_t == leader.call_t
        if not p.refusals and not p.evictions:     # left behind by a full car -> types for themselves
            assert p.keys_pressed == 0
        if p.mode == "keypad":
            assert p.arrive_t is not None


def test_residential_home_schedule():
    b = building_from_dict({
        "floors": 10, "normal_capacity": 180,
        "wings": [{"id": "A", "elevators": [{"id": "E1"}, {"id": "E2"}]}],
        "floor_groups": [{"floors": "0", "profile": "lobby"},
                         {"floors": "1..9", "profile": "residential", "population": 20}],
    })
    sc = scenario_from_dict({"time_window": {"from": "07:00", "to": "09:30"}, "seed": 4})
    sim = Simulator(b, sc, nearest().controller)
    kinds = [t.kind for t in sim.trips]
    assert kinds.count("leave") > 50 and "arrival" not in kinds
    assert all(t.destination == 0 for t in sim.trips if t.kind == "leave")
    r = sim.run()
    assert r.metrics["served"] == r.metrics["passengers"]


def test_unknown_profile_is_an_error():
    b = building_from_dict({"floors": 4, "wings": [{"id": "A", "elevators": [{}]}],
                            "floor_groups": [{"floors": "1..3", "profile": "casino", "population": 5}]})
    with pytest.raises(ConfigError, match="casino"):
        run_simulation(b, scenario_from_dict({"time_window": {"from": "08:00", "to": "09:00"}}), nearest())

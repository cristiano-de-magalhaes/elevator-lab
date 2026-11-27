import pytest

from elevlab.errors import ConfigError
from elevlab.model.building import building_from_dict
from elevlab.model.floors import format_floor_set, parse_floor_set
from elevlab.population.occupancy import expand_floor_groups
from elevlab.scenario import scenario_from_dict


def test_floor_sets():
    assert parse_floor_set("-2..1", -2, 29) == (-2, -1, 0, 1)
    assert parse_floor_set("0,16..18", -2, 29) == (0, 16, 17, 18)
    assert parse_floor_set(["-1", 3], -2, 29) == (-1, 3)
    assert parse_floor_set("all", -1, 2) == (-1, 0, 1, 2)
    assert format_floor_set((-2, -1, 0, 5, 6, 7, 9)) == "-2..0,5..7,9"
    with pytest.raises(ConfigError, match="outside"):
        parse_floor_set("0..40", -2, 29)
    with pytest.raises(ConfigError, match="backwards"):
        parse_floor_set("5..2", 0, 9)


def test_population_batch_override_and_auto():
    groups = [
        {"floors": "1..10", "profile": "office", "population": 50},
        {"floors": "5", "profile": "restaurant", "population": 10},     # single-floor override
        {"floors": "11..13", "profile": "office", "population": "auto"},
    ]
    infos, warnings = expand_floor_groups(groups, 0, 13, normal_capacity=600)
    assert infos[5].profile == "restaurant" and infos[5].population == 10
    explicit = 9 * 50 + 10
    assert sum(infos[f].population for f in (11, 12, 13)) == 600 - explicit
    assert sum(i.population for i in infos.values()) == 600
    assert warnings == []


def test_population_warning_when_over_capacity():
    infos, warnings = expand_floor_groups([{"floors": "1..3", "population": 100}], 0, 3, normal_capacity=100)
    assert any("add up to 300" in w for w in warnings)


def test_building_loads(tower):
    assert tower.lowest == -2 and tower.highest == 29
    assert [w.id for w in tower.wings] == ["A", "B"]
    a3 = tower.elevator("A3")
    assert a3.serves(0) and a3.serves(20) and not a3.serves(5)
    assert tower.total_population == 1200
    assert tower.lobby_floors == (0,)
    assert tower.wing("A").keypad.resolve("*") == {"destination": 0}


def _base(**elevator):
    return {"floors": 5, "wings": [{"id": "A", "elevators": [{"id": "E1", **elevator}]}]}


def test_building_rejects_typos_and_bad_values():
    with pytest.raises(ConfigError, match="unknown settings"):
        building_from_dict(_base(capacitty=10))
    with pytest.raises(ConfigError, match="capacity"):
        building_from_dict(_base(capacity=0))
    with pytest.raises(ConfigError, match="at least two floors"):
        building_from_dict(_base(served_floors="3"))
    with pytest.raises(ConfigError, match="start_floor"):
        building_from_dict(_base(served_floors="1..4", start_floor=0))
    dup = {"floors": 5, "wings": [{"id": "A", "elevators": [{"id": "E1"}, {"id": "E1"}]}]}
    with pytest.raises(ConfigError, match="duplicate"):
        building_from_dict(dup)
    with pytest.raises(ConfigError, match="call_mode"):
        building_from_dict({"floors": 5, "wings": [{"id": "A", "call_mode": "voice", "elevators": [{}]}]})


def test_unreachable_floor_warns():
    b = building_from_dict({
        "floors": 6, "wings": [{"id": "A", "elevators": [{"id": "E1", "served_floors": "0..3"}]}],
        "floor_groups": [{"floors": "5", "population": 10}],
    })
    assert any("floor 5" in w for w in b.warnings)


def test_scenario_validation():
    with pytest.raises(ConfigError, match="duration_s"):
        scenario_from_dict({"traffic": {"per_min": 1}})
    with pytest.raises(ConfigError, match="per_min"):
        scenario_from_dict({"duration_s": 60, "traffic": {"model": "rates"}})
    assert scenario_from_dict({"duration_s": 60, "traffic": {}}).model == "population"
    with pytest.raises(ConfigError, match="not both"):
        scenario_from_dict({"duration_s": 60, "time_window": {"from": "08:00", "to": "09:00"}})
    s = scenario_from_dict({"time_window": {"from": "07:30", "to": "10:00"}})
    assert (s.window_start, s.duration_s, s.replications) == (27000, 9000, 30)
    with pytest.raises(ConfigError, match="destination"):
        scenario_from_dict({"duration_s": 60, "traffic": {"per_min": 1},
                            "keypad_behavior": {"special_codes": [{"code": "*", "probability": 0.1}]}})
    s = scenario_from_dict({"duration_s": 60, "traffic": {"per_min": 1, "mix": {"incoming": 3, "outgoing": 1}}})
    assert s.traffic.mix == (0.75, 0.25, 0.0)


def test_warns_when_no_single_elevator_connects_floors():
    b = building_from_dict({
        "floors": {"lowest": -1, "highest": 6},
        "wings": [{"id": "A", "elevators": [{"id": "low", "served_floors": "-1..3"},
                                            {"id": "high", "served_floors": "0,3..6"}]}],
        "floor_groups": [{"floors": "-1", "profile": "parking"}, {"floors": "0", "profile": "lobby"},
                         {"floors": "1..6", "population": 10}],
    })
    w = [x for x in b.warnings if "no single elevator connects" in x]
    assert len(w) == 1
    assert "-1,1..2 ↔ 4..6" in w[0]          # floor 0 is served by both, so it is fine

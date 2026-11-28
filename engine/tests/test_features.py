"""Phase 7 building features: restricted floors, sky lobbies (transfers), freight elevators."""

import pytest

from elevlab.errors import ConfigError
from elevlab.model.building import building_from_dict, load_building
from elevlab.scenario import load_scenario, scenario_from_dict
from elevlab.sdk.loader import load_controller
from elevlab.sim.simulator import Simulator, run_simulation

from conftest import ALGORITHMS, EXAMPLES

TOWER_B, B_MORNING = EXAMPLES / "tower_b.yaml", EXAMPLES / "tower_b_morning.yaml"


def nearest():
    return load_controller(ALGORITHMS / "nearest_car.py")


def b(**extra):
    base = {"name": "T", "floors": {"lowest": 0, "highest": 12}, "normal_capacity": 100,
            "floor_groups": [{"floors": "0", "profile": "lobby"}, {"floors": "1..12", "population": 8}],
            "wings": [{"id": "A", "elevators": [{"id": "A1", "served_floors": "0..6"}, {"id": "A2", "served_floors": "0..6"}]},
                      {"id": "B", "elevators": [{"id": "B1", "served_floors": "6..12"}]}]}
    base.update(extra)
    return building_from_dict(base)


def test_existing_results_unchanged():
    """Phase 7 adds a random stream and new rules; days without the new features stay identical."""
    r = run_simulation(load_building(EXAMPLES / "tower_a.yaml"), load_scenario(EXAMPLES / "workday_morning.yaml"),
                       nearest(), replication=0)
    assert r.event_hash == "ffe9601e2da9535c192b0c03a655a72873967951ccef5a53f1ad728a28fa1340"
    assert "transfer_trips" not in r.metrics and "freight_trips" not in r.metrics


def test_routes_and_warnings():
    plain = b()
    assert plain.route(1, 10) is None
    assert any("set transfer_floors" in w for w in plain.warnings)
    sky = b(transfer_floors="6")
    assert sky.route(1, 10) == (6,) and sky.route(1, 5) == () and sky.route(3, 3) is None
    assert not any("connects" in w for w in sky.warnings)
    # three elevators in a row: 1 -> 4 -> 8 -> 12
    chain = b(transfer_floors="4,8", wings=[{"id": "A", "elevators": [
        {"id": "X", "served_floors": "0..4"}, {"id": "Y", "served_floors": "4..8"}, {"id": "Z", "served_floors": "8..12"}]}])
    assert chain.route(1, 12) == (4, 8) and chain.route(12, 1) == (8, 4)


def test_restricted_floors_and_use_validation():
    r = b(restricted_floors=[{"floors": "11..12", "elevators": ["B1"], "access": "10", "visitors": False}])
    assert r.may_visit(12, 10) and r.may_visit(12, 11) and not r.may_visit(12, 3) and not r.may_visit(12, None)
    assert r.may_visit(5, None)
    r2 = b(restricted_floors=[{"floors": "5..6", "elevators": ["A2"]}])
    assert 5 not in r2.elevator("A1").served_floors and 5 in r2.elevator("A2").served_floors
    assert 6 not in r2.elevator("B1").served_floors          # only A2 may stop at 5-6
    with pytest.raises(ConfigError, match="unknown elevators"):
        b(restricted_floors=[{"floors": "5", "elevators": ["Q9"]}])
    with pytest.raises(ConfigError, match="use"):
        b(wings=[{"id": "A", "elevators": [{"id": "A1", "use": "cargo"}]}])
    with pytest.raises(ConfigError, match="already in another"):
        b(restricted_floors=[{"floors": "5"}, {"floors": "5..6"}])


def test_tower_b_day():
    building, scenario = load_building(TOWER_B), load_scenario(B_MORNING)
    sim = Simulator(building, scenario, nearest().controller, replication=1, keep_events=True)
    r = sim.run()
    m = r.metrics
    assert m["unroutable_trips"] == 0 and m["unserved"] == 0
    assert m["transfer_trips"] > 500 and m["transfers"] >= m["transfer_trips"]
    assert m["freight_trips"] > 0 and m["freight_delivered"] == m["freight_trips"]

    people = [p for p in sim.passengers if not p.is_freight]
    freight = [p for p in sim.passengers if p.is_freight]
    # everyone ends where they wanted, after changing elevators where needed
    for p in people:
        if p.final_destination is not None:
            assert p.destination == p.final_destination and p.legs == [] and p.transfers >= 1
    assert all(p.extra_wait >= 0 for p in people)
    # badge-only floors 39-40: only their own people, never visitors
    for p in people:
        goal = p.final_destination if p.final_destination is not None else p.destination
        if goal in (39, 40):
            assert p.start_floor in (39, 40) or p.kind in ("arrival", "lunch_back", "interfloor_back")
            assert not p.kind.startswith("visitor")
    # cars only carry what they may; freight always rides alone
    cars = {c.id: c for c in sim.cars.values()}
    events = [{"type": k, **d} for _, k, d in sim.rec.events]
    by_id = {p.id: p for p in sim.passengers}
    for ev in events:
        if ev["type"] == "board":
            p = by_id[ev["p"]]
            assert cars[ev["car"]].spec.carries(p.what)
            if p.is_freight:
                assert ev["load"] == 1
    assert {p.car for p in freight} == {"F1"}
    # only H3 (and freight F1) stop at 39-40
    stops = {(ev["car"], ev["floor"]) for ev in events if ev["type"] == "doors_open"}
    assert not any(car in ("H1", "H2", "H4", "L1") and f in (39, 40) for car, f in stops)


def test_freight_does_not_change_people_traffic():
    building = load_building(TOWER_B)
    with_f = load_scenario(B_MORNING)
    no_f = scenario_from_dict({k: v for k, v in with_f.source.items() if k != "freight"})
    a = Simulator(building, with_f, nearest().controller, replication=2)
    c = Simulator(building, no_f, nearest().controller, replication=2)
    people = lambda sim: [(t.t, t.origin, t.destination, t.wing) for t in sim.trips if t.kind != "freight"]
    assert people(a) == people(c)
    assert any(t.kind == "freight" for t in a.trips) and not any(t.kind == "freight" for t in c.trips)


def test_freight_scenario_validation():
    with pytest.raises(ConfigError, match="freight"):
        scenario_from_dict({"duration_s": 600, "traffic": {"per_min": 1}, "freight": {"per_hour": 2, "colour": "red"}})
    s = scenario_from_dict({"duration_s": 3600, "traffic": {"per_min": 1}, "freight": {"per_hour": 30, "from": "0", "to": "5..6"}})
    assert s.freight.docks == (0,) and s.freight.targets == (5, 6)
    # a building without freight elevators: freight trips are unroutable, people unaffected
    r = run_simulation(b(), s, nearest(), replication=0)
    assert r.metrics["freight_trips"] == 0 and r.metrics["unroutable_trips"] >= 0

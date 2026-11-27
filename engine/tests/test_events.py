import dataclasses

import pytest

from elevlab.errors import ConfigError
from elevlab.model.building import building_from_dict
from elevlab.scenario import load_scenario, scenario_from_dict
from elevlab.sim.simulator import Simulator, run_simulation

from conftest import ALGORITHMS, EXAMPLES
from elevlab.sdk.loader import load_controller


def nearest():
    return load_controller(ALGORITHMS / "nearest_car.py")


def two_wings():
    return building_from_dict({
        "floors": 10, "normal_capacity": 200,
        "wings": [{"id": "A", "call_mode": "keypad", "elevators": [{"id": "A1"}]},
                  {"id": "B", "call_mode": "up_down", "elevators": [{"id": "B1"}]}],
        "floor_groups": [{"floors": "0", "profile": "lobby", "population": 0},
                         {"floors": "1..9", "profile": "office", "population": "auto"}],
    })


def scenario(**extra):
    return scenario_from_dict({"time_window": {"from": "08:00", "to": "09:30"}, "seed": 11, **extra})


def test_scheduled_maintenance_takes_car_out_and_people_change_wing():
    events = [{"type": "out_of_service", "elevator": "A1", "from": "08:00", "to": "09:00"}]
    sim = Simulator(two_wings(), scenario(random_events=events), nearest().controller, keep_events=True)
    r = sim.run()
    window_end = 3600
    for t, kind, d in r.recorder.events:
        if kind == "board" and d["car"] == "A1":
            assert t >= window_end, "A1 carried someone during its maintenance window"
    assert any(kind == "changed_wing" for _, kind, _ in r.recorder.events)
    assert r.metrics["served"] == r.metrics["passengers"]
    assert r.metrics["breakdowns"] == 1


def test_random_breakdowns_evict_and_everyone_still_arrives(tower):
    sc = load_scenario(EXAMPLES / "workday_morning.yaml")
    stormy = dataclasses.replace(sc, events=scenario_from_dict({
        "time_window": {"from": "07:30", "to": "10:00"},
        "random_events": [{"type": "breakdown", "probability_per_hour": 1.0, "duration": "00:10"}],
    }).events)
    sim = Simulator(tower, stormy, nearest().controller, keep_events=True)
    r = sim.run()
    m = r.metrics
    assert m["breakdowns"] >= 5
    assert m["evictions"] > 0
    assert m["served"] + m["stranded"] == m["passengers"]
    for p in sim.passengers:
        if p.evictions and p.arrive_t is not None:
            alights = [d for t, k, d in r.recorder.events if k == "alight" and d["p"] == p.id]
            assert alights[-1]["floor"] == p.destination


def test_same_breakdowns_for_every_algorithm(tower):
    sc = load_scenario(EXAMPLES / "workday_morning.yaml")
    sc = dataclasses.replace(sc, events=scenario_from_dict({
        "duration_s": 10, "random_events": [{"type": "breakdown", "probability_per_hour": 0.5}]}).events)
    a = Simulator(tower, sc, nearest().controller, replication=3).service_events
    b = Simulator(tower, sc, load_controller(ALGORITHMS / "round_robin.py").controller, replication=3).service_events
    assert a == b and len(a) > 0


def test_unknown_elevator_in_events():
    with pytest.raises(ConfigError, match="unknown elevators"):
        run_simulation(two_wings(), scenario(random_events=[{"type": "out_of_service", "elevator": "Z9"}]), nearest())


def test_breakdown_hooks_called():
    from elevlab.sdk import Controller

    class Watcher(Controller):
        def setup(self, building, rng):
            self.log = []

        def on_breakdown(self, car, state):
            self.log.append(("down", car.id, car.in_service))

        def on_repair(self, car, state):
            self.log.append(("up", car.id, car.in_service))

        def on_tick(self, state):
            out = {}
            for call in state.pending_hall_calls():
                if call.eligible_cars:
                    out.setdefault(call.eligible_cars[0], []).append(__import__("elevlab.sdk", fromlist=["Command"]).Command.add_stop(call.floor))
            return out

    w = Watcher()
    events = [{"type": "out_of_service", "elevator": "B1", "from": "08:10", "to": "08:20"}]
    run_simulation(two_wings(), scenario(random_events=events), w)
    assert w.log == [("down", "B1", False), ("up", "B1", True)]

import pytest

from elevlab.errors import ControllerError
from elevlab.scenario import scenario_from_dict
from elevlab.sdk import Command, Controller
from elevlab.sdk.loader import load_controller_from_source
from elevlab.sim.simulator import Simulator, run_simulation

from conftest import ALGORITHMS, light_scenario, small_building
from elevlab.sdk.loader import load_controller


def nearest_car():
    return load_controller(ALGORITHMS / "nearest_car.py")


def test_light_traffic_everyone_served():
    r = run_simulation(small_building(), light_scenario(), nearest_car())
    m = r.metrics
    assert m["passengers"] > 20
    assert m["served"] == m["passengers"]
    assert m["wait_avg"] < 60
    assert m["rejected_commands"] == 0


@pytest.mark.parametrize("algorithm", ["nearest_car.py", "round_robin.py"])
def test_rules_are_enforced(tower, morning, algorithm):
    sim = Simulator(tower, morning, load_controller(ALGORITHMS / algorithm).controller, keep_events=True)
    r = sim.run()
    assigned = {}
    for t, kind, d in r.recorder.events:
        if kind == "assign":
            assigned[d["p"]] = d["car"]
        elif kind == "board":
            spec = tower.elevator(d["car"])
            assert d["load"] <= spec.capacity, "capacity exceeded"
            assert spec.serves(d["floor"]), "boarded at a floor the car doesn't serve"
            p = sim.passengers[d["p"]]
            assert spec.serves(p.destination), "boarded a car that can't reach the destination"
            if p.mode == "keypad":
                assert assigned[p.id] == d["car"], "keypad passenger took a car they weren't assigned"
        elif kind == "alight":
            assert d["floor"] == sim.passengers[d["p"]].destination
    for p in sim.passengers:
        if p.arrive_t is not None:
            assert p.spawn_t <= p.call_t <= p.board_t <= p.arrive_t
    assert r.metrics["served"] == r.metrics["passengers"]


def test_keypad_special_codes_and_typos(tower, morning):
    m = run_simulation(tower, morning, nearest_car()).metrics
    assert m["keypad_passengers"] > 0
    assert m["keypad_special_codes"] > 0
    assert m["keypad_cancels"] > 0          # typos -> Cancel -> retype
    assert m["keypad_invalid_entries"] == 0


def test_python_rule_overrides_yaml(tower, morning):
    code = '''
from elevlab.sdk import Controller
class WrongRules(Controller):           # default assign() only: run everything on keypads
    def resolve_code(self, code, call, state):
        return {"destination": 999}       # never matches what people want
'''
    import dataclasses
    all_keypad = dataclasses.replace(morning, call_mode_override={"A": "keypad", "B": "keypad"})
    m = run_simulation(tower, all_keypad, load_controller_from_source(code)).metrics
    assert m["keypad_invalid_entries"] > 0
    assert m["keypad_special_codes"] == 0   # every code was rejected by the Python rule
    assert m["served"] == m["passengers"]   # they retype the plain floor and still get there


def test_hybrid_mode_uses_keypad_only_on_lobby_and_basements():
    b = small_building(call_mode="hybrid")
    sim = Simulator(b, light_scenario(), nearest_car().controller)
    sim.run()
    for p in sim.passengers:
        assert p.mode == ("keypad" if p.origin <= 0 else "up_down")
    assert {p.mode for p in sim.passengers} == {"keypad", "up_down"}


def test_call_mode_override_and_live_switch():
    b = small_building(call_mode="keypad")
    sim = Simulator(b, light_scenario(call_mode_override={"A": "up_down"}), nearest_car().controller)
    sim.run()
    assert {p.mode for p in sim.passengers} == {"up_down"}

    sim = Simulator(b, light_scenario(), nearest_car().controller)
    while sim.t < 300:
        sim.step()
    sim.set_call_mode("A", "up_down")
    r = sim.run()
    early = {p.mode for p in sim.passengers if p.spawn_t < 290}
    late = {p.mode for p in sim.passengers if p.spawn_t > 301}
    assert early == {"keypad"} and late == {"up_down"}
    assert r.metrics["served"] == r.metrics["passengers"]


def test_invalid_commands_are_rejected_not_crashing():
    class Sloppy(Controller):
        def on_tick(self, state):
            return {"E1": Command.add_stop(99), "ghost": Command.add_stop(1), "E2": [Command.remove_stop(4)]}

        def assign(self, call, state):
            return "nope"

    b = small_building(call_mode="keypad")
    r = run_simulation(b, light_scenario(duration_s=120), Sloppy())
    assert r.metrics["rejected_commands"] > 0
    assert r.metrics["rejected_assignments"] > 0


def test_algorithm_errors_name_the_hook():
    class Broken(Controller):
        def on_tick(self, state):
            raise ValueError("boom")

    with pytest.raises(ControllerError, match=r"on_tick\(\) failed.*boom"):
        run_simulation(small_building(), light_scenario(), Broken())


def test_bad_return_type():
    class Lists(Controller):
        def on_tick(self, state):
            return [Command.add_stop(1)]

    with pytest.raises(ControllerError, match="must return"):
        run_simulation(small_building(), light_scenario(), Lists())


def test_unroutable_trips_are_counted():
    from elevlab.model.building import building_from_dict
    b = building_from_dict({
        "floors": 8,
        "wings": [{"id": "A", "elevators": [{"id": "low", "served_floors": "0..3"},
                                            {"id": "high", "served_floors": "4..7"}]}],
        "floor_groups": [{"floors": "1..7", "population": 10}],
    })
    m = run_simulation(b, light_scenario(), nearest_car()).metrics
    assert m["unroutable_trips"] > 0
    assert m["served"] == m["passengers"]


def test_default_controller_and_parking():
    class Parker(Controller):
        def on_car_idle(self, car, state):
            return {car.id: Command.park(5)} if car.floor != 5 else None

        def on_tick(self, state):
            out = {}
            for call in state.pending_hall_calls():
                out.setdefault(call.eligible_cars[0], []).append(Command.add_stop(call.floor))
            return out

    r = run_simulation(small_building(), light_scenario(), Parker())
    assert r.metrics["served"] == r.metrics["passengers"]
    # This naive controller sends cars to calls they can't take right away; the engine must
    # defer those stops instead of reopening the doors forever.
    assert r.metrics["empty_door_cycles"] < r.metrics["passengers"]


def test_no_open_close_loop_for_naive_algorithm(tower, morning):
    """Regression: an empty car at the lobby showing 'down' (stops below) while the algorithm keeps
    re-adding the lobby stop used to reopen forever (493 wasted door cycles)."""
    class FirstCar(Controller):
        def on_tick(self, state):
            out = {}
            for call in state.pending_hall_calls():
                if call.eligible_cars:
                    out.setdefault(call.eligible_cars[0], []).append(Command.add_stop(call.floor))
            return out

    sim = Simulator(tower, morning, FirstCar())
    r = sim.run()
    assert r.metrics["empty_door_cycles"] < 100
    assert sim.cars["B1"].carried > 150          # B1 does all of wing B's work alone, but keeps moving


def test_stress_finishes(tower, morning):
    import dataclasses
    stressed = dataclasses.replace(morning, stress_multiplier=1.6)
    r = run_simulation(tower, stressed, nearest_car())
    assert r.sim_time_s <= morning.duration_s + morning.drain_s + 1
    assert r.metrics["passengers"] > 800


def test_loader_errors():
    with pytest.raises(ControllerError, match="no class"):
        load_controller_from_source("x = 1")
    two = "from elevlab.sdk import Controller\nclass A(Controller): pass\nclass B(Controller): pass\n"
    with pytest.raises(ControllerError, match="several"):
        load_controller_from_source(two)
    assert load_controller_from_source(two + "CONTROLLER = B\n").controller.__class__.__name__ == "B"
    with pytest.raises(ControllerError, match="failed to load"):
        load_controller_from_source("def broken(:\n")

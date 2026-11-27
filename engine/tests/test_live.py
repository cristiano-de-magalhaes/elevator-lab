import json

import pytest

from elevlab import webapi
from elevlab.errors import ConfigError
from elevlab.live import LiveSession
from elevlab.model.building import load_building
from elevlab.scenario import load_scenario
from elevlab.sdk.loader import load_controller
from elevlab.sim.simulator import Simulator, run_simulation

from conftest import ALGORITHMS, EXAMPLES

TOWER = EXAMPLES / "tower_a.yaml"
MORNING = EXAMPLES / "workday_morning.yaml"


def session(interventions=None, replication=2):
    sim = Simulator(load_building(TOWER), load_scenario(MORNING),
                    load_controller(ALGORITHMS / "nearest_car.py").controller, replication=replication)
    return LiveSession(sim, interventions)


def play(s: LiveSession, chunk=300.0):
    frames, events, t = [], [], 0.0
    while True:
        t += chunk
        out = s.advance(t)
        frames += out["frames"]
        events += out["events"]
        if out["done"]:
            return frames, events, s.finish()


def test_replay_matches_the_batch_day():
    frames, _, r = play(session())
    batch_day = run_simulation(load_building(TOWER), load_scenario(MORNING),
                               load_controller(ALGORITHMS / "nearest_car.py"), replication=2)
    assert r.event_hash == batch_day.event_hash
    assert frames[0]["t"] == 0
    assert all(a["t"] < b["t"] for a, b in zip(frames, frames[1:]))
    assert all(len(f["c"]) == 6 for f in frames)
    assert any(f["w"] for f in frames)                      # people waiting at some point
    for f in frames:
        for car in f["c"]:
            assert -2 <= car[0] <= 29 and 0 <= car[1] <= 13 and car[2] in range(6)


def test_interventions_are_deterministic_and_change_the_day():
    ivs = [{"tick": 4000, "kind": "car_out", "car": "B1"},
           {"tick": 6000, "kind": "crowd", "n": 40, "origin": 0},
           {"tick": 7000, "kind": "call_mode", "wing": "B", "mode": "keypad"},
           {"tick": 20000, "kind": "car_back", "car": "B1"}]
    f1, ev1, r1 = play(session(ivs))
    _, _, r2 = play(session(ivs), chunk=777.0)               # different chunking, same day
    _, _, plain = play(session())
    assert r1.event_hash == r2.event_hash != plain.event_hash
    kinds = [e.get("what") for e in ev1 if e["kind"] == "intervention"]
    assert kinds == ["car_out", "crowd", "car_back"]           # call-mode changes show up as mode_changed
    assert any(e["kind"] == "mode_changed" and e["wing"] == "B" for e in ev1)
    assert r1.metrics["passengers"] >= plain.metrics["passengers"] + 30
    # B1 is out between tick 4000 (1000 s) and tick 20000 (5000 s)
    out_frames = [f for f in f1 if 1001 <= f["t"] <= 4999]
    assert out_frames and all(f["c"][3][2] == 5 for f in out_frames)


def test_rewind_by_restarting_gives_the_same_day():
    ivs = [{"tick": 8000, "kind": "car_out", "car": "A1"}]
    _, _, straight = play(session(ivs))
    s = session(ivs)
    s.run_to_tick(8000)                                      # what the browser does when you intervene
    assert s.sim.tick == 8000 and not s.sim.cars["A1"].in_service
    first = s.advance(s.sim.t + 1)
    assert any(e["kind"] == "intervention" and e["what"] == "car_out" for e in first["events"])
    assert all(e["t"] >= 8000 * s.sim.dt for e in first["events"])
    _, _, rewound = play(s)
    assert rewound.event_hash == straight.event_hash


def test_crowd_goes_to_given_floor():
    s = session([{"tick": 100, "kind": "crowd", "n": 25, "origin": 0, "destination": 20}])
    play(s)
    crowd = [p for p in s.sim.passengers if p.kind == "crowd"]
    assert len(crowd) == 25 and all(p.destination == 20 and p.arrive_t for p in crowd)


def test_bad_interventions():
    with pytest.raises(ConfigError, match="unknown intervention"):
        play(session([{"tick": 10, "kind": "earthquake"}]))
    with pytest.raises(ConfigError, match="unknown elevator"):
        play(session([{"tick": 10, "kind": "car_out", "car": "Z9"}]))


def test_web_api_live_flow():
    b, s, a = TOWER.read_text(), MORNING.read_text(), (ALGORITHMS / "nearest_car.py").read_text()
    start = json.loads(webapi.live_start(b, s, a, "nearest_car.py", 1, None, "[]", 0))
    assert start["ok"] and [w["id"] for w in start["layout"]["wings"]] == ["A", "B"]
    adv = json.loads(webapi.live_advance(600))
    assert adv["ok"] and adv["frames"] and adv["t"] >= 600 and not adv["done"]
    assert any(e["kind"] == "assign" and "keys" in e for e in adv["events"])   # keypad entries for the view
    plain = json.loads(webapi.live_result())["batch"]
    ivs = json.dumps([{"tick": 2400, "kind": "car_out", "car": "A3"}])
    json.loads(webapi.live_start(b, s, a, "nearest_car.py", 1, None, ivs, 2400))
    steered = json.loads(webapi.live_result())["batch"]
    assert steered["interventions"][0]["car"] == "A3"
    assert steered["run_id"] != plain["run_id"]
    assert plain["runs"][0]["replication"] == 1
    bad = json.loads(webapi.live_advance("x"))
    assert not bad["ok"]

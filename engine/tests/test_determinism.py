"""Same inputs + same seed => exactly the same simulation, anywhere."""

import dataclasses
import os
import subprocess
import sys

from elevlab.sim.simulator import Simulator, run_simulation

from conftest import ALGORITHMS, EXAMPLES, ROOT
from elevlab.sdk.loader import load_controller


def nearest():
    return load_controller(ALGORITHMS / "nearest_car.py")


def test_same_seed_same_run(tower, morning):
    a = run_simulation(tower, morning, nearest())
    b = run_simulation(tower, morning, nearest())
    assert a.event_hash == b.event_hash
    assert a.metrics == b.metrics


def test_different_seed_different_run(tower, morning):
    a = run_simulation(tower, morning, nearest(), seed=1)
    b = run_simulation(tower, morning, nearest(), seed=2)
    assert a.event_hash != b.event_hash


def test_same_traffic_for_every_algorithm_and_mode(tower, morning):
    """Common random numbers: algorithms and call modes face exactly the same people."""
    rr = load_controller(ALGORITHMS / "round_robin.py")
    t1 = Simulator(tower, morning, nearest().controller).trips
    t2 = Simulator(tower, morning, rr.controller).trips
    t3 = Simulator(tower, dataclasses.replace(morning, call_mode_override={"A": "up_down"}), rr.controller).trips
    assert t1 == t2 == t3


SCRIPT = f"""
import sys
sys.path.insert(0, {str(ROOT / 'engine')!r})
from elevlab.model.building import load_building
from elevlab.scenario import load_scenario
from elevlab.sdk.loader import load_controller
from elevlab.sim.simulator import run_simulation
r = run_simulation(load_building({str(EXAMPLES / 'tower_a.yaml')!r}),
                   load_scenario({str(EXAMPLES / 'morning_peak.yaml')!r}),
                   load_controller({str(ALGORITHMS / 'nearest_car.py')!r}))
print(r.event_hash)
"""


def test_independent_of_python_hash_randomization():
    hashes = set()
    for hash_seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        out = subprocess.run([sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, check=True)
        hashes.add(out.stdout.strip())
    assert len(hashes) == 1


POP_SCRIPT = SCRIPT.replace("morning_peak.yaml", "workday_morning.yaml").replace(
    "))\nprint(r.event_hash)", "), replication=7)\nprint(r.event_hash)")
assert "replication=7" in POP_SCRIPT and "workday_morning" in POP_SCRIPT


def test_population_model_independent_of_hash_randomization():
    hashes = set()
    for hash_seed in ("3", "4"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        out = subprocess.run([sys.executable, "-c", POP_SCRIPT], env=env, capture_output=True, text=True, check=True)
        hashes.add(out.stdout.strip())
    assert len(hashes) == 1

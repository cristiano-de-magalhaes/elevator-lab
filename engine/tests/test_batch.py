import json

from elevlab.batch import compare, run_batch
from elevlab.cli import main
from elevlab.model.building import load_building
from elevlab.scenario import load_scenario
from elevlab.sdk.loader import load_controller
from elevlab.sim.simulator import run_simulation

from conftest import ALGORITHMS, EXAMPLES

OFFICE = EXAMPLES / "small_office.yaml"
QUICK = EXAMPLES / "quick_test.yaml"


def test_batch_is_independent_of_worker_count():
    b, s = load_building(OFFICE), load_scenario(QUICK)
    algo = load_controller(ALGORITHMS / "nearest_car.py")
    one = run_batch(b, s, algo, replications=4, workers=1)
    two = run_batch(b, s, algo, replications=4, workers=2)
    assert [r["event_hash"] for r in one["runs"]] == [r["event_hash"] for r in two["runs"]]
    assert one["score"] == two["score"] and one["run_id"] == two["run_id"]
    assert len({r["event_hash"] for r in one["runs"]}) == 4          # four different days


def test_replication_can_be_rerun_alone():
    b, s = load_building(OFFICE), load_scenario(QUICK)
    algo = load_controller(ALGORITHMS / "nearest_car.py")
    batch = run_batch(b, s, algo, replications=3, workers=1)
    alone = run_simulation(b, s, load_controller(ALGORITHMS / "nearest_car.py"), replication=2)
    assert alone.event_hash == batch["runs"][2]["event_hash"]


def test_population_batch_and_compare(tower):
    s = load_scenario(EXAMPLES / "workday_morning.yaml")
    nearest = run_batch(tower, s, load_controller(ALGORITHMS / "nearest_car.py"), replications=3, workers=1)
    rr = run_batch(tower, s, load_controller(ALGORITHMS / "round_robin.py"), replications=3, workers=1)
    assert nearest["score"]["n"] == 3 and nearest["profiles_hash"]
    c = compare([nearest, rr])
    assert [row["algorithm"] for row in c["ranking"]] == ["Nearest car", "Round robin"]
    vs = c["ranking"][1]["vs_first"]["score"]
    assert vs["mean"] < 0 and vs["n"] == 3


def test_cli_batch_and_compare(tmp_path, capsys):
    out = tmp_path / "b.json"
    assert main(["batch", str(OFFICE), str(QUICK), str(ALGORITHMS / "nearest_car.py"), "-n", "3", "-j", "1",
                 "--json", str(out)]) == 0
    text = capsys.readouterr().out
    assert "Score (comfort_first)" in text and "95% CI" in text
    assert json.loads(out.read_text())["replications"] == 3
    assert main(["compare", str(OFFICE), str(QUICK), str(ALGORITHMS / "nearest_car.py"),
                 str(ALGORITHMS / "round_robin.py"), "-n", "3", "-j", "1", "--score-profile", "energy_saver"]) == 0
    assert "paired" in capsys.readouterr().out
    assert main(["profiles"]) == 0
    assert "residential" in capsys.readouterr().out

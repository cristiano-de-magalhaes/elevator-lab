import json

import pytest

from elevlab import webapi
from elevlab.batch import run_batch
from elevlab.cli import main
from elevlab.errors import ConfigError
from elevlab.leaderboard import leaderboard, rescore
from elevlab.model.building import load_building
from elevlab.scenario import load_scenario, scenario_from_dict
from elevlab.sdk.loader import load_controller

from conftest import ALGORITHMS, EXAMPLES

OFFICE, QUICK = EXAMPLES / "small_office.yaml", EXAMPLES / "quick_test.yaml"


def batch(algo, n, **kw):
    return run_batch(load_building(OFFICE), kw.pop("scenario", load_scenario(QUICK)),
                     load_controller(ALGORITHMS / algo), replications=n, workers=1, **kw)


def test_days_hash_ignores_name_replications_and_score():
    base = {"duration_s": 600, "traffic": {"per_min": 5}, "seed": 1}
    a = scenario_from_dict(base)
    b = scenario_from_dict({**base, "name": "renamed", "replications": 99, "score_profile": "energy_saver", "seed": 7})
    c = scenario_from_dict({**base, "stress_multiplier": 1.5})
    assert a.days_hash == b.days_hash != c.days_hash
    assert a.config_hash != b.config_hash


def test_rescore_changes_scores_not_days():
    b = batch("nearest_car.py", 3)
    r = rescore(b, "energy_saver")
    assert r["score_profile"] == "energy_saver" and r["score"] != b["score"]
    assert [x["event_hash"] for x in r["runs"]] == [x["event_hash"] for x in b["runs"]]
    assert r["run_id"] == b["run_id"] and r["benchmark_id"] == b["benchmark_id"]


def test_leaderboard_merges_days_and_ranks_on_common_days():
    near_a, near_b = batch("nearest_car.py", 2), batch("nearest_car.py", 4)   # same version, 2 then 4 days
    rr = batch("round_robin.py", 3)
    assert near_a["benchmark_id"] == near_b["benchmark_id"] == rr["benchmark_id"]
    board = leaderboard([near_a, near_b, rr])
    assert board["common_days"] == 3 and board["conflicts"] == 0
    names = [r["algorithm"] for r in board["rows"]]
    assert sorted(names) == ["Nearest car", "Round robin"]
    near = next(r for r in board["rows"] if r["algorithm"] == "Nearest car")
    assert near["days"] == 4 and near["score"]["n"] == 3 and near["score_all_days"]["n"] == 4
    assert board["rows"][0]["vs_leader"] is None and board["rows"][1]["vs_leader"]["n"] == 3


def test_leaderboard_refuses_mixed_benchmarks():
    other = batch("nearest_car.py", 2, seed=99)
    with pytest.raises(ConfigError, match="different benchmarks"):
        leaderboard([batch("nearest_car.py", 2), other])


def test_web_api_and_cli(tmp_path, capsys):
    b1, b2 = batch("nearest_car.py", 3), batch("round_robin.py", 3)
    out = json.loads(webapi.leaderboard(json.dumps([b1, b2]), "peak_throughput"))
    assert out["ok"] and out["board"]["score_profile"] == "peak_throughput"
    text = json.loads(webapi.score_profile_text("comfort_first"))["text"]
    assert "wait_avg" in text
    custom = text.replace("name: comfort_first", "name: my_profile")
    assert json.loads(webapi.check_score_profile(custom))["name"] == "my_profile"
    assert json.loads(webapi.rescore(json.dumps(b1), custom))["batch"]["score_profile"] == "my_profile"
    assert not json.loads(webapi.check_score_profile("metrics: [{metric: nope, target: 1, worst: 0}]"))["ok"]
    f1, f2 = tmp_path / "a.json", tmp_path / "b.json"
    f1.write_text(json.dumps(b1))
    f2.write_text(json.dumps({"comparison": {}, "batches": [b2]}))
    assert main(["leaderboard", str(f1), str(f2)]) == 0
    printed = capsys.readouterr().out
    assert "Nearest car" in printed and "Round robin" in printed and "leader" in printed

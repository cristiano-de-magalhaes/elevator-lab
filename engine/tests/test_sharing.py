"""Sharing through the repository: inbox bundles -> shared/ files, official benchmarks."""

import json
import shutil

import pytest

from elevlab.batch import run_batch
from elevlab.bench import plan, run_benchmarks
from elevlab.cli import main
from elevlab.model.building import load_building
from elevlab.scenario import load_scenario
from elevlab.sdk.loader import load_controller
from elevlab.sharing import (BundleError, known_run_ids, library_items, result_items, slugify, text_hash,
                             unpack_bundle, unpack_inbox)

from conftest import ALGORITHMS, EXAMPLES

NEW_ALGO = '''from elevlab.sdk import Controller

class Lazy(Controller):
    name = "Lazy nearest"
'''


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "examples").mkdir()
    (tmp_path / "algorithms").mkdir()
    for f in ("small_office.yaml", "quick_test.yaml"):
        shutil.copy(EXAMPLES / f, tmp_path / "examples" / f)
    shutil.copy(ALGORITHMS / "nearest_car.py", tmp_path / "algorithms" / "nearest_car.py")
    (tmp_path / "benchmarks.yaml").write_text(
        "benchmarks:\n  - building: examples/small_office.yaml\n    scenario: examples/quick_test.yaml\n    replications: 2\n")
    return tmp_path


def office_result(algo_file="nearest_car.py", n=2):
    return run_batch(load_building(EXAMPLES / "small_office.yaml"), load_scenario(EXAMPLES / "quick_test.yaml"),
                     load_controller(ALGORITHMS / algo_file), replications=n, workers=1)


def bundle(items, author="Ana"):
    return {"format": "elevlab-bundle", "version": 1, "exported": "2026-11-28T10:00:00Z", "author": author, "items": items}


def test_library_items_ids_and_kinds(repo):
    items = {i["id"]: i for i in library_items(repo)}
    assert items["lib:small_office"]["kind"] == "building"
    assert items["lib:quick_test"]["kind"] == "scenario"
    assert items["lib:nearest_car"]["kind"] == "algorithm"
    assert slugify("Directional nearest v2!") == "directional_nearest_v2"


def test_unpack_writes_items_and_maps_result_ids(repo):
    b = office_result()
    building = (EXAMPLES / "small_office.yaml").read_text()
    r = unpack_bundle(bundle([
        {"id": "u1", "kind": "building", "name": "Office copy", "text": building},          # same text as the library
        {"id": "u2", "kind": "algorithm", "name": "Lazy", "text": NEW_ALGO},
        {"id": "u3", "kind": "result", "name": "x", "data": {"type": "batch", "batch": b, "building_id": "u1",
                                                            "scenario_id": "lib:quick_test", "algorithm_ids": ["u2"]}},
        {"id": "u4", "kind": "result", "name": "dup", "data": {"type": "batch", "batch": b}},  # same run twice
    ]), repo)
    assert r.unchanged == ["examples/small_office.yaml"]
    assert "shared/algorithms/lazy_nearest.py" in r.written
    assert (repo / "shared/algorithms/lazy_nearest.py").read_text() == NEW_ALGO
    data = json.loads((repo / f"shared/results/{b['run_id']}.json").read_text())
    assert data["building_id"] == "lib:small_office"
    assert data["scenario_id"] == "lib:quick_test"
    assert data["algorithm_ids"] == ["lib:shared:algorithm:lazy_nearest"]
    assert data["published_by"] == "Ana" and data["ran_on"] == "browser"
    assert r.skipped == [f"shared/results/{b['run_id']}.json"]
    ids = {i["id"] for i in library_items(repo)}
    assert "lib:shared:algorithm:lazy_nearest" in ids
    assert [x["id"] for x in result_items(repo)] == [f"lib:result:{b['run_id']}"]
    assert known_run_ids(repo) == {b["run_id"]}

    again = unpack_bundle(bundle([{"id": "z", "kind": "result", "name": "x", "data": {"type": "batch", "batch": b}}]), repo)
    assert again.written == [] and len(again.skipped) == 1


def test_comparison_is_split_per_algorithm(repo):
    a, b = office_result("nearest_car.py"), office_result("round_robin.py")
    r = unpack_bundle(bundle([{"id": "c", "kind": "result", "name": "cmp",
                               "data": {"type": "comparison", "comparison": {}, "batches": [a, b],
                                        "algorithm_ids": ["lib:nearest_car", "lib:round_robin"]}}]), repo)
    assert sorted(r.written) == sorted(f"shared/results/{x['run_id']}.json" for x in (a, b))
    d = json.loads((repo / f"shared/results/{b['run_id']}.json").read_text())
    assert d["type"] == "batch" and d["algorithm_ids"] == ["lib:round_robin"]


def test_bad_items_reject_the_whole_bundle(repo):
    with pytest.raises(BundleError, match="algorithm 'Broken'"):
        unpack_bundle(bundle([{"id": "a", "kind": "algorithm", "name": "Ok", "text": NEW_ALGO},
                              {"id": "b", "kind": "algorithm", "name": "Broken", "text": "def nope(:\n"}]), repo)
    assert not (repo / "shared").exists()                      # nothing written
    with pytest.raises(BundleError, match="building"):
        unpack_bundle(bundle([{"id": "a", "kind": "building", "name": "B", "text": "name: B\nwings: []\n"}]), repo)
    with pytest.raises(BundleError, match="not an Elevator Lab bundle"):
        unpack_bundle({"items": []}, repo)


def test_inbox_unpacks_and_rejects(repo):
    inbox = repo / "inbox"
    inbox.mkdir()
    (inbox / "good.elevlab.json").write_text(json.dumps(bundle([{"id": "a", "kind": "algorithm", "name": "L", "text": NEW_ALGO}])))
    (inbox / "bad.elevlab.json").write_text("{not json")
    reports, rejected = unpack_inbox(repo)
    assert [r.source for r in reports] == ["good.elevlab.json"]
    assert rejected[0][0] == "bad.elevlab.json"
    assert not (inbox / "good.elevlab.json").exists()
    assert (inbox / "rejected" / "bad.elevlab.json").exists()
    assert "not valid JSON" in (inbox / "rejected" / "bad.elevlab.json.error.txt").read_text()
    assert main(["inbox", "--root", str(repo)]) == 0             # empty inbox is fine


def test_bench_runs_missing_only_and_matches_plan(repo, capsys):
    (repo / "shared" / "algorithms").mkdir(parents=True)
    (repo / "shared" / "algorithms" / "lazy.py").write_text(NEW_ALGO)
    tasks = plan(repo, repo / "benchmarks.yaml")
    assert [t.algorithm for t in tasks] == ["algorithms/nearest_car.py", "shared/algorithms/lazy.py"]
    assert not any(t.done for t in tasks)

    r = run_benchmarks(repo, repo / "benchmarks.yaml", workers=1, log=lambda *a: None)
    assert r["ran"] == 2 and not r["failed"]
    data = json.loads((repo / f"shared/results/{tasks[0].run_id}.json").read_text())
    assert data["batch"]["run_id"] == tasks[0].run_id
    assert data["batch"]["algorithm_hash"] == text_hash((repo / "algorithms/nearest_car.py").read_text())
    assert data["algorithm_ids"] == ["lib:nearest_car"] and data["building_id"] == "lib:small_office"
    assert data["ran_on"] in ("cli", "github-actions")
    # same numbers as a plain batch run of the same thing
    assert data["batch"]["runs"][1]["event_hash"] == office_result()["runs"][1]["event_hash"]

    assert all(t.done for t in plan(repo, repo / "benchmarks.yaml"))
    assert main(["bench", "--root", str(repo), "-j", "1"]) == 0
    assert "2 already published, 0 to run" in capsys.readouterr().out


def test_bench_skips_broken_algorithm(repo):
    (repo / "algorithms" / "broken.py").write_text("raise RuntimeError('boom')\n")
    r = run_benchmarks(repo, repo / "benchmarks.yaml", workers=1, log=lambda *a: None)
    assert r["ran"] == 1 and r["failed"][0][0] == "algorithms/broken.py"

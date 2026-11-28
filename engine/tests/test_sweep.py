"""Parameter sweeps."""

import json

import pytest

from elevlab import webapi
from elevlab.cli import main
from elevlab.errors import ConfigError
from elevlab.sweep import expand, parse_path, run_sweep, set_path, sweep_table

from conftest import EXAMPLES, ROOT

B = {"name": "T", "floors": {"lowest": 0, "highest": 8}, "normal_capacity": 50,
     "floor_groups": [{"floors": "0", "profile": "lobby"}, {"floors": "1..8", "population": 6}],
     "wings": [{"id": "A", "elevators": [{"id": "A1", "capacity": 8}, {"id": "A2", "capacity": 8}]},
               {"id": "B", "elevators": [{"id": "B1", "capacity": 6}]}]}
S = {"duration_s": 900, "traffic": {"per_min": 4}, "seed": 3, "replications": 2}


def test_paths():
    assert parse_path("scenario.stress_multiplier") == ("scenario", [("key", "stress_multiplier")])
    root, toks = parse_path("building.elevators[*].capacity")
    assert toks[:2] == [("key", "wings"), ("all", None)]
    doc = json.loads(json.dumps(B))
    assert set_path(doc, parse_path("building.wings[A].elevators[*].capacity")[1], 13, "p") == 2
    assert [e["capacity"] for e in doc["wings"][0]["elevators"]] == [13, 13] and doc["wings"][1]["elevators"][0]["capacity"] == 6
    # an elevator id in any wing (the other wings simply don't have it); a missing id is still an error
    assert set_path(doc, parse_path("building.elevators[B1].speed_mps")[1], 4.0, "p") == 1
    assert doc["wings"][1]["elevators"][0]["speed_mps"] == 4.0
    with pytest.raises(ConfigError, match="matched nothing"):
        set_path(doc, parse_path("building.elevators[Z9].speed_mps")[1], 4.0, "p")
    with pytest.raises(ConfigError, match="no item with id"):
        set_path(doc, parse_path("building.wings[Q].elevator_count")[1], 2, "p")
    set_path(doc, parse_path("building.wings[B].elevator_count")[1], 3, "p")
    assert [e["id"] for e in doc["wings"][1]["elevators"]] == ["B1", "B2", "B3"]
    set_path(doc, parse_path("building.wings[A].elevator_count")[1], 1, "p")
    assert [e["id"] for e in doc["wings"][0]["elevators"]] == ["A1"]
    set_path(doc, parse_path("building.defaults.speed_mps")[1], 4.0, "p")     # creates missing mappings
    assert doc["defaults"]["speed_mps"] == 4.0
    for bad in ("stress", "other.x", "building.wings[A]", "building.wings[Z].capacity"):
        with pytest.raises(ConfigError):
            set_path(json.loads(json.dumps(B)), parse_path(bad)[1], 1, bad)


def test_expand_checks_every_point():
    pts = expand(B, S, [{"set": "building.wings[A].elevator_count", "values": [1, 2]},
                        {"set": "scenario.stress_multiplier", "label": "stress", "values": [1, 2]}])
    assert [p["values"] for p in pts] == [[1, 1], [1, 2], [2, 1], [2, 2]]
    assert pts[1]["label"] == "elevator_count = 1, stress = 2"
    with pytest.raises(ConfigError, match="capacity = 0"):
        expand(B, S, [{"set": "building.elevators[*].capacity", "values": [4, 0]}])


def test_run_sweep_and_webapi(tmp_path):
    spec = {"name": "t", "building": str(EXAMPLES / "small_office.yaml"), "scenario": str(EXAMPLES / "quick_test.yaml"),
            "algorithms": [str(ROOT / "algorithms/nearest_car.py")], "replications": 2,
            "vary": [{"set": "building.elevators[*].capacity", "values": [4, 12]}]}
    r = run_sweep(spec, tmp_path, workers=1)
    assert r["type"] == "sweep" and len(r["points"]) == 2 and r["algorithms"] == ["Nearest car"]
    rows = sweep_table(r)
    assert [x["values"] for x in rows] == [[4], [12]]
    # same seed at every point; the cars differ, so outcomes do
    a, b = (p["batches"][0] for p in r["points"])
    assert a["scenario_days_hash"] == b["scenario_days_hash"] and a["benchmark_id"] != b["benchmark_id"]
    again = json.loads(webapi.sweep_table(json.dumps(r), "energy_saver"))
    assert again["ok"] and again["rows"][0]["score"]["mean"] != rows[0]["score"]["mean"]
    pts = json.loads(webapi.sweep_points((EXAMPLES / "small_office.yaml").read_text(), (EXAMPLES / "quick_test.yaml").read_text(),
                                         json.dumps(spec["vary"])))
    assert pts["ok"] and len(pts["points"]) == 2 and pts["points"][1]["building"]["wings"][0]["elevators"][0]["capacity"] == 12


def test_cli_sweep(tmp_path, capsys):
    f = tmp_path / "s.yaml"
    f.write_text(f"""name: t
building: {EXAMPLES / 'small_office.yaml'}
scenario: {EXAMPLES / 'quick_test.yaml'}
algorithms: [{ROOT / 'algorithms/round_robin.py'}]
replications: 1
vary:
  - {{ set: scenario.stress_multiplier, label: stress, values: [1, 2] }}
""")
    out = tmp_path / "o.json"
    assert main(["sweep", str(f), "-j", "1", "--json", str(out)]) == 0
    text = capsys.readouterr().out
    assert "stress" in text and "Round robin" in text
    assert json.loads(out.read_text())["vary"][0]["label"] == "stress"

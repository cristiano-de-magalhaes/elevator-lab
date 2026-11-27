import json

from elevlab.cli import main

from conftest import ALGORITHMS, EXAMPLES


def test_run_prints_kpis_and_writes_files(tmp_path, capsys):
    out_json, out_events = tmp_path / "r.json", tmp_path / "e.jsonl"
    code = main(["run", str(EXAMPLES / "small_office.yaml"), str(EXAMPLES / "quick_test.yaml"),
                 str(ALGORITHMS / "nearest_car.py"), "--json", str(out_json), "--events", str(out_events),
                 "--per-floor"])
    assert code == 0
    text = capsys.readouterr().out
    assert "Waiting time" in text and "Nearest car" in text
    data = json.loads(out_json.read_text())
    assert data["metrics"]["served"] == data["metrics"]["passengers"] > 0
    assert len(out_events.read_text().splitlines()) == data["event_count"]


def test_validate_and_keypad(capsys):
    assert main(["validate", str(EXAMPLES / "tower_a.yaml"), str(EXAMPLES / "morning_peak.yaml")]) == 0
    assert "OK" in capsys.readouterr().out
    assert main(["keypad", "-", "2", "Confirm"]) == 0
    assert "floor -2" in capsys.readouterr().out


def test_errors_are_friendly(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("floors: 5\nwings: [{id: A, elevators: [{capacitty: 3}]}]\n")
    assert main(["validate", str(bad)]) == 2
    assert "unknown settings" in capsys.readouterr().err

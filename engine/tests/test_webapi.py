"""The browser API must give exactly what the CLI gives."""

import json

from elevlab import webapi
from elevlab.batch import run_batch
from elevlab.model.building import load_building
from elevlab.scenario import load_scenario
from elevlab.sdk.loader import load_controller

from conftest import ALGORITHMS, EXAMPLES


def test_info_and_validate():
    info = json.loads(webapi.info())
    assert info["ok"] and "office" in {p["name"] for p in info["usage_profiles"]}
    assert "comfort_first" in info["score_profiles"]
    v = json.loads(webapi.validate((EXAMPLES / "tower_a.yaml").read_text(),
                                   (EXAMPLES / "workday_morning.yaml").read_text()))
    assert v["ok"] and v["building"]["total_population"] == 1200
    assert v["scenario"]["model"] == "population"
    floor1 = next(f for f in v["building"]["floors"] if f["floor"] == 1)
    assert floor1["profile"] == "restaurant" and "A1" in floor1["served_by"]
    bad = json.loads(webapi.validate("floors: 5\nwings: [{elevators: [{capacitty: 2}]}]"))
    assert not bad["ok"] and "unknown settings" in bad["error"] and bad["trace"] is None


def test_worker_flow_matches_cli_batch():
    btext = (EXAMPLES / "tower_a.yaml").read_text()
    stext = (EXAMPLES / "workday_morning.yaml").read_text()
    code = (ALGORITHMS / "nearest_car.py").read_text()
    results = []
    for i in range(3):
        r = json.loads(webapi.run_replication(btext, stext, code, "nearest_car.py", i))
        assert r["ok"], r
        results.append(r["result"])
    out = json.loads(webapi.summarize(json.dumps(results), btext, stext, results[0]["algorithm_name"],
                                      results[0]["algorithm_hash"]))
    assert out["ok"], out
    browser = out["batch"]
    cli = run_batch(load_building(EXAMPLES / "tower_a.yaml"), load_scenario(EXAMPLES / "workday_morning.yaml"),
                    load_controller(ALGORITHMS / "nearest_car.py"), replications=3, workers=1)
    assert browser["run_id"] == cli["run_id"]
    assert browser["score"] == cli["score"]
    assert [r["event_hash"] for r in browser["runs"]] == [r["event_hash"] for r in cli["runs"]]


def test_algorithm_errors_are_reported():
    r = json.loads(webapi.check_algorithm("x = 1", "mine.py"))
    assert not r["ok"] and "no class" in r["error"]
    r = json.loads(webapi.check_algorithm((ALGORITHMS / "round_robin.py").read_text()))
    assert r["ok"] and r["name"] == "Round robin"


def test_browser_path_never_needs_multiprocessing():
    """Pyodide has no multiprocessing: the web API must not import it (regression)."""
    import subprocess
    import sys
    from conftest import ROOT
    script = f"""
import sys, json
sys.path.insert(0, {str(ROOT / 'engine')!r})
from elevlab import webapi
b = open({str(EXAMPLES / 'small_office.yaml')!r}).read()
s = open({str(EXAMPLES / 'quick_test.yaml')!r}).read()
a = open({str(ALGORITHMS / 'nearest_car.py')!r}).read()
r = json.loads(webapi.run_replication(b, s, a, 'nearest_car.py', 0))['result']
out = json.loads(webapi.summarize(json.dumps([r]), b, s, r['algorithm_name'], r['algorithm_hash']))
cmp = json.loads(webapi.compare_batches(json.dumps([out['batch'], out['batch']])))
assert out['ok'] and cmp['ok'], (out, cmp)
bad = sorted(m for m in sys.modules if m.startswith(('multiprocessing', '_multiprocessing', 'concurrent.futures.process')))
print(','.join(bad))
"""
    out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == ""


def test_hash_is_the_same_for_yaml_and_browser_json():
    """The browser re-serialises YAML through JavaScript, where 1.0 becomes 1."""
    from elevlab.scenario import scenario_from_dict
    from elevlab.util import yaml_load
    text = (EXAMPLES / "workday_morning.yaml").read_text()
    as_python = yaml_load(text)
    as_js = json.loads(json.dumps(as_python).replace("1.0", "1"))   # what JSON.stringify produces
    assert as_js["stress_multiplier"] == 1 and isinstance(as_js["stress_multiplier"], int)
    assert scenario_from_dict(as_python).config_hash == scenario_from_dict(as_js).config_hash

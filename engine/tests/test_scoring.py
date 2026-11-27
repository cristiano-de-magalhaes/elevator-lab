import pytest

from elevlab.errors import ConfigError
from elevlab.scoring.score_profile import MetricRule, load_score_profile, score_profile_from_dict
from elevlab.scoring.stats import paired_difference, summarize, t95


def test_metric_points_linear_and_clamped():
    r = MetricRule("wait_avg", target=20, worst=120, weight=1)
    assert r.points(10) == 100 and r.points(20) == 100
    assert r.points(70) == 50
    assert r.points(500) == 0 and r.points(None) == 0
    higher_better = MetricRule("served", target=100, worst=0, weight=1)
    assert higher_better.points(75) == 75


def test_profile_weights_penalties_and_custom_python():
    p = score_profile_from_dict({
        "name": "t",
        "metrics": [{"metric": "wait_avg", "target": 0, "worst": 100, "weight": 3},
                    {"metric": "ttd_avg", "target": 0, "worst": 100, "weight": 1}],
        "penalties": [{"metric": "unserved", "per_unit": 2}],
    })
    s = p.score({"wait_avg": 50, "ttd_avg": 100, "unserved": 5})
    assert s["parts"] == {"wait_avg": 50, "ttd_avg": 0}
    assert s["score"] == pytest.approx(37.5 - 10)
    custom = score_profile_from_dict({
        "metrics": [{"metric": "wait_avg", "target": 0, "worst": 100}],
        "custom_python": "def score(metrics, base):\n    return base - 1 * metrics['stranded']\n",
    })
    assert custom.score({"wait_avg": 0, "stranded": 3})["score"] == 97


def test_profile_errors_and_builtins():
    with pytest.raises(ConfigError, match="unknown metric"):
        score_profile_from_dict({"metrics": [{"metric": "happiness", "target": 1, "worst": 0}]})
    with pytest.raises(ConfigError, match="differ"):
        score_profile_from_dict({"metrics": [{"metric": "wait_avg", "target": 5, "worst": 5}]})
    with pytest.raises(ConfigError, match="score\\(metrics, base\\)"):
        score_profile_from_dict({"metrics": [{"metric": "wait_avg", "target": 0, "worst": 1}],
                                 "custom_python": "x = 1"})
    for name in ("comfort_first", "energy_saver", "peak_throughput"):
        assert load_score_profile(name).name == name
    with pytest.raises(ConfigError, match="unknown score profile"):
        load_score_profile("nope")


def test_summary_statistics():
    s = summarize([1, 2, 3, 4, 5])
    assert s["mean"] == 3 and s["n"] == 5
    half = t95(4) * s["sd"] / 5 ** 0.5
    assert s["ci_low"] == pytest.approx(3 - half, abs=1e-3)
    assert summarize([])["mean"] is None
    assert summarize([7])["ci_low"] is None


def test_paired_difference_detects_consistent_gain():
    a = [50, 60, 40, 70, 55, 65]           # very different days...
    b = [x + 2 for x in a]                 # ...but b is always 2 points better
    d = paired_difference(a, b)
    assert d["mean"] == 2 and d["significant"] and d["wins"] == 6

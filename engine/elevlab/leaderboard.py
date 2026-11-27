"""Re-scoring stored results and ranking algorithms on a benchmark.

Batches keep every day's raw metrics, so any score profile can be applied later without
re-simulating. A *benchmark* is (engine, building, day-shaping scenario settings, usage profiles,
seed): every batch with the same `benchmark_id` simulated the same days, so their algorithms can be
compared day by day (paired), even if one ran 10 days and another 50.
"""

from __future__ import annotations

from .errors import ConfigError
from .scoring.score_profile import ScoreProfile, load_score_profile
from .scoring.stats import paired_difference, summarize


def _profile(spec) -> ScoreProfile:
    return spec if isinstance(spec, ScoreProfile) else load_score_profile(spec)


def rescore(batch: dict, profile) -> dict:
    """The same batch scored with another profile (scores, parts, best/worst day)."""
    prof = _profile(profile)
    runs = []
    for r in batch["runs"]:
        s = prof.score(r["metrics"])
        runs.append({**r, "score": s["score"], "parts": s["parts"], "penalty": s["penalty"]})
    return {
        **batch,
        "runs": runs,
        "score_profile": prof.name,
        "score_profile_hash": prof.config_hash,
        "score": summarize([r["score"] for r in runs]),
        "score_parts": {k: summarize([r["parts"][k] for r in runs]) for k in (runs[0]["parts"] if runs else {})},
        "best_replication": max(runs, key=lambda r: r["score"])["replication"] if runs else None,
        "worst_replication": min(runs, key=lambda r: r["score"])["replication"] if runs else None,
    }


def leaderboard(batches: list[dict], profile=None) -> dict:
    """Rank the algorithm versions found in `batches` (all from one benchmark).

    Several batches of the same algorithm version are merged by day. Ranking uses only the days
    every entry has (so everyone is judged on the same days); each entry's own total is shown too.
    """
    if not batches:
        raise ConfigError("leaderboard: no results")
    ids = {b.get("benchmark_id") for b in batches}
    if len(ids) != 1 or None in ids:
        raise ConfigError("leaderboard: results come from different benchmarks (building, scenario, seed or engine differ)")
    prof = _profile(profile or batches[0]["score_profile"])

    entries: dict[str, dict] = {}
    conflicts = 0
    for b in batches:
        e = entries.setdefault(b["algorithm_hash"], {"algorithm": b["algorithm"], "algorithm_hash": b["algorithm_hash"],
                                                     "days": {}, "results": []})
        e["results"].append(b.get("run_id"))
        for r in b["runs"]:
            known = e["days"].get(r["replication"])
            if known and known["event_hash"] != r["event_hash"]:
                conflicts += 1          # same day, different outcome: shouldn't happen
                continue
            e["days"][r["replication"]] = r
    for e in entries.values():
        for rep, r in e["days"].items():
            e["days"][rep] = {**r, "score": prof.score(r["metrics"])["score"]}

    common = sorted(set.intersection(*(set(e["days"]) for e in entries.values())))
    rows = []
    for e in entries.values():
        own = [e["days"][d]["score"] for d in sorted(e["days"])]
        on_common = [e["days"][d]["score"] for d in common]
        rows.append({
            "algorithm": e["algorithm"], "algorithm_hash": e["algorithm_hash"], "results": e["results"],
            "days": len(e["days"]), "score": summarize(on_common), "score_all_days": summarize(own),
            "wait_avg": summarize([e["days"][d]["metrics"].get("wait_avg") for d in common]),
            "wait_p95": summarize([e["days"][d]["metrics"].get("wait_p95") for d in common]),
            "_common": on_common,
        })
    rows.sort(key=lambda r: -(r["score"]["mean"] if r["score"]["mean"] is not None else float("-inf")))
    leader = rows[0]
    for r in rows:
        r["vs_leader"] = None if r is leader else paired_difference(leader["_common"], r["_common"])
    for r in rows:
        r.pop("_common")
    first = batches[0]
    return {
        "benchmark_id": first["benchmark_id"], "building": first["building"], "scenario": first["scenario"],
        "seed": first["seed"], "engine_version": first["engine_version"],
        "score_profile": prof.name, "score_profile_hash": prof.config_hash,
        "common_days": len(common), "conflicts": conflicts, "rows": rows,
    }

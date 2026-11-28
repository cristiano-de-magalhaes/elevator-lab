"""Monte Carlo batches: N replications of a scenario, scored and summarised.

Replication i of master seed S is always the same simulated day, so:
  - results don't depend on how many workers run them, or in which order;
  - every algorithm in a comparison faces exactly the same days (paired comparison);
  - any single replication can be re-run alone (``elevlab run … --replication i``).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

from . import ENGINE_VERSION
from .model.building import building_from_dict
from .population.profiles import load_profiles
from .scenario import scenario_from_dict
from .scoring.score_profile import SCORABLE, load_score_profile
from .scoring.stats import paired_difference, summarize
from .sdk.loader import LoadedAlgorithm, load_controller_from_source
from .sim.simulator import Simulator
from .util import stable_hash


@dataclass(frozen=True)
class Job:
    building: dict
    scenario: dict
    algorithm_source: str
    algorithm_file: str
    profile_dirs: tuple
    seed: int | None
    replication: int


def run_job(job: Job) -> dict:
    """Runs one replication. Top-level so worker processes can import it."""
    building = building_from_dict(job.building)
    scenario = scenario_from_dict(job.scenario)
    profiles = load_profiles(job.profile_dirs, building.inline_profiles) if scenario.model == "population" else None
    algo = load_controller_from_source(job.algorithm_source, job.algorithm_file)   # fresh state per day
    sim = Simulator(building, scenario, algo.controller, seed=job.seed, replication=job.replication,
                    profiles=profiles, algorithm_name=algo.name, algorithm_hash=algo.code_hash)
    r = sim.run()
    return {"replication": job.replication, "metrics": r.metrics, "event_hash": r.event_hash,
            "sim_time_s": r.sim_time_s, "wall_time_s": r.wall_time_s, "warnings": r.warnings}


def _scalar_metrics(m: dict) -> dict:
    return {k: v for k, v in m.items() if not isinstance(v, dict)}


def profiles_hash(building, scenario, profile_dirs=()):
    """Fingerprint of the usage profiles a population scenario depends on (None for rates)."""
    if scenario.model != "population":
        return None
    lib = load_profiles(profile_dirs, building.inline_profiles)   # also fails fast on bad profiles
    used = sorted({f.profile for f in building.floors.values() if f.profile})
    return stable_hash({p: lib[p].config_hash for p in used if p in lib})


def benchmark_id(identity: dict) -> str:
    """Results with the same benchmark id simulated the same days (same building, day-shaping scenario
    settings, usage profiles, seed and engine), so their algorithms can be ranked against each other."""
    keys = ("engine_version", "building_hash", "scenario_days_hash", "profiles_hash", "seed")
    return stable_hash({k: identity.get(k) for k in keys})[:12]


def batch_identity(building, scenario, *, algorithm_hash: str, profiles_hash_value, seed: int, replications: int,
                   extra_identity: dict | None = None) -> dict:
    """What a batch result is *of*. `run_id` hashes this, so it can be known before running."""
    return {
        "engine_version": ENGINE_VERSION, "building_hash": building.config_hash,
        "scenario_hash": scenario.config_hash, "scenario_days_hash": scenario.days_hash,
        "algorithm_hash": algorithm_hash, "profiles_hash": profiles_hash_value, "seed": seed,
        "replications": replications, **(extra_identity or {}),
    }


def run_id_of(identity: dict) -> str:
    return stable_hash(identity)[:16]


def summarize_batch(results: list[dict], building, scenario, *, algorithm_name: str, algorithm_hash: str,
                    score_profile, seed: int, profiles_hash_value, wall_time_s: float,
                    extra_identity: dict | None = None) -> dict:
    """Score each replication and summarise. Used by the CLI and by the browser (same output)."""
    profile = score_profile if hasattr(score_profile, "score") else load_score_profile(score_profile)
    results = sorted(results, key=lambda r: r["replication"])
    runs = []
    for r in results:
        s = profile.score(r["metrics"])
        runs.append({"replication": r["replication"], "score": s["score"], "parts": s["parts"],
                     "penalty": s["penalty"], "event_hash": r["event_hash"],
                     "metrics": _scalar_metrics(r["metrics"])})
    scores = [r["score"] for r in runs]
    metric_keys = [k for k in SCORABLE if k in runs[0]["metrics"]]
    identity = batch_identity(building, scenario, algorithm_hash=algorithm_hash, profiles_hash_value=profiles_hash_value,
                              seed=seed, replications=len(runs), extra_identity=extra_identity)
    return {
        "run_id": run_id_of(identity),
        "benchmark_id": benchmark_id(identity),
        **identity,
        "building": building.name,
        "scenario": scenario.name,
        "algorithm": algorithm_name,
        "score_profile": profile.name,
        "score_profile_hash": profile.config_hash,
        "score": summarize(scores),
        "score_parts": {k: summarize([r["parts"][k] for r in runs]) for k in runs[0]["parts"]},
        "metrics": {k: summarize([r["metrics"].get(k) for r in runs]) for k in metric_keys},
        "best_replication": max(runs, key=lambda r: r["score"])["replication"],
        "worst_replication": min(runs, key=lambda r: r["score"])["replication"],
        "warnings": sorted({w for r in results for w in r["warnings"]}),
        "wall_time_s": round(wall_time_s, 3),
        "runs": runs,
    }


def run_batch(building, scenario, algorithm: LoadedAlgorithm, *, replications: int | None = None,
              workers: int | None = None, seed: int | None = None, profile_dirs=(), score_profile=None,
              progress=None) -> dict:
    """`workers=1` runs in this process."""
    n = replications or scenario.replications
    master = scenario.seed if seed is None else seed
    profile = load_score_profile(score_profile or scenario.score_profile)
    profile_dirs = tuple(str(d) for d in profile_dirs or ())
    p_hash = profiles_hash(building, scenario, profile_dirs)
    jobs = [Job(building.source, scenario.source, algorithm.source, algorithm.name, profile_dirs, master, i)
            for i in range(n)]

    t0 = time.perf_counter()
    results: list[dict] = []
    workers = workers or os.cpu_count() or 1
    if workers <= 1 or n == 1:
        for i, job in enumerate(jobs):
            results.append(run_job(job))
            if progress:
                progress(i + 1, n)
    else:
        # imported here: multiprocessing doesn't exist in the browser (Pyodide)
        from concurrent.futures import ProcessPoolExecutor, as_completed
        with ProcessPoolExecutor(max_workers=min(workers, n)) as pool:
            futures = [pool.submit(run_job, j) for j in jobs]
            for done, fut in enumerate(as_completed(futures), 1):
                results.append(fut.result())
                if progress:
                    progress(done, n)
    return summarize_batch(results, building, scenario, algorithm_name=algorithm.name,
                           algorithm_hash=algorithm.code_hash, score_profile=profile, seed=master,
                           profiles_hash_value=p_hash, wall_time_s=time.perf_counter() - t0)


COMPARE_METRICS = ("wait_avg", "wait_p95", "ttd_avg", "long_wait_share", "energy_m_per_passenger", "unserved")


def compare(batches: list[dict]) -> dict:
    """Rank batches (same scenario + seed) by mean score; paired differences against the first."""
    base = batches[0]
    rows = []
    for b in batches:
        row = {"algorithm": b["algorithm"], "algorithm_hash": b["algorithm_hash"], "run_id": b["run_id"],
               "score": b["score"]}
        if b is not base:
            row["vs_first"] = {"score": paired_difference([r["score"] for r in base["runs"]],
                                                          [r["score"] for r in b["runs"]])}
            for m in COMPARE_METRICS:
                row["vs_first"][m] = paired_difference([r["metrics"].get(m) for r in base["runs"]],
                                                       [r["metrics"].get(m) for r in b["runs"]])
        rows.append(row)
    ranking = sorted(range(len(rows)), key=lambda i: -(rows[i]["score"]["mean"] or float("-inf")))
    return {"scenario": base["scenario"], "seed": base["seed"], "replications": base["replications"],
            "score_profile": base["score_profile"], "baseline": base["algorithm"],
            "ranking": [rows[i] for i in ranking]}

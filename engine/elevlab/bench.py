"""Official benchmarks: run every library algorithm on the scenarios listed in benchmarks.yaml.

    benchmarks:
      - building: examples/tower_a.yaml
        scenario: examples/workday_morning.yaml
        replications: 20                       # optional, default: the scenario's
        algorithms: [algorithms/*.py, shared/algorithms/*.py]

A result is written to shared/results/<run_id>.json. The run id is known before running (engine,
building, scenario, algorithm, usage profiles, seed and replications), so anything already there is
skipped: pushing a new algorithm only runs that algorithm.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path

from .batch import batch_identity, profiles_hash, run_batch, run_id_of
from .errors import ConfigError, ControllerError
from .model.building import load_building
from .scenario import load_scenario
from .sdk.loader import load_controller_from_source
from .sharing import known_run_ids, library_items, text_hash
from .util import load_yaml_file


@dataclass
class Task:
    building: str          # repo-relative paths
    scenario: str
    algorithm: str
    replications: int
    run_id: str
    done: bool


def load_spec(path) -> list[dict]:
    data = load_yaml_file(path)
    entries = (data or {}).get("benchmarks") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ConfigError(f"{path}: expected 'benchmarks:' with a list of entries")
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or not {"building", "scenario"} <= set(e):
            raise ConfigError(f"{path}: benchmarks[{i}] needs building and scenario")
        unknown = set(e) - {"building", "scenario", "replications", "algorithms"}
        if unknown:
            raise ConfigError(f"{path}: benchmarks[{i}]: unknown settings {sorted(unknown)}")
    return entries


def plan(root, spec_path) -> list[Task]:
    root = Path(root)
    done = known_run_ids(root)
    tasks = []
    for e in load_spec(spec_path):
        building = load_building(root / e["building"])
        scenario = load_scenario(root / e["scenario"])
        n = int(e.get("replications") or scenario.replications)
        p_hash = profiles_hash(building, scenario)
        patterns = e.get("algorithms") or ["algorithms/*.py", "shared/algorithms/*.py"]
        files = sorted({p.relative_to(root).as_posix() for pat in patterns for p in root.glob(pat)})
        for algo in files:
            ident = batch_identity(building, scenario, algorithm_hash=text_hash((root / algo).read_text(encoding="utf-8")),
                                   profiles_hash_value=p_hash, seed=scenario.seed, replications=n)
            rid = run_id_of(ident)
            tasks.append(Task(e["building"], e["scenario"], algo, n, rid, rid in done))
    return tasks


def run_benchmarks(root, spec_path, *, out_dir=None, workers=None, dry_run=False, log=print) -> dict:
    """Runs the missing tasks. A broken algorithm is reported and skipped; the others still run."""
    root = Path(root)
    out = Path(out_dir) if out_dir else root / "shared" / "results"
    ids = {it["file"]: it["id"] for it in library_items(root)}
    ran_on = "github-actions" if os.environ.get("GITHUB_ACTIONS") == "true" else "cli"
    tasks = plan(root, spec_path)
    todo = [t for t in tasks if not t.done]
    log(f"{len(tasks)} benchmark run(s), {len(tasks) - len(todo)} already published, {len(todo)} to run")
    written, failed = [], []
    for t in todo:
        log(f"  {t.algorithm} on {t.scenario} ({t.replications} days) -> {t.run_id}")
        if dry_run:
            continue
        try:
            algo = load_controller_from_source((root / t.algorithm).read_text(encoding="utf-8"), t.algorithm)
            b = run_batch(load_building(root / t.building), load_scenario(root / t.scenario), algo,
                          replications=t.replications, workers=workers)
        except (ConfigError, ControllerError) as e:
            log(f"    failed: {e}")
            failed.append((t.algorithm, str(e)))
            continue
        assert b["run_id"] == t.run_id, "planned and actual run id differ"
        data = {"type": "batch", "batch": b, "building_id": ids.get(t.building), "scenario_id": ids.get(t.scenario),
                "algorithm_ids": [ids.get(t.algorithm)], "ran_on": ran_on, "published_by": None,
                "published": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{t.run_id}.json"
        path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        written.append(path.as_posix())
        log(f"    score {b['score']['mean']:.1f} ({b['score_profile']})")
    return {"tasks": len(tasks), "ran": len(written), "written": written, "failed": failed}

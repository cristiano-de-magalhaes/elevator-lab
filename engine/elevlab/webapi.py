"""JSON-in / JSON-out entry points for the browser (Pyodide web workers).

Every function takes plain strings (JSON or YAML) and returns a JSON string, so the JavaScript side
never has to deal with Python objects. Errors come back as {"ok": false, "error": "..."} instead of
exceptions, except for real bugs.
"""

from __future__ import annotations

import json
import traceback

from . import ENGINE_VERSION
from .errors import ConfigError, ControllerError
from .model.building import building_from_dict
from .model.floors import format_floor_set
from .population.profiles import load_profiles
from .scenario import scenario_from_dict
from .scoring.score_profile import BUILTIN_DIR as SCORE_DIR, load_score_profile, score_profile_from_dict
from .sdk.loader import load_controller_from_source
from .sim.simulator import Simulator
from .util import yaml_load


def _data(text_or_obj):
    if isinstance(text_or_obj, (dict, list)):
        return text_or_obj
    text = str(text_or_obj)
    try:
        return json.loads(text)
    except ValueError:
        return yaml_load(text)


def _ok(**payload) -> str:
    return json.dumps({"ok": True, **payload}, default=str)


def _fail(e: Exception) -> str:
    known = isinstance(e, (ConfigError, ControllerError))
    msg = str(e) if known else f"{type(e).__name__}: {e}"
    return json.dumps({"ok": False, "error": msg, "trace": None if known else traceback.format_exc()})


def _score_profile(spec):
    if isinstance(spec, str) and "\n" not in spec and not spec.strip().startswith("{"):
        return load_score_profile(spec)
    return score_profile_from_dict(_data(spec))


def info() -> str:
    lib = load_profiles()
    return _ok(engine_version=ENGINE_VERSION,
               usage_profiles=[{"name": n, "schedule": p.schedule, "description": p.description}
                               for n, p in sorted(lib.items())],
               score_profiles=sorted(p.stem for p in SCORE_DIR.glob("*.yaml")))


def validate(building_src, scenario_src=None) -> str:
    """Checks a building (and a scenario); returns warnings and a compact summary for the editor."""
    try:
        b = building_from_dict(_data(building_src))
        summary = {
            "name": b.name, "lowest": b.lowest, "highest": b.highest,
            "lobby_floors": list(b.lobby_floors), "normal_capacity": b.normal_capacity,
            "total_population": b.total_population, "config_hash": b.config_hash,
            "floors": [{"floor": f, "profile": b.floors[f].profile, "population": b.floors[f].population,
                        "served_by": [e.id for e in b.elevators if e.serves(f)]} for f in b.floor_numbers],
            "wings": [{"id": w.id, "call_mode": w.call_mode,
                       "elevators": [{"id": e.id, "capacity": e.capacity, "speed_mps": e.speed_mps,
                                      "served": format_floor_set(e.served_floors), "start_floor": e.start_floor}
                                     for e in w.elevators]} for w in b.wings],
        }
        scen = None
        if scenario_src:
            s = scenario_from_dict(_data(scenario_src))
            load_score_profile(s.score_profile) if not s.score_profile.endswith((".yaml", ".yml")) else None
            if s.model == "population":
                lib = load_profiles(inline=b.inline_profiles)
                missing = sorted({f.profile for f in b.floors.values() if f.profile and f.profile not in lib})
                if missing:
                    raise ConfigError(f"floors use unknown usage profiles {missing} (available: {sorted(lib)})")
            scen = {"name": s.name, "model": s.model, "duration_s": s.duration_s, "window_start": s.window_start,
                    "replications": s.replications, "seed": s.seed, "score_profile": s.score_profile,
                    "config_hash": s.config_hash}
        return _ok(warnings=list(b.warnings), building=summary, scenario=scen)
    except Exception as e:
        return _fail(e)


def run_replication(building_src, scenario_src, algorithm_source, algorithm_name, replication, seed=None) -> str:
    """One Monte Carlo day. Each call gets a fresh controller instance (no state leaks between days)."""
    try:
        b = building_from_dict(_data(building_src))
        s = scenario_from_dict(_data(scenario_src))
        algo = load_controller_from_source(algorithm_source, algorithm_name or "algorithm.py")
        profiles = load_profiles(inline=b.inline_profiles) if s.model == "population" else None
        sim = Simulator(b, s, algo.controller, seed=None if seed is None else int(seed),
                        replication=int(replication), profiles=profiles,
                        algorithm_name=algo.name, algorithm_hash=algo.code_hash)
        r = sim.run()
        return _ok(result={"replication": int(replication), "metrics": r.metrics, "event_hash": r.event_hash,
                           "sim_time_s": r.sim_time_s, "wall_time_s": r.wall_time_s, "warnings": r.warnings,
                           "algorithm_name": algo.name, "algorithm_hash": algo.code_hash,
                           "traffic_info": r.traffic_info})
    except Exception as e:
        return _fail(e)


def check_algorithm(algorithm_source, algorithm_name="algorithm.py") -> str:
    try:
        algo = load_controller_from_source(algorithm_source, algorithm_name)
        return _ok(name=algo.name, code_hash=algo.code_hash,
                   supports=sorted(getattr(algo.controller, "supports", [])))
    except Exception as e:
        return _fail(e)


def summarize(results_json, building_src, scenario_src, algorithm_name, algorithm_hash,
              score_profile=None, seed=None, wall_time_s=0.0) -> str:
    """Scores and summarises replications computed by the workers (same output as `elevlab batch`)."""
    try:
        from .batch import profiles_hash, summarize_batch
        b = building_from_dict(_data(building_src))
        s = scenario_from_dict(_data(scenario_src))
        prof = _score_profile(score_profile or s.score_profile)
        out = summarize_batch(_data(results_json), b, s, algorithm_name=algorithm_name,
                              algorithm_hash=algorithm_hash, score_profile=prof,
                              seed=s.seed if seed is None else int(seed),
                              profiles_hash_value=profiles_hash(b, s), wall_time_s=float(wall_time_s))
        return _ok(batch=out)
    except Exception as e:
        return _fail(e)


def compare_batches(batches_json) -> str:
    try:
        from .batch import compare
        return _ok(comparison=compare(_data(batches_json)))
    except Exception as e:
        return _fail(e)


# ---------------------------------------------------------------------------- live mode / replays
_LIVE: dict = {}


def live_start(building_src, scenario_src, algorithm_source, algorithm_name, replication=0, seed=None,
               interventions_json="[]", until_tick=0) -> str:
    """Start (or restart) the live session of this worker and run silently to `until_tick`."""
    try:
        from .live import LiveSession
        b = building_from_dict(_data(building_src))
        s = scenario_from_dict(_data(scenario_src))
        algo = load_controller_from_source(algorithm_source, algorithm_name or "algorithm.py")
        profiles = load_profiles(inline=b.inline_profiles) if s.model == "population" else None
        sim = Simulator(b, s, algo.controller, seed=None if seed is None else int(seed),
                        replication=int(replication), profiles=profiles, keep_events=True,
                        algorithm_name=algo.name, algorithm_hash=algo.code_hash)
        session = LiveSession(sim, _data(interventions_json) or [])
        session.run_to_tick(int(until_tick))
        _LIVE.clear()
        _LIVE.update(session=session, building=b, scenario=s, algo=algo)
        return _ok(layout=session.layout(), kpis=session.kpis(), frame=session.frame())
    except Exception as e:
        return _fail(e)


def live_advance(until_t, every_ticks=2, max_frames=4000) -> str:
    try:
        session = _LIVE.get("session")
        if session is None:
            raise ConfigError("no live session: start one first")
        return _ok(**session.advance(float(until_t), int(every_ticks), int(max_frames)))
    except Exception as e:
        return _fail(e)


def live_result(score_profile=None) -> str:
    """Finish the day (silently) and score it like a one-day batch; includes the interventions."""
    try:
        from .batch import profiles_hash, summarize_batch
        from .util import stable_hash
        session = _LIVE.get("session")
        if session is None:
            raise ConfigError("no live session: start one first")
        r = session.finish()
        b, s = _LIVE["building"], _LIVE["scenario"]
        prof = _score_profile(score_profile or s.score_profile)
        one = {"replication": session.sim.replication, "metrics": r.metrics, "event_hash": r.event_hash,
               "warnings": r.warnings}
        out = summarize_batch([one], b, s, algorithm_name=r.algorithm_name, algorithm_hash=r.algorithm_hash,
                              score_profile=prof, seed=r.seed, profiles_hash_value=profiles_hash(b, s),
                              wall_time_s=r.wall_time_s,
                              extra_identity={"replication": session.sim.replication,
                                              "interventions_hash": stable_hash(session.interventions)})
        out["interventions"] = session.interventions
        out["traffic_info"] = r.traffic_info
        return _ok(batch=out)
    except Exception as e:
        return _fail(e)



# ---------------------------------------------------------------------------- scores and leaderboards
def score_profile_text(name) -> str:
    """YAML source of a built-in score profile (to show or copy in the editor)."""
    try:
        path = SCORE_DIR / f"{name}.yaml"
        if not path.exists():
            raise ConfigError(f"unknown built-in score profile {name!r}")
        return _ok(text=path.read_text(encoding="utf-8"))
    except Exception as e:
        return _fail(e)


def check_score_profile(spec) -> str:
    try:
        p = _score_profile(spec)
        return _ok(name=p.name, config_hash=p.config_hash, metrics=[r.metric for r in p.metrics],
                   penalties=[x.metric for x in p.penalties], custom=bool(p.custom_python))
    except Exception as e:
        return _fail(e)


def rescore(batch_json, score_profile) -> str:
    try:
        from .leaderboard import rescore as _rescore
        return _ok(batch=_rescore(_data(batch_json), _score_profile(score_profile)))
    except Exception as e:
        return _fail(e)


def leaderboard(batches_json, score_profile=None) -> str:
    try:
        from .leaderboard import leaderboard as _leaderboard
        batches = _data(batches_json)
        prof = _score_profile(score_profile) if score_profile else None
        return _ok(board=_leaderboard(batches, prof))
    except Exception as e:
        return _fail(e)


def sweep_points(building_src, scenario_src, vary_json) -> str:
    """Every combination of a sweep's values, as {values, label, building, scenario} (checked)."""
    try:
        from .sweep import expand, public_vary
        vary = _data(vary_json)
        points = expand(_data(building_src), _data(scenario_src), vary)
        return _ok(points=points, vary=public_vary(vary))
    except Exception as e:
        return _fail(e)


def sweep_table(result_json, score_profile=None) -> str:
    """Rows (point x algorithm) of a sweep result, re-scored with any profile."""
    try:
        from .sweep import sweep_table as table
        return _ok(rows=table(_data(result_json), _score_profile(score_profile) if score_profile else None))
    except Exception as e:
        return _fail(e)


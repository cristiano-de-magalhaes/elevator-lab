"""Command line: run / batch / compare / leaderboard / sweep / bench / inbox / validate / profiles / keypad."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import ENGINE_VERSION
from .errors import ConfigError, ControllerError
from .util import format_clock


SCORE_NOTE = ("Score: 0-100, higher is better (penalties can push it below 0). Each metric gives 100 points at its target "
              "and 0 at its worst value; for times and distances lower is better.")


def _fmt(v, unit="", pct=False):
    if v is None:
        return "-"
    if pct:
        return f"{100 * v:.1f} %"
    return f"{v:,.1f}{unit}" if isinstance(v, float) else f"{v:,}{unit}"


def _window(scenario) -> str:
    if scenario.model == "population":
        return f"{format_clock(scenario.window_start)}–{format_clock(scenario.window_start + scenario.duration_s)}"
    return f"{scenario.duration_s:,.0f} s"


def _header(building, scenario, algo_name, algo_hash, seed, extra=""):
    from .model.floors import format_floor_set
    print(f"Elevator Lab {ENGINE_VERSION}")
    print(f"Building : {building.name}  ({len(building.wings)} wings, {len(building.elevators)} elevators, "
          f"floors {building.lowest}..{building.highest}, lobby {format_floor_set(building.lobby_floors)})"
          f"  #{building.config_hash[:8]}")
    print(f"Scenario : {scenario.name}  [{scenario.model} model, {_window(scenario)}]  #{scenario.config_hash[:8]}"
          f"   seed {seed}{extra}")
    print(f"Algorithm: {algo_name}  #{(algo_hash or '')[:8]}")


def _print_result(r, building, scenario, show_floors: bool, score=None):
    m = r.metrics
    _header(building, scenario, r.algorithm_name, r.algorithm_hash, r.seed, f"  replication {r.replication}")
    print(f"Run      : {r.sim_time_s:,.0f} s simulated in {r.wall_time_s:.2f} s "
          f"(algorithm {r.controller_time_s:.2f} s)   events {r.event_count:,}  #{r.event_hash[:12]}")
    for w in r.warnings:
        print(f"  warning: {w}")
    info = r.traffic_info
    if info.get("people") is not None and scenario.model == "population":
        present = ", ".join(f"{k} {v:,}" for k, v in sorted(info["present"].items()))
        print(f"Population: {info['people']:,} people today ({present}) + {info['visitors']:,} visitors over the whole day")
    print()
    if score:
        parts = " | ".join(f"{k} {v:.0f}" for k, v in score["parts"].items())
        print(f"Score         {score['score']:.1f} / 100, higher is better  ({score['profile']}: {parts}"
              + (f"; penalty -{score['penalty']:.1f}" if score["penalty"] else "") + ")")
    print(f"Passengers    {m['passengers']:,} spawned | {m['served']:,} served | "
          f"{m['unserved_waiting']} still waiting | {m['unserved_riding']} still riding | "
          f"{m['unroutable_trips']} unroutable")
    print(f"Waiting time  avg {_fmt(m['wait_avg'], ' s')} | p50 {_fmt(m['wait_p50'], ' s')} | "
          f"p95 {_fmt(m['wait_p95'], ' s')} | max {_fmt(m['wait_max'], ' s')} | "
          f"> {m['long_wait_threshold_s']:.0f} s: {_fmt(m['long_wait_share'], pct=True)}")
    print(f"Time to dest  avg {_fmt(m['ttd_avg'], ' s')} | p95 {_fmt(m['ttd_p95'], ' s')} | max {_fmt(m['ttd_max'], ' s')}")
    print(f"Crowding      avg load at departure {_fmt(m['crowding_avg_load'], pct=True)} | "
          f"full-car refusals {m['full_car_refusals']}")
    print(f"Energy        distance {m['energy_distance_m'] / 1000:,.2f} km "
          f"({_fmt(m['energy_m_per_passenger'], ' m')}/passenger) | starts {m['energy_starts']:,} | "
          f"wasted stops {m['empty_door_cycles']}")
    if m["keypad_passengers"]:
        print(f"Keypad        {m['keypad_passengers']:,} users | keys {m['keypad_keys_pressed']:,} | "
              f"cancels {m['keypad_cancels']} | invalid entries {m['keypad_invalid_entries']} | "
              f"special codes {m['keypad_special_codes']} | reassigned {m['keypad_reassignments']}")
    if m["breakdowns"]:
        print(f"Breakdowns    {m['breakdowns']} | people evicted {m['evictions']} | stranded {m['stranded']}")
    if "transfer_trips" in m:
        print(f"Transfers     {m['transfer_trips']:,} trips changed elevators ({m['transfers']:,} changes) | "
              f"their time to dest avg {_fmt(m['transfer_ttd_avg'], ' s')} (waits include every leg)")
    if "freight_trips" in m:
        print(f"Freight       {m['freight_trips']} loads | delivered {m['freight_delivered']} | "
              f"wait avg {_fmt(m['freight_wait_avg'], ' s')} | p95 {_fmt(m['freight_wait_p95'], ' s')}")
    if info.get("restricted_blocked"):
        print(f"Restricted    {info['restricted_blocked']} trips to badge-only floors were not made")
    print(f"Algorithm     rejected commands {m['rejected_commands']} | rejected assignments {m['rejected_assignments']}")
    print()
    print(f"{'wing':<8}{'mode':<10}{'passengers':>12}{'served':>9}{'wait avg':>11}")
    for w in building.wings:
        g = m["per_wing"].get(w.id, {"passengers": 0, "served": 0, "wait_avg": None})
        print(f"{w.id:<8}{m['call_modes'].get(w.id, w.call_mode):<10}{g['passengers']:>12,}{g['served']:>9,}"
              f"{_fmt(g['wait_avg'], ' s'):>11}")
    if len(m["per_trip_kind"]) > 1:
        print()
        print(f"{'trip kind':<17}{'passengers':>12}{'wait avg':>11}")
        for k, g in m["per_trip_kind"].items():
            print(f"{k:<17}{g['passengers']:>12,}{_fmt(g['wait_avg'], ' s'):>11}")
    print()
    print(f"{'car':<8}{'carried':>9}{'distance':>12}{'starts':>8}{'avg load':>10}")
    for cid, c in m["per_car"].items():
        print(f"{cid:<8}{c['carried']:>9,}{c['distance_m'] / 1000:>10.2f}km{c['starts']:>8,}"
              f"{_fmt(c['avg_load'], pct=True):>10}")
    if show_floors:
        print()
        print(f"{'floor':>6}{'passengers':>12}{'wait avg':>11}")
        for f, g in sorted(m["per_origin_floor"].items(), key=lambda kv: int(kv[0])):
            print(f"{f:>6}{g['passengers']:>12,}{_fmt(g['wait_avg'], ' s'):>11}")


def _load(args):
    from .model.building import load_building
    from .scenario import load_scenario
    building = load_building(args.building)
    scenario = load_scenario(args.scenario)
    return building, scenario


def _profiles(args, building, scenario):
    if scenario.model != "population":
        return None
    from .population.profiles import load_profiles
    return load_profiles(args.profiles or (), building.inline_profiles)


def cmd_run(args) -> int:
    from .scoring.score_profile import load_score_profile
    from .sdk.loader import load_controller
    from .sim.simulator import Simulator

    building, scenario = _load(args)
    algo = load_controller(args.algorithm)
    profile = load_score_profile(args.score_profile or scenario.score_profile)
    sim = Simulator(building, scenario, algo.controller, seed=args.seed, replication=args.replication,
                    profiles=_profiles(args, building, scenario), keep_events=bool(args.events),
                    algorithm_name=algo.name, algorithm_hash=algo.code_hash)
    result = sim.run()
    score = {**profile.score(result.metrics), "profile": profile.name}
    if not args.quiet:
        _print_result(result, building, scenario, args.per_floor, score)
    if args.events:
        result.recorder.write_jsonl(args.events)
        if not args.quiet:
            print(f"\nevents written to {args.events}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({**result.to_dict(), "score": score}, f, indent=2, sort_keys=True)
        if not args.quiet:
            print(f"results written to {args.json}")
    return 0


def _progress(quiet):
    if quiet or not sys.stderr.isatty():
        return None

    def show(done, total):
        print(f"\r  {done}/{total} replications", end="" if done < total else "\n", file=sys.stderr, flush=True)
    return show


BATCH_ROWS = [
    ("wait_avg", "wait avg", " s", False), ("wait_p95", "wait p95", " s", False),
    ("wait_max", "wait max", " s", False), ("long_wait_share", "long waits", "", True),
    ("ttd_avg", "time to dest avg", " s", False), ("ttd_p95", "time to dest p95", " s", False),
    ("crowding_avg_load", "load at departure", "", True), ("full_car_refusals", "full-car refusals", "", False),
    ("energy_m_per_passenger", "metres/passenger", " m", False), ("energy_starts", "starts", "", False),
    ("passengers", "passengers", "", False), ("unserved", "unserved", "", False),
    ("breakdowns", "breakdowns", "", False), ("stranded", "stranded", "", False),
    ("transfer_trips", "trips with transfers", "", False), ("transfer_ttd_avg", "their time to dest", " s", False),
    ("freight_trips", "freight loads", "", False), ("freight_wait_avg", "freight wait avg", " s", False),
    ("freight_undelivered", "freight undelivered", "", False),
]
NOT_LOWER_BETTER = {"passengers", "transfer_trips", "freight_trips"}


def _ci(s, unit="", pct=False):
    if s["mean"] is None:
        return "-"
    if s["ci_low"] is None:
        return _fmt(s["mean"], unit, pct)
    if pct:
        return f"{100 * s['mean']:.1f} %  ({100 * s['ci_low']:.1f}–{100 * s['ci_high']:.1f})"
    return f"{s['mean']:,.1f}{unit}  ({s['ci_low']:,.1f}–{s['ci_high']:,.1f})"


def _print_batch(b):
    s = b["score"]
    print(f"Batch    : {b['replications']} replications in {b['wall_time_s']:.1f} s   run id {b['run_id']}")
    for w in b["warnings"]:
        print(f"  warning: {w}")
    print()
    print(f"Score ({b['score_profile']}): {_ci(s)}   sd {s['sd']:.1f} | min {s['min']:.1f} "
          f"(replication {b['worst_replication']}) | max {s['max']:.1f} (replication {b['best_replication']})")
    print("  points (0-100 each): " + " | ".join(f"{k} {v['mean']:.0f}" for k, v in b["score_parts"].items()))
    print(f"  {SCORE_NOTE}")
    print()
    print(f"{'metric (↓ lower=better)':<26}{'mean  (95% CI)':<32}{'min':>10}{'max':>10}")
    for key, label, unit, pct in BATCH_ROWS:
        m = b["metrics"].get(key)
        if not m or m["mean"] is None:
            continue
        if key in ("breakdowns", "stranded") and not m["max"]:
            continue
        lo = _fmt(m["min"], pct=pct) if pct else _fmt(m["min"])
        hi = _fmt(m["max"], pct=pct) if pct else _fmt(m["max"])
        label = label if key in NOT_LOWER_BETTER else f"{label} ↓"
        print(f"{label:<26}{_ci(m, unit, pct):<32}{lo:>10}{hi:>10}")


def _batch_args(args):
    return dict(replications=args.replications, workers=args.workers, seed=args.seed,
                profile_dirs=args.profiles or (), score_profile=args.score_profile, progress=_progress(args.quiet))


def cmd_batch(args) -> int:
    from .batch import run_batch
    from .sdk.loader import load_controller
    building, scenario = _load(args)
    algo = load_controller(args.algorithm)
    b = run_batch(building, scenario, algo, **_batch_args(args))
    if not args.quiet:
        _header(building, scenario, algo.name, algo.code_hash, b["seed"])
        _print_batch(b)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(b, f, indent=2, sort_keys=True)
        if not args.quiet:
            print(f"\nresults written to {args.json}")
    return 0


def cmd_compare(args) -> int:
    from .batch import compare, run_batch
    from .sdk.loader import load_controller
    building, scenario = _load(args)
    algos = [load_controller(a) for a in args.algorithms]
    batches = []
    for a in algos:
        if not args.quiet:
            print(f"running {a.name}…", file=sys.stderr)
        batches.append(run_batch(building, scenario, a, **_batch_args(args)))
    c = compare(batches)
    if not args.quiet:
        _header(building, scenario, ", ".join(a.name for a in algos), "", batches[0]["seed"])
        print(f"Compare  : {c['replications']} paired replications, score profile {c['score_profile']}, "
              f"baseline {c['baseline']}")
        print()
        print(SCORE_NOTE)
        print("A negative 'vs baseline' means worse than the baseline on the same days; 'better days' = days with a higher score.")
        print()
        print(f"{'#':<3}{'algorithm':<26}{'score ↑ (95% CI)':<24}{'vs baseline (paired 95% CI)':<34}{'better days':>12}")
        for i, row in enumerate(c["ranking"], 1):
            vs = row.get("vs_first")
            if vs:
                d = vs["score"]
                diff = f"{d['mean']:+.1f}  ({d['ci_low']:+.1f}..{d['ci_high']:+.1f})" + (" *" if d["significant"] else "")
                days = f"{d['wins']}/{d['n']}"
            else:
                diff, days = "baseline", ""
            print(f"{i:<3}{row['algorithm'][:25]:<26}{_ci(row['score']):<24}{diff:<34}{days:>12}")
        print("\n* = difference is significant at 95 %")
        print()
        print("Lower is better for all of these:")
        print(f"{'algorithm':<26}" + "".join(f"{k:>18}" for k in ("wait avg", "wait p95", "time to dest", "m/passenger", "unserved")))
        for b in batches:
            m = b["metrics"]
            vals = [m["wait_avg"]["mean"], m["wait_p95"]["mean"], m["ttd_avg"]["mean"],
                    m["energy_m_per_passenger"]["mean"], m["unserved"]["mean"]]
            print(f"{b['algorithm'][:25]:<26}" + "".join(f"{_fmt(v):>18}" for v in vals))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"comparison": c, "batches": batches}, f, indent=2, sort_keys=True)
        if not args.quiet:
            print(f"\nresults written to {args.json}")
    return 0


def cmd_leaderboard(args) -> int:
    """Rank algorithm versions from saved result files (elevlab batch/compare --json)."""
    from .leaderboard import leaderboard
    batches = []
    for path in args.files:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if "batches" in data:
            batches += data["batches"]
        elif "batch" in data:
            batches.append(data["batch"])
        elif "runs" in data:
            batches.append(data)
        else:
            raise ConfigError(f"{path}: not an Elevator Lab result file")
    groups: dict[str, list] = {}
    for b in batches:
        if "benchmark_id" not in b:
            raise ConfigError("result files from before engine 0.5 have no benchmark id: re-run them")
        groups.setdefault(b["benchmark_id"], []).append(b)
    for bid, group in groups.items():
        board = leaderboard(group, args.score_profile)
        print(f"Benchmark {bid}: {board['building']} · {board['scenario']} · seed {board['seed']} · "
              f"engine {board['engine_version']} · score {board['score_profile']} · {board['common_days']} common days")
        print(SCORE_NOTE + " 'vs leader' = points below the leader on the same days.")
        print(f"{'#':<3}{'algorithm':<26}{'version':<10}{'days':>6}{'score ↑ (95% CI)':>26}{'vs leader (paired)':>28}")
        for i, r in enumerate(board["rows"], 1):
            s = r["score"]
            ci = f"{s['mean']:.1f} ({s['ci_low']:.1f}–{s['ci_high']:.1f})" if s["ci_low"] is not None else f"{s['mean']:.1f}"
            d = r["vs_leader"]
            vs = "leader" if d is None else f"{d['mean']:+.1f} ({d['ci_low']:+.1f}..{d['ci_high']:+.1f})" + (" *" if d["significant"] else "")
            print(f"{i:<3}{r['algorithm'][:25]:<26}#{r['algorithm_hash'][:8]:<9}{r['days']:>6}{ci:>26}{vs:>28}")
        print()
    return 0


def cmd_sweep(args) -> int:
    from .sweep import load_sweep, run_sweep, sweep_table
    spec, base = load_sweep(args.spec)
    if args.score_profile:
        spec["score_profile"] = args.score_profile
    def progress(done, total, label, algo):
        if not args.quiet:
            print(f"  [{done}/{total}] {label} · {algo}", file=sys.stderr)
    r = run_sweep(spec, base, replications=args.replications, workers=args.workers, progress=progress)
    if not args.quiet:
        print(f"Sweep    : {r['name']} · {r['building']} · {r['scenario']} · seed {r['seed']} · "
              f"{r['replications']} days per point · {r['wall_time_s']:.0f} s")
        print(SCORE_NOTE)
        print()
        labels = [v["label"] for v in r["vary"]]
        width = max(12, *(len(str(x)) + 2 for v in r["vary"] for x in v["values"]))
        head = "".join(f"{lab[:width - 1]:<{width}}" for lab in labels)
        print(f"{head}{'algorithm':<24}{'score ↑ (95% CI)':<26}{'wait avg ↓':>12}{'wait p95 ↓':>12}{'m/passenger ↓':>15}")
        for row in sweep_table(r):
            vals = "".join(f"{str(v):<{width}}" for v in row["values"])
            ci = _ci(row["score"])
            print(f"{vals}{row['algorithm'][:23]:<24}{ci:<26}{_fmt((row['wait_avg'] or {}).get('mean'), ' s'):>12}"
                  f"{_fmt((row['wait_p95'] or {}).get('mean'), ' s'):>12}{_fmt((row['energy_m_per_passenger'] or {}).get('mean'), ' m'):>15}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(r, f, indent=1, sort_keys=True)
        if not args.quiet:
            print(f"\nresults written to {args.json}")
    return 0


def cmd_bench(args) -> int:
    from .bench import run_benchmarks
    log = (lambda *a, **k: None) if args.quiet else print
    r = run_benchmarks(args.root, Path(args.root) / args.spec if not Path(args.spec).is_absolute() else args.spec,
                       out_dir=args.out, workers=args.workers, dry_run=args.dry_run, log=log)
    if r["failed"]:
        print(f"{len(r['failed'])} run(s) failed:", file=sys.stderr)
        for algo, err in r["failed"]:
            print(f"  {algo}: {err}", file=sys.stderr)
    return 1 if r["failed"] and args.strict else 0


def cmd_inbox(args) -> int:
    from .sharing import unpack_inbox
    reports, rejected = unpack_inbox(args.root)
    for r in reports:
        print(r.summary())
        for f in r.written:
            print(f"  + {f}")
    for name, why in rejected:
        print(f"{name}: rejected, moved to inbox/rejected/: {why}")
    if not reports and not rejected:
        print("inbox is empty")
    return 0


def cmd_validate(args) -> int:
    from .model.building import load_building
    from .model.floors import format_floor_set
    from .scenario import load_scenario

    b = load_building(args.building)
    print(f"{b.name}: floors {b.lowest}..{b.highest}, lobby {format_floor_set(b.lobby_floors)}, "
          f"normal capacity {b.normal_capacity:,}, population set {b.total_population:,}")
    for w in b.wings:
        print(f"  wing {w.id} [{w.call_mode}, keypad '{w.keypad.name}'"
              + (f", keypad floors {format_floor_set(w.keypad_floors)}" if w.call_mode == 'hybrid' else "") + "]")
        for e in w.elevators:
            print(f"    {e.id:<6} cap {e.capacity:>3}  {e.speed_mps} m/s  floors {format_floor_set(e.served_floors)}"
                  f"  start {e.start_floor}")
    rows = {}
    for f in b.floor_numbers:
        info = b.floors[f]
        rows.setdefault((info.profile, info.population), []).append(f)
    print("  floors:")
    for (profile, pop), fs in sorted(rows.items(), key=lambda kv: kv[1][0]):
        print(f"    {format_floor_set(fs):<12} {profile or '-':<12} {pop} people each")
    for w in b.warnings:
        print(f"  warning: {w}")
    if args.scenario:
        s = load_scenario(args.scenario)
        print(f"{s.name}: {s.model} model, {_window(s)} (+{s.drain_s:.0f} s drain), tick {s.tick_s} s, "
              f"seed {s.seed}, {s.replications} replications, score {s.score_profile}")
        if s.model == "population":
            from .population.profiles import load_profiles
            lib = load_profiles(args.profiles or (), b.inline_profiles)
            used = sorted({f.profile for f in b.floors.values() if f.profile})
            missing = [p for p in used if p not in lib]
            if missing:
                raise ConfigError(f"floors use unknown usage profiles {missing} (available: {sorted(lib)})")
            print(f"  profiles used: {', '.join(used)}")
        from .scoring.score_profile import load_score_profile
        load_score_profile(s.score_profile)
    print("OK")
    return 0


def cmd_profiles(args) -> int:
    from .population.profiles import load_profiles
    from .scoring.score_profile import BUILTIN_DIR
    lib = load_profiles(args.profiles or ())
    print("Usage profiles:")
    for name, p in sorted(lib.items()):
        print(f"  {name:<13} [{p.schedule}] {p.description}")
    print("Score profiles:")
    for path in sorted(BUILTIN_DIR.glob("*.yaml")):
        print(f"  {path.stem}")
    return 0


def cmd_keypad(args) -> int:
    from .calls.keypad import parse_keys
    e = parse_keys(args.keys)
    print(f"keys: {' '.join(args.keys)}")
    print(f"-> {e.kind}" + (f" floor {e.floor}" if e.floor is not None else "")
          + (f" code {e.code!r}" if e.code else "") + f"  ({e.keys_pressed} keys, {e.cancels} cancels)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="elevlab", description="Elevator Lab simulation engine")
    parser.add_argument("--version", action="version", version=ENGINE_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p, batch=False):
        p.add_argument("--seed", type=int, help="override the scenario's master seed")
        p.add_argument("--profiles", action="append", metavar="DIR", help="extra usage-profile folder (repeatable)")
        p.add_argument("--score-profile", help="built-in name or .yaml path (default: the scenario's)")
        p.add_argument("--json", help="write full results to this .json file")
        p.add_argument("--quiet", action="store_true")
        if batch:
            p.add_argument("--replications", "-n", type=int, help="override the scenario's replications")
            p.add_argument("--workers", "-j", type=int, help="parallel processes (default: all CPU cores)")

    p = sub.add_parser("run", help="simulate one day (one replication) with one algorithm")
    p.add_argument("building")
    p.add_argument("scenario")
    p.add_argument("algorithm")
    p.add_argument("--replication", "-r", type=int, default=0, help="which Monte Carlo day (default 0)")
    p.add_argument("--events", help="write the event log to this .jsonl file")
    p.add_argument("--per-floor", action="store_true", help="also print waiting time per floor")
    common(p)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("batch", help="Monte Carlo: run N replications, score them, summarise")
    p.add_argument("building")
    p.add_argument("scenario")
    p.add_argument("algorithm")
    common(p, batch=True)
    p.set_defaults(fn=cmd_batch)

    p = sub.add_parser("compare", help="rank algorithms on the same replications (paired)")
    p.add_argument("building")
    p.add_argument("scenario")
    p.add_argument("algorithms", nargs="+", help="two or more .py files; the first is the baseline")
    common(p, batch=True)
    p.set_defaults(fn=cmd_compare)

    p = sub.add_parser("leaderboard", help="rank algorithms from saved --json result files")
    p.add_argument("files", nargs="+")
    p.add_argument("--score-profile", help="re-score with this profile (built-in name or .yaml)")
    p.set_defaults(fn=cmd_leaderboard)

    p = sub.add_parser("sweep", help="run a scenario while changing building/scenario settings (see sweeps/)")
    p.add_argument("spec", help="sweep .yaml file")
    p.add_argument("--replications", "-n", type=int, help="days per point (default: the sweep's)")
    p.add_argument("--workers", "-j", type=int, help="parallel processes (default: all CPU cores)")
    p.add_argument("--score-profile", help="built-in name or .yaml path")
    p.add_argument("--json", help="write full results to this .json file")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(fn=cmd_sweep)

    p = sub.add_parser("bench", help="run the official benchmarks (benchmarks.yaml) that aren't published yet")
    p.add_argument("spec", nargs="?", default="benchmarks.yaml")
    p.add_argument("--root", default=".", help="repository root (default: current folder)")
    p.add_argument("--out", help="where to write results (default: <root>/shared/results)")
    p.add_argument("--workers", "-j", type=int, help="parallel processes (default: all CPU cores)")
    p.add_argument("--dry-run", action="store_true", help="only list what would run")
    p.add_argument("--strict", action="store_true", help="exit 1 if any run failed")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(fn=cmd_bench)

    p = sub.add_parser("inbox", help="unpack published bundles from inbox/ into shared/")
    p.add_argument("--root", default=".", help="repository root (default: current folder)")
    p.set_defaults(fn=cmd_inbox)

    p = sub.add_parser("validate", help="check a building (and optionally a scenario)")
    p.add_argument("building")
    p.add_argument("scenario", nargs="?")
    p.add_argument("--profiles", action="append", metavar="DIR")
    p.set_defaults(fn=cmd_validate)

    p = sub.add_parser("profiles", help="list usage profiles and score profiles")
    p.add_argument("--profiles", action="append", metavar="DIR")
    p.set_defaults(fn=cmd_profiles)

    p = sub.add_parser("keypad", help="try a key sequence, e.g. elevlab keypad - 2 Confirm")
    p.add_argument("keys", nargs="+")
    p.set_defaults(fn=cmd_keypad)

    args = parser.parse_args(argv)
    if args.command == "compare" and len(args.algorithms) < 2:
        parser.error("compare needs at least two algorithms")
    try:
        return args.fn(args)
    except (ConfigError, ControllerError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

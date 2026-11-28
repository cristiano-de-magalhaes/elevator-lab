"""Parameter sweeps: run the same scenario while changing building or scenario settings.

    name: How big should the cars be?
    building: examples/tower_a.yaml
    scenario: examples/workday_morning.yaml
    algorithms: [algorithms/nearest_car.py, algorithms/round_robin.py]
    replications: 10                 # days per point (default: the scenario's)
    vary:                            # every combination of the values is a point
      - set: building.wings[*].elevators[*].capacity
        values: [10, 13, 16, 20]
      - set: scenario.stress_multiplier
        label: stress                # optional, for tables and charts
        values: [1.0, 1.3]

Paths start with ``building.`` or ``scenario.``; then keys separated by dots. In lists, ``[A]`` picks
the item whose ``id`` is A, ``[0]`` the first item, ``[*]`` every item. Shortcuts:

- ``building.elevators[ID]`` / ``building.elevators[*]``: elevators in any wing
- ``building.wings[A].elevator_count``: how many elevators wing A has (copies of its last one are
  added, or the last ones removed)

Every point uses the same seed, so day i has the same random draws at every point. Changing who
travels (stress, population) changes the days; changing elevators doesn't, so those comparisons are
paired day by day.
"""

from __future__ import annotations

import copy
import itertools
import re
import time

from .errors import ConfigError

_TOKEN = re.compile(r"([^.\[\]]+)|\[([^\]]*)\]")


def parse_path(path: str):
    if not isinstance(path, str) or "." not in path:
        raise ConfigError(f"sweep: path {path!r} must start with 'building.' or 'scenario.'")
    root, rest = path.split(".", 1)
    if root not in ("building", "scenario"):
        raise ConfigError(f"sweep: path {path!r} must start with 'building.' or 'scenario.'")
    tokens = []
    pos = 0
    for m in _TOKEN.finditer(rest):
        if m.start() != pos and rest[pos:m.start()] != ".":
            raise ConfigError(f"sweep: can't read path {path!r}")
        pos = m.end()
        key, sel = m.group(1), m.group(2)
        if key is not None:
            tokens.append(("key", key))
        elif sel == "*":
            tokens.append(("all", None))
        elif sel.lstrip("-").isdigit():
            tokens.append(("idx", int(sel)))
        else:
            tokens.append(("id", sel))
    if pos != len(rest) or not tokens or tokens[-1][0] != "key":
        raise ConfigError(f"sweep: path {path!r} must end with a setting name, e.g. ….capacity")
    if root == "building" and tokens[0] == ("key", "elevators"):       # shortcut: elevators of any wing
        tokens = [("key", "wings"), ("all", None)] + tokens
    return root, tokens


def _resize_wing(wing: dict, n, path):
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise ConfigError(f"{path}: needs a whole number >= 1, got {n!r}")
    els = wing.get("elevators") or []
    if not els:
        raise ConfigError(f"{path}: the wing has no elevator to copy")
    wid = str(wing.get("id", "W"))
    if n <= len(els):
        wing["elevators"] = els[:n]
        return
    used = {str(e.get("id")) for e in els}
    k = len(els)
    while len(els) < n:
        k += 1
        new_id = f"{wid}{k}"
        while new_id in used:
            k += 1
            new_id = f"{wid}{k}"
        used.add(new_id)
        els.append({**copy.deepcopy(els[-1]), "id": new_id})
    wing["elevators"] = els


def set_path(doc: dict, tokens, value, path: str) -> int:
    """Sets value everywhere the path points. Returns how many places were set."""
    def walk(node, i, fanned=False):          # fanned: inside a [*], where an id may be in another item
        kind, arg = tokens[i]
        last = i == len(tokens) - 1
        if kind == "key":
            if not isinstance(node, dict):
                raise ConfigError(f"{path}: '{arg}' is inside something that isn't a mapping")
            if last:
                if arg == "elevator_count" and "elevators" in node:
                    _resize_wing(node, value, path)
                else:
                    node[arg] = copy.deepcopy(value)
                return 1
            if arg not in node or node[arg] is None:
                if tokens[i + 1][0] != "key":
                    raise ConfigError(f"{path}: there is no list '{arg}' here")
                node[arg] = {}
            return walk(node[arg], i + 1, fanned)
        if not isinstance(node, list):
            raise ConfigError(f"{path}: expected a list before '[{'*' if kind == 'all' else arg}]'")
        if kind == "all":
            items = node
        elif kind == "idx":
            if not -len(node) <= arg < len(node):
                raise ConfigError(f"{path}: there is no item [{arg}] (the list has {len(node)})")
            items = [node[arg]]
        else:
            items = [x for x in node if isinstance(x, dict) and str(x.get("id")) == arg]
            if not items and fanned:
                return 0
            if not items:
                ids = [str(x.get("id")) for x in node if isinstance(x, dict)]
                raise ConfigError(f"{path}: no item with id {arg!r} (ids: {ids})")
        return sum(walk(x, i + 1, fanned or kind == "all") for x in items)

    n = walk(doc, 0)
    if n == 0:
        raise ConfigError(f"{path}: matched nothing (check the ids in [...])")
    return n


def parse_vary(vary) -> list[dict]:
    if not isinstance(vary, list) or not vary:
        raise ConfigError("sweep: 'vary' needs a list of {set, values}")
    out = []
    for i, v in enumerate(vary):
        ctx = f"vary[{i}]"
        if not isinstance(v, dict) or "set" not in v or "values" not in v:
            raise ConfigError(f"{ctx}: needs 'set' (a path) and 'values' (a list)")
        unknown = set(v) - {"set", "values", "label"}
        if unknown:
            raise ConfigError(f"{ctx}: unknown settings {sorted(unknown)}")
        vals = v["values"]
        if not isinstance(vals, list) or not vals:
            raise ConfigError(f"{ctx}.values: a non-empty list")
        root, tokens = parse_path(v["set"])
        label = str(v.get("label") or v["set"].split(".")[-1])
        out.append({"set": v["set"], "label": label, "values": vals, "_root": root, "_tokens": tokens})
    if len({v["set"] for v in out}) != len(out):
        raise ConfigError("sweep: the same path is listed twice in 'vary'")
    return out


MAX_POINTS = 200


def expand(building: dict, scenario: dict, vary) -> list[dict]:
    """Every combination of values -> {values, building, scenario}, each checked by the engine."""
    from .model.building import building_from_dict
    from .scenario import scenario_from_dict
    vs = parse_vary(vary)
    combos = list(itertools.product(*[v["values"] for v in vs]))
    if len(combos) > MAX_POINTS:
        raise ConfigError(f"sweep: {len(combos)} combinations is too many (max {MAX_POINTS})")
    points = []
    for combo in combos:
        b, s = copy.deepcopy(building), copy.deepcopy(scenario)
        for v, value in zip(vs, combo):
            set_path(b if v["_root"] == "building" else s, v["_tokens"], value, v["set"])
        where = ", ".join(f"{v['label']} = {value}" for v, value in zip(vs, combo))
        try:
            building_from_dict(b)
            scenario_from_dict(s)
        except ConfigError as e:
            raise ConfigError(f"sweep point ({where}): {e}") from None
        points.append({"values": list(combo), "label": where, "building": b, "scenario": s})
    return points


def public_vary(vary) -> list[dict]:
    return [{k: v[k] for k in ("set", "label", "values")} for v in parse_vary(vary)]


def load_sweep(path):
    from pathlib import Path
    from .util import load_yaml_file
    spec = load_yaml_file(path)
    if not isinstance(spec, dict):
        raise ConfigError(f"{path}: expected a mapping")
    unknown = set(spec) - {"name", "description", "building", "scenario", "algorithms", "replications", "vary",
                           "score_profile", "seed"}
    if unknown:
        raise ConfigError(f"{path}: unknown settings {sorted(unknown)}")
    for k in ("building", "scenario", "algorithms", "vary"):
        if k not in spec:
            raise ConfigError(f"{path}: needs '{k}'")
    base = Path(path).resolve().parent
    return spec, base


def run_sweep(spec: dict, base, *, replications=None, workers=None, progress=None) -> dict:
    """Runs every point with every algorithm (CLI). Same output as the web app's sweep."""
    from pathlib import Path
    from .batch import run_batch
    from .model.building import building_from_dict
    from .scenario import scenario_from_dict
    from .sdk.loader import load_controller
    from .util import load_yaml_file

    def resolve(p):
        p = Path(p)
        if p.is_absolute() or p.exists():
            return p
        for root in (base, *base.parents):        # paths are relative to the sweep file or the repo
            if (root / p).exists():
                return root / p
        return base / p

    building = load_yaml_file(resolve(spec["building"]))
    scenario = load_yaml_file(resolve(spec["scenario"]))
    algos = [load_controller(resolve(a)) for a in spec["algorithms"]]
    points = expand(building, scenario, spec["vary"])
    n = replications or spec.get("replications") or scenario_from_dict(scenario).replications
    t0 = time.perf_counter()
    out_points = []
    total, done = len(points) * len(algos), 0
    for pt in points:
        b, s = building_from_dict(pt["building"]), scenario_from_dict(pt["scenario"])
        batches = []
        for a in algos:
            batches.append(run_batch(b, s, a, replications=n, workers=workers, seed=spec.get("seed"),
                                     score_profile=spec.get("score_profile")))
            done += 1
            if progress:
                progress(done, total, pt["label"], a.name)
        out_points.append({"values": pt["values"], "label": pt["label"], "batches": batches})
    first = out_points[0]["batches"][0]
    return {
        "type": "sweep", "name": str(spec.get("name") or "Sweep"), "description": spec.get("description"),
        "building": first["building"], "scenario": first["scenario"], "seed": first["seed"],
        "replications": n, "score_profile": first["score_profile"], "algorithms": [a.name for a in algos],
        "vary": public_vary(spec["vary"]), "points": out_points, "wall_time_s": round(time.perf_counter() - t0, 2),
    }


def sweep_table(result: dict, profile=None) -> list[dict]:
    """One row per (point, algorithm): score and key metrics, re-scored with `profile` if given."""
    from .leaderboard import rescore
    rows = []
    for pt in result["points"]:
        for b in pt["batches"]:
            bb = rescore(b, profile) if profile else b
            m = bb["metrics"]
            rows.append({"values": pt["values"], "label": pt["label"], "algorithm": bb["algorithm"],
                         "algorithm_hash": bb["algorithm_hash"], "score": bb["score"],
                         "wait_avg": m.get("wait_avg"), "wait_p95": m.get("wait_p95"), "ttd_avg": m.get("ttd_avg"),
                         "energy_m_per_passenger": m.get("energy_m_per_passenger"), "run_id": bb["run_id"]})
    return rows

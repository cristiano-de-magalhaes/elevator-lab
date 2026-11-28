"""Sharing through the GitHub repository (the repository is the database).

Library files (read by the web app at build time, and by `elevlab bench`):

  examples/*.yaml                         buildings and scenarios shipped with the project
  algorithms/*.py                         baseline algorithms
  engine/elevlab/scoring/builtin_scores/  built-in score profiles
  shared/buildings|scenarios|algorithms|scores/   items people published
  shared/results/*.json                   published results and official benchmark results

Publishing: a bundle (`*.elevlab.json`, the same format as the web app's export) is dropped into
`inbox/`, by the web app with a GitHub token or by uploading it on github.com. The library workflow
runs `elevlab inbox`, which checks every item with the engine and turns it into files under
`shared/`; git keeps the history. Bundles that fail the checks move to `inbox/rejected/` with the
reason next to them.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .errors import ConfigError, ControllerError   # stdlib only at import time: the site's bundler uses this module

KINDS = ("building", "scenario", "algorithm", "score")
SHARED_DIRS = {"building": ("buildings", ".yaml"), "scenario": ("scenarios", ".yaml"),
               "algorithm": ("algorithms", ".py"), "score": ("scores", ".yaml")}
BUNDLE_FORMAT = "elevlab-bundle"
MAX_BUNDLE_BYTES = 5_000_000


class BundleError(ValueError):
    pass


def _name(text: str, fallback: str) -> str:
    m = re.search(r"^name:\s*(.+)$", text, re.M) or re.search(r'^\s*name\s*=\s*["\'](.+?)["\']', text, re.M)
    return m.group(1).strip().strip("'\"") if m else fallback


def text_hash(text: str) -> str:
    """Same as the web app's sha256 of an item's text (and, for algorithms, the engine's code hash)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return s[:60] or "item"


def library_items(root) -> list[dict]:
    """Every library item in the repo: {kind, id, file, name, text}. Ids are stable across builds."""
    root = Path(root)
    items: list[dict] = []

    def add(kind, path: Path, item_id):
        text = path.read_text(encoding="utf-8")
        items.append({"kind": kind, "id": item_id, "file": path.relative_to(root).as_posix(),
                      "name": _name(text, path.stem), "text": text})

    for p in sorted((root / "examples").glob("*.yaml")):
        kind = "building" if re.search(r"^wings:", p.read_text(encoding="utf-8"), re.M) else "scenario"
        add(kind, p, f"lib:{p.stem}")
    for p in sorted((root / "algorithms").glob("*.py")):
        add("algorithm", p, f"lib:{p.stem}")
    for p in sorted((root / "engine" / "elevlab" / "scoring" / "builtin_scores").glob("*.yaml")):
        add("score", p, f"lib:score:{p.stem}")
    for kind, (folder, ext) in SHARED_DIRS.items():
        for p in sorted((root / "shared" / folder).glob(f"*{ext}")):
            add(kind, p, f"lib:shared:{kind}:{p.stem}")
    return items


def normalize_result(data: dict) -> dict:
    """Result files may be web-app results ({type, batch…}) or raw `elevlab batch/compare --json` output."""
    if "type" in data:
        return data
    if "runs" in data:
        return {"type": "batch", "batch": data}
    if "batches" in data:
        return {"type": "comparison", "comparison": data.get("comparison"), "batches": data["batches"]}
    raise BundleError("not an Elevator Lab result")


def result_name(data: dict) -> str:
    b = data.get("batch") or (data.get("batches") or [{}])[0]
    prefix = "Live · " if data.get("type") == "live" else ("Comparison · " if data.get("type") == "comparison" else "")
    algo = "" if data.get("type") == "comparison" else f"{b.get('algorithm', '?')} · "
    return f"{prefix}{algo}{b.get('building', '?')} · {b.get('scenario', '?')}"


def result_items(root) -> list[dict]:
    """Published results: {kind: "result", id, file, name, data}."""
    root = Path(root)
    out = []
    for p in sorted((root / "shared" / "results").glob("*.json")):
        try:
            data = normalize_result(json.loads(p.read_text(encoding="utf-8")))
        except (ValueError, BundleError):
            continue
        out.append({"kind": "result", "id": f"lib:result:{p.stem}", "file": p.relative_to(root).as_posix(),
                    "name": data.get("name") or result_name(data), "data": data})
    return out


def known_run_ids(root) -> set[str]:
    ids = set()
    for r in result_items(root):
        d = r["data"]
        for b in ([d["batch"]] if d.get("batch") else []) + list(d.get("batches") or []):
            if d.get("type") != "live" and b.get("run_id"):
                ids.add(b["run_id"])
    return ids


# --- checking items with the engine -------------------------------------------------------------

def check_item(kind: str, text: str) -> str:
    """Raises ConfigError/ControllerError if the item doesn't load. Returns its display name."""
    from .util import yaml_load
    if kind == "algorithm":
        from .sdk.loader import load_controller_from_source
        return load_controller_from_source(text, "algorithm.py").name
    try:
        data = yaml_load(text)
    except Exception as e:
        raise ConfigError(f"not valid YAML: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError("expected a YAML mapping")
    if kind == "building":
        from .model.building import building_from_dict
        return building_from_dict(data).name
    if kind == "scenario":
        from .scenario import scenario_from_dict
        return scenario_from_dict(data).name
    from .scoring.score_profile import score_profile_from_dict
    return score_profile_from_dict(data).name


def _check_result(data: dict):
    if data.get("type") not in ("batch", "comparison", "live"):
        raise BundleError(f"unknown result type {data.get('type')!r}")
    batches = [data["batch"]] if data.get("batch") else list(data.get("batches") or [])
    if not batches:
        raise BundleError("result has no batches")
    for b in batches:
        for key in ("run_id", "benchmark_id", "algorithm_hash", "runs", "seed", "engine_version"):
            if key not in b:
                raise BundleError(f"result is missing {key!r} (made before engine 0.5? re-run it)")


# --- unpacking bundles --------------------------------------------------------------------------

@dataclass
class UnpackReport:
    source: str
    author: str | None = None
    written: list[str] = field(default_factory=list)      # repo-relative paths
    unchanged: list[str] = field(default_factory=list)    # items already in the library (same text)
    skipped: list[str] = field(default_factory=list)      # results already published

    def summary(self) -> str:
        parts = [f"{len(self.written)} file(s) written"]
        if self.unchanged:
            parts.append(f"{len(self.unchanged)} already in the library")
        if self.skipped:
            parts.append(f"{len(self.skipped)} result(s) already published")
        return f"{self.source}: " + ", ".join(parts) + (f" (by {self.author})" if self.author else "")


def _clean_author(a) -> str | None:
    if not isinstance(a, str):
        return None
    a = re.sub(r"[^\w .,'@()-]", "", a).strip()[:60]
    return a or None


def unpack_bundle(bundle: dict, root, source: str = "bundle") -> UnpackReport:
    """Check every item, then write them under shared/. Nothing is written if anything fails."""
    from .util import stable_hash
    root = Path(root)
    if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT or not isinstance(bundle.get("items"), list):
        raise BundleError("not an Elevator Lab bundle (format must be 'elevlab-bundle')")
    report = UnpackReport(source=source, author=_clean_author(bundle.get("author")))
    published = str(bundle.get("exported") or "")[:40] or None

    by_hash = {(it["kind"], text_hash(it["text"])): it for it in library_items(root)}
    taken = {p.as_posix() for p in (root / "shared").rglob("*") if p.is_file()} if (root / "shared").exists() else set()
    writes: dict[Path, str] = {}
    id_map: dict[str, str] = {}

    items = bundle["items"]
    for it in items:
        kind = it.get("kind") if isinstance(it, dict) else None
        if kind not in KINDS:
            continue
        text = it.get("text")
        if not isinstance(text, str) or not text.strip():
            raise BundleError(f"{kind} {it.get('name')!r} has no text")
        label = f"{kind} {it.get('name')!r}"
        try:
            name = check_item(kind, text)
        except (ConfigError, ControllerError) as e:
            raise BundleError(f"{label}: {e}") from e
        known = by_hash.get((kind, text_hash(text)))
        if known:
            id_map[str(it.get("id"))] = known["id"]
            report.unchanged.append(known["file"])
            continue
        folder, ext = SHARED_DIRS[kind]
        slug = slugify(name or str(it.get("name") or kind))
        path = root / "shared" / folder / f"{slug}{ext}"
        n = 2
        while path in writes:                                   # two items with the same name in one bundle
            path = root / "shared" / folder / f"{slug}_{n}{ext}"
            n += 1
        writes[path] = text                                     # same name as a published file = new version
        id_map[str(it.get("id"))] = f"lib:shared:{kind}:{path.stem}"
        by_hash[(kind, text_hash(text))] = {"id": id_map[str(it.get("id"))], "file": path.relative_to(root).as_posix()}

    existing_runs = known_run_ids(root)
    for it in items:
        if not isinstance(it, dict) or it.get("kind") != "result":
            continue
        try:
            data = normalize_result(it.get("data") or {})
            _check_result(data)
        except BundleError as e:
            raise BundleError(f"result {it.get('name')!r}: {e}") from e
        mapped = lambda i: id_map.get(str(i)) or (i if isinstance(i, str) and i.startswith("lib:") else None)
        common = {"building_id": mapped(data.get("building_id")), "scenario_id": mapped(data.get("scenario_id")),
                  "ran_on": data.get("ran_on") or "browser", "published_by": report.author, "published": published}
        if data["type"] == "comparison":                         # stored as one file per algorithm
            ids = data.get("algorithm_ids") or []
            parts = [({"type": "batch", "batch": b, "algorithm_ids": [mapped(ids[k]) if k < len(ids) else None]}, b["run_id"])
                     for k, b in enumerate(data["batches"])]
        elif data["type"] == "batch":
            parts = [({**data, "algorithm_ids": [mapped(i) for i in data.get("algorithm_ids") or []]}, data["batch"]["run_id"])]
        else:
            live = {**data, "algorithm_ids": [mapped(i) for i in data.get("algorithm_ids") or []]}
            parts = [(live, "live-" + stable_hash({"run": data["batch"]["run_id"], "i": data.get("interventions")})[:12])]
        for part, stem in parts:
            path = root / "shared" / "results" / f"{stem}.json"
            if (part["type"] != "live" and stem in existing_runs) or path.as_posix() in taken or path in writes:
                report.skipped.append(path.relative_to(root).as_posix())
                continue
            writes[path] = json.dumps({**part, **common}, indent=1, sort_keys=True) + "\n"

    for path, text in writes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        report.written.append(path.relative_to(root).as_posix())
    return report


def unpack_inbox(root) -> tuple[list[UnpackReport], list[tuple[str, str]]]:
    """Unpack every bundle in inbox/. Returns (reports, [(rejected file, reason)])."""
    root = Path(root)
    inbox = root / "inbox"
    reports, rejected = [], []
    for p in sorted(inbox.glob("*.json")) if inbox.exists() else []:
        try:
            if p.stat().st_size > MAX_BUNDLE_BYTES:
                raise BundleError(f"bundle is larger than {MAX_BUNDLE_BYTES // 1_000_000} MB")
            try:
                bundle = json.loads(p.read_text(encoding="utf-8"))
            except ValueError as e:
                raise BundleError(f"not valid JSON: {e}") from e
            reports.append(unpack_bundle(bundle, root, source=p.name))
            p.unlink()
        except BundleError as e:
            dest = inbox / "rejected"
            dest.mkdir(exist_ok=True)
            shutil.move(str(p), dest / p.name)
            (dest / f"{p.name}.error.txt").write_text(f"{e}\n", encoding="utf-8")
            rejected.append((p.name, str(e)))
    return reports, rejected

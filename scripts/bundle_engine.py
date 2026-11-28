"""Bundle the Python engine and the repo's library for the web app.

Writes (both generated, git-ignored):
  web/public/engine/elevlab.zip   the elevlab package, unpacked into Pyodide's filesystem
  web/public/engine/manifest.json version + content hash (used to bust browser caches)
  web/public/library.json         buildings, scenarios, algorithms and score profiles (see elevlab/sharing.py)
  web/public/results.json         published results from shared/results/
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine" / "elevlab"
OUT = ROOT / "web" / "public"


def bundle_engine() -> dict:
    buf = io.BytesIO()
    files = sorted(p for p in ENGINE.rglob("*")
                   if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py", ".yaml", ".yml"))
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            info = zipfile.ZipInfo(str(p.relative_to(ENGINE.parent)), date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, p.read_bytes())            # fixed timestamps -> reproducible zip
    data = buf.getvalue()
    version = re.search(r'__version__ = "([^"]+)"', (ENGINE / "__init__.py").read_text()).group(1)
    (OUT / "engine").mkdir(parents=True, exist_ok=True)
    (OUT / "engine" / "elevlab.zip").write_bytes(data)
    manifest = {"version": version, "sha256": hashlib.sha256(data).hexdigest()[:16], "files": len(files)}
    (OUT / "engine" / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def bundle_library() -> dict:
    """library.json: every library item (also shared/); results.json: published results."""
    sys.path.insert(0, str(ROOT / "engine"))
    from elevlab.sharing import library_items, result_items   # stdlib only: no numpy/yaml needed here

    lib = {"buildings": [], "scenarios": [], "algorithms": [], "scores": []}
    for it in library_items(ROOT):
        lib[f"{it['kind']}s"].append({k: it[k] for k in ("id", "file", "name", "text")})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "library.json").write_text(json.dumps(lib, indent=1))
    results = [{k: it[k] for k in ("id", "file", "name", "data")} for it in result_items(ROOT)]
    (OUT / "results.json").write_text(json.dumps({"results": results}, separators=(",", ":")))
    return {**{k: len(v) for k, v in lib.items()}, "results": len(results)}


if __name__ == "__main__":
    m = bundle_engine()
    counts = bundle_library()
    print(f"engine {m['version']} ({m['files']} files, #{m['sha256']}) | library {counts}", file=sys.stderr)

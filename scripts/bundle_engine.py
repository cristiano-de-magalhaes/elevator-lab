"""Bundle the Python engine and the repo's library for the web app.

Writes (both generated, git-ignored):
  web/public/engine/elevlab.zip   the elevlab package, unpacked into Pyodide's filesystem
  web/public/engine/manifest.json version + content hash (used to bust browser caches)
  web/public/library.json         buildings, scenarios and algorithms from examples/ and algorithms/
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


def _name(text: str, fallback: str) -> str:
    m = re.search(r"^name:\s*(.+)$", text, re.M) or re.search(r'^\s*name\s*=\s*"([^"]+)"', text, re.M)
    return m.group(1).strip().strip("'\"") if m else fallback


def bundle_library() -> dict:
    lib = {"buildings": [], "scenarios": [], "algorithms": []}
    for p in sorted((ROOT / "examples").glob("*.yaml")):
        text = p.read_text(encoding="utf-8")
        kind = "buildings" if re.search(r"^wings:", text, re.M) else "scenarios"
        lib[kind].append({"id": f"lib:{p.stem}", "file": f"examples/{p.name}", "name": _name(text, p.stem), "text": text})
    for p in sorted((ROOT / "algorithms").glob("*.py")):
        text = p.read_text(encoding="utf-8")
        lib["algorithms"].append({"id": f"lib:{p.stem}", "file": f"algorithms/{p.name}", "name": _name(text, p.stem), "text": text})
    lib["scores"] = []
    for p in sorted((ENGINE / "scoring" / "builtin_scores").glob("*.yaml")):
        text = p.read_text(encoding="utf-8")
        lib["scores"].append({"id": f"lib:score:{p.stem}", "file": f"engine/elevlab/scoring/builtin_scores/{p.name}",
                              "name": _name(text, p.stem), "text": text})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "library.json").write_text(json.dumps(lib, indent=1))
    return {k: len(v) for k, v in lib.items()}


if __name__ == "__main__":
    m = bundle_engine()
    counts = bundle_library()
    print(f"engine {m['version']} ({m['files']} files, #{m['sha256']}) | library {counts}", file=sys.stderr)

"""Load a user algorithm from a .py file or from source text (the browser uses the latter)."""

from __future__ import annotations

import hashlib
import re
import types
from dataclasses import dataclass
from pathlib import Path

from ..errors import ControllerError
from .controller import Controller


@dataclass(frozen=True)
class LoadedAlgorithm:
    controller: Controller
    name: str
    code_hash: str
    source: str


def load_controller_from_source(code: str, filename: str = "<algorithm>") -> LoadedAlgorithm:
    stem = re.sub(r"\W", "_", Path(filename).stem) or "algorithm"
    module = types.ModuleType(f"elevlab_user_{stem}")
    module.__file__ = filename
    try:
        exec(compile(code, filename, "exec"), module.__dict__)
    except Exception as e:
        raise ControllerError(f"{filename}: failed to load: {type(e).__name__}: {e}") from e

    chosen = module.__dict__.get("CONTROLLER")
    if chosen is None:
        classes = [
            v for v in module.__dict__.values()
            if isinstance(v, type) and issubclass(v, Controller) and v is not Controller
            and v.__module__ == module.__name__
        ]
        if not classes:
            raise ControllerError(f"{filename}: no class subclassing elevlab.sdk.Controller found")
        if len(classes) > 1:
            names = ", ".join(c.__name__ for c in classes)
            raise ControllerError(f"{filename}: several controllers ({names}); set CONTROLLER = YourClass")
        chosen = classes[0]
    if not (isinstance(chosen, type) and issubclass(chosen, Controller)):
        raise ControllerError(f"{filename}: CONTROLLER must be a Controller subclass")
    try:
        instance = chosen()
    except Exception as e:
        raise ControllerError(f"{filename}: {chosen.__name__}() failed: {e}") from e
    return LoadedAlgorithm(
        controller=instance,
        name=getattr(instance, "name", chosen.__name__) or chosen.__name__,
        code_hash=hashlib.sha256(code.encode("utf-8")).hexdigest(),
        source=code,
    )


def load_controller(path) -> LoadedAlgorithm:
    path = Path(path)
    if not path.exists():
        raise ControllerError(f"algorithm file not found: {path}")
    return load_controller_from_source(path.read_text(encoding="utf-8"), str(path))

"""Event log: every meaningful thing that happens, with a running hash.

The hash proves repeatability (same seed -> same hash). Keeping the events in memory is optional;
later phases use them for replays.
"""

from __future__ import annotations

import hashlib
import json


class Recorder:
    def __init__(self, keep_events: bool = False):
        self.keep = keep_events
        self.events: list[tuple] = []
        self.count = 0
        self._h = hashlib.sha256()

    def emit(self, t: float, kind: str, **data):
        ev = (round(t, 4), kind, data)
        self._h.update(json.dumps(ev, sort_keys=True, separators=(",", ":")).encode())
        self.count += 1
        if self.keep:
            self.events.append(ev)

    @property
    def digest(self) -> str:
        return self._h.hexdigest()

    def write_jsonl(self, path):
        with open(path, "w", encoding="utf-8") as f:
            for t, kind, data in self.events:
                f.write(json.dumps({"t": t, "kind": kind, **data}, sort_keys=True) + "\n")

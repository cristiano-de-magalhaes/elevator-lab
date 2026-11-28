"""Random wing choice: a passenger walks to one of the wings that can take them directly.

Wings that can't take the passenger are never chosen. Among the others, the weight is set by the
scenario's ``traffic.wing_choice``:

- ``equal`` (default): every suitable wing is equally likely
- ``by_elevators``: weight = number of the wing's elevators serving origin and destination
- ``{A: 2, B: 1}``: explicit weights per wing (missing wings get 1)
"""

from __future__ import annotations


class WingChooser:
    def __init__(self, building, rule="equal"):
        self.building = building
        self.rule = rule
        self._cache: dict[tuple, list[tuple[str, float]]] = {}

    def _weight(self, wing, n_suitable: int) -> float:
        if self.rule == "by_elevators":
            return float(n_suitable)
        if isinstance(self.rule, dict):
            return float(self.rule.get(wing.id, 1.0))
        return 1.0

    def options(self, origin: int, destination: int, what: str = "people") -> list[tuple[str, float]]:
        key = (origin, destination, what)
        if key not in self._cache:
            opts = []
            for w in self.building.wings:
                n = sum(1 for e in w.elevators if e.carries(what) and e.serves(origin) and e.serves(destination))
                weight = self._weight(w, n) if n else 0.0
                if weight > 0:
                    opts.append((w.id, weight))
            self._cache[key] = opts
        return self._cache[key]

    def choose(self, origin: int, destination: int, rng, what: str = "people") -> str | None:
        u = float(rng.random())  # always draw, so the random stream stays aligned
        opts = self.options(origin, destination, what)
        if not opts:
            return None
        total = sum(n for _, n in opts)
        acc = 0
        for wing_id, n in opts:
            acc += n
            if u * total < acc:
                return wing_id
        return opts[-1][0]

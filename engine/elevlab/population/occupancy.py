"""Turn `floor_groups` (batch or single-floor settings) into a population per floor.

Later groups override earlier ones, so you can set a batch ("2..29": office) and then override a
single floor ("12": restaurant). ``population: auto`` spreads whatever is left of the building's
``normal_capacity`` evenly over the auto floors.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..errors import ConfigError
from ..model.floors import parse_floor_set

AUTO = "auto"


@dataclass(frozen=True)
class FloorInfo:
    number: int
    profile: str | None
    population: int


def expand_floor_groups(groups, lowest: int, highest: int, normal_capacity: int):
    """Returns (dict floor -> FloorInfo, list of warnings)."""
    profile: dict[int, str | None] = {f: None for f in range(lowest, highest + 1)}
    population: dict[int, int | str] = {f: 0 for f in range(lowest, highest + 1)}
    warnings: list[str] = []

    for i, group in enumerate(groups or []):
        ctx = f"floor_groups[{i}]"
        if not isinstance(group, dict) or "floors" not in group:
            raise ConfigError(f"{ctx}: needs at least a 'floors' entry")
        unknown = set(group) - {"floors", "profile", "population"}
        if unknown:
            raise ConfigError(f"{ctx}: unknown settings {sorted(unknown)}")
        floors = parse_floor_set(group["floors"], lowest, highest, ctx)
        for f in floors:
            if "profile" in group:
                profile[f] = group["profile"]
            if "population" in group:
                pop = group["population"]
                if pop == AUTO:
                    population[f] = AUTO
                else:
                    try:
                        pop = int(pop)
                    except (TypeError, ValueError):
                        raise ConfigError(f"{ctx}: population must be a number or 'auto'") from None
                    if pop < 0:
                        raise ConfigError(f"{ctx}: population can't be negative")
                    population[f] = pop

    explicit = sum(p for p in population.values() if p != AUTO)
    auto_floors = sorted(f for f, p in population.items() if p == AUTO)
    if auto_floors:
        remainder = normal_capacity - explicit
        if remainder < 0:
            warnings.append(
                f"floors set explicitly already hold {explicit} people, above normal_capacity "
                f"{normal_capacity}; 'auto' floors get 0"
            )
            remainder = 0
        each, extra = divmod(remainder, len(auto_floors))
        for i, f in enumerate(auto_floors):
            population[f] = each + (1 if i < extra else 0)

    total = sum(population.values())
    if normal_capacity and total != normal_capacity:
        warnings.append(f"floor populations add up to {total}, normal_capacity is {normal_capacity}")

    infos = {f: FloorInfo(f, profile[f], int(population[f])) for f in range(lowest, highest + 1)}
    return infos, warnings

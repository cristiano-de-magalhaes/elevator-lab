from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    """An instruction for one car. Return them from controller hooks as {car_id: Command | [Command]}."""

    kind: str
    floor: int

    @staticmethod
    def add_stop(floor: int) -> "Command":
        """Stop at this floor (doors open). The car orders its stops with `next_stop` (LOOK by default)."""
        return Command("add_stop", int(floor))

    @staticmethod
    def remove_stop(floor: int) -> "Command":
        """Cancel a stop you added. Stops for people inside or keypad pickups can't be removed."""
        return Command("remove_stop", int(floor))

    @staticmethod
    def go_to(floor: int) -> "Command":
        """Go to this floor next (before other stops) and open the doors."""
        return Command("go_to", int(floor))

    @staticmethod
    def park(floor: int) -> "Command":
        """Move to this floor next without opening the doors (e.g. park an idle car)."""
        return Command("park", int(floor))

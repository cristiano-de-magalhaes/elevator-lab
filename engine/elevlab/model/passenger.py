from __future__ import annotations

from dataclasses import dataclass, field

from ..util import sign

ARRIVING = "arriving"   # walking up / typing on the keypad / pressing the button
WAITING = "waiting"     # call registered, waiting at the hall
RIDING = "riding"
DONE = "done"
STRANDED = "stranded"     # no wing can take them from where they are


@dataclass(slots=True)
class Passenger:
    id: int
    spawn_t: float              # arrives at the hall (all waits are measured from here)
    origin: int
    destination: int
    wing: str
    mode: str                   # "up_down" or "keypad" (what this passenger actually uses)
    key_factor: float = 1.0     # personal typing speed multiplier
    keys: list = field(default_factory=list)
    code: str | None = None     # special code used, if any
    flags: dict = field(default_factory=dict)
    call_t: float | None = None
    board_t: float | None = None
    arrive_t: float | None = None
    car: str | None = None
    assigned_car: str | None = None
    state: str = ARRIVING
    refusals: int = 0           # times a full car left without them
    keys_pressed: int = 0
    cancels: int = 0
    invalid_entries: int = 0
    reassignments: int = 0
    kind: str = "trip"          # arrival, lunch_out, interfloor, visitor_in, ...
    start_floor: int = 0        # where the trip began (origin changes if evicted from a broken car)
    leader_id: int | None = None  # keypad group member who lets this passenger's leader type
    evictions: int = 0          # times their car broke down with them inside
    size: int = 1               # places taken in a car (a person = 1, a freight load more)
    final_destination: int | None = None   # trip with transfers: where they finally go
    legs: list = field(default_factory=list)  # later legs still to ride: [(to floor, wing), ...]
    transfers: int = 0          # elevator changes made
    leg_start: float | None = None         # second leg: reached the next hall at this time
    extra_wait: float = 0.0     # waiting on later legs (added to the first wait)

    @property
    def is_freight(self) -> bool:
        return self.kind == "freight"

    @property
    def what(self) -> str:
        return "freight" if self.kind == "freight" else "people"

    @property
    def direction(self) -> int:
        return sign(self.destination - self.origin)

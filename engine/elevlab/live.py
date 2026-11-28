"""Live mode and replays: step a simulation in chunks and emit compact frames for a viewer.

A session is fully described by (building, scenario, algorithm, seed, replication, interventions).
Interventions are applied at exact ticks and recorded as events, so the same description always
replays the same day — that's how the web app "rewinds": it starts a new session with the extra
intervention and silently re-simulates up to that moment.

Frame format (kept small, sent to the browser every `every_ticks` ticks):
    {"t": seconds,
     "c": [[position_floors, load, state, travel_dir, announced_dir, target|None, n_stops], ...],  # per car
     "w": [[wing_index, floor, waiting_up, waiting_down, longest_wait_s], ...],                  # halls
     "k": [[wing_index, floor, people_typing], ...]}
"""

from __future__ import annotations

from .calls.modes import KEYPAD
from .errors import ConfigError
from .sim.car import DOORS_CLOSING, DOORS_OPEN, DOORS_OPENING, IDLE, MOVING, OUT_OF_SERVICE
from .sim.simulator import Simulator

STATE_CODES = {IDLE: 0, MOVING: 1, DOORS_OPENING: 2, DOORS_OPEN: 3, DOORS_CLOSING: 4, OUT_OF_SERVICE: 5}
FORWARDED_EVENTS = {"assign", "invalid_entry", "refused", "out_of_service", "back_in_service", "evicted",
                    "stranded", "mode_changed", "changed_wing", "intervention", "unassigned"}
INTERVENTIONS = ("call_mode", "car_out", "car_back", "crowd")


def apply_intervention(sim: Simulator, iv: dict):
    kind = iv.get("kind")
    if kind == "call_mode":
        sim.set_call_mode(str(iv["wing"]), str(iv["mode"]))
    elif kind == "car_out":
        sim.take_out_of_service(str(iv["car"]))
    elif kind == "car_back":
        sim.return_to_service(str(iv["car"]))
    elif kind == "crowd":
        dest = iv.get("destination")
        sim.inject_crowd(int(iv.get("n", 10)), int(iv["origin"]), None if dest in (None, "") else int(dest))
    else:
        raise ConfigError(f"unknown intervention {kind!r} (choose from {list(INTERVENTIONS)})")


class LiveSession:
    def __init__(self, sim: Simulator, interventions: list[dict] | None = None):
        self.sim = sim
        self.interventions = sorted((dict(iv) for iv in interventions or []), key=lambda iv: int(iv["tick"]))
        for iv in self.interventions:
            if int(iv["tick"]) < 0:
                raise ConfigError("intervention tick can't be negative")
        self._next_iv = 0
        self._event_pos = 0
        self._first_frame_sent = False
        self.wing_index = {w.id: i for i, w in enumerate(sim.building.wings)}
        sim.rec.keep = True
        self._bound_fast_forward()

    # ------------------------------------------------------------------ stepping
    def _bound_fast_forward(self):
        # Only interventions may cap fast-forwarding: capping at chunk boundaries would call the
        # algorithm on extra ticks and could make a replay differ from the same batch day.
        pending = self._next_iv < len(self.interventions)
        self.sim.max_fast_forward_tick = int(self.interventions[self._next_iv]["tick"]) if pending else None

    def _apply_due(self):
        while self._next_iv < len(self.interventions) and int(self.interventions[self._next_iv]["tick"]) <= self.sim.tick:
            apply_intervention(self.sim, self.interventions[self._next_iv])
            self._next_iv += 1
        self._bound_fast_forward()

    def run_to_tick(self, tick: int):
        """Advance silently (no frames) to `tick`, applying interventions on the way."""
        while self.sim.tick < tick and not self.sim.finished():
            self._apply_due()
            self.sim.step()
        self._event_pos = len(self.sim.rec.events)     # history before `tick` is not re-sent...
        self._apply_due()                               # ...but what the intervention causes is

    def advance(self, until_t: float, every_ticks: int = 2, max_frames: int = 4000) -> dict:
        sim = self.sim
        frames = []
        if not self._first_frame_sent:
            frames.append(self.frame())
            self._first_frame_sent = True
        last = sim.tick
        while not sim.finished() and sim.t < until_t and len(frames) < max_frames:
            self._apply_due()
            sim.step()
            if sim.tick - last >= every_ticks or sim.finished():
                frames.append(self.frame())
                last = sim.tick
        return {"frames": frames, "events": self.new_events(), "done": sim.finished(), "t": sim.t,
                "kpis": self.kpis()}

    # ------------------------------------------------------------------ views
    def frame(self) -> dict:
        sim = self.sim
        cars = [[round(c.position_floors, 3), len(c.passengers), STATE_CODES[c.state], c.travel_dir, c.announced,
                 c.target, len(c.cabin_stops) + len(c.assigned_stops) + len(c.keypad_stops), 1 if c.has_freight else 0]
                for c in sim.cars.values()]
        halls = []
        for (wing, floor), lst in sim.waiting.items():
            if lst:
                up = sum(1 for p in lst if p.direction > 0)
                longest = max(sim.t - p.spawn_t for p in lst)
                halls.append([self.wing_index[wing], floor, up, len(lst) - up, round(longest, 1)])
        typing: dict[tuple, int] = {}
        for _, pid in sim.typing:
            p = sim.passengers[pid]
            key = (self.wing_index[p.wing], p.origin)
            typing[key] = typing.get(key, 0) + 1
        return {"t": round(sim.t, 3), "c": cars, "w": halls, "k": [[w, f, n] for (w, f), n in typing.items()]}

    def new_events(self) -> list[dict]:
        sim = self.sim
        out = []
        for t, kind, data in sim.rec.events[self._event_pos:]:
            if kind not in FORWARDED_EVENTS:
                continue
            ev = {"t": t, "kind": kind, **data}
            if "p" in data and isinstance(data["p"], int):
                p = sim.passengers[data["p"]]
                ev.update(origin=p.origin, dest=p.destination, wing=p.wing, mode=p.mode, flags=p.flags)
                if kind == "assign" and p.mode == KEYPAD:
                    ev["keys"] = list(p.keys)
            out.append(ev)
        self._event_pos = len(sim.rec.events)
        return out

    def kpis(self) -> dict:
        sim = self.sim
        boarded = [p.board_t - p.spawn_t for p in sim.passengers if p.board_t is not None]
        waiting = [sim.t - p.spawn_t for lst in sim.waiting.values() for p in lst]
        return {
            "passengers": len(sim.passengers),
            "delivered": sum(1 for p in sim.passengers if p.arrive_t is not None),
            "riding": sim.riding,
            "waiting": len(waiting),
            "wait_avg": round(sum(boarded) / len(boarded), 1) if boarded else None,
            "longest_waiting_now": round(max(waiting), 1) if waiting else 0,
            "breakdowns": sum(c.breakdowns for c in sim.cars.values()),
            "out_of_service": [c.id for c in sim.cars.values() if not c.in_service],
            "call_modes": dict(sim.call_modes),
        }

    def layout(self) -> dict:
        b, sc = self.sim.building, self.sim.scenario
        return {
            "name": b.name, "lowest": b.lowest, "highest": b.highest, "lobby_floors": list(b.lobby_floors),
            "floor_height_m": b.floor_height_m,
            "wings": [{"id": w.id, "call_mode": self.sim.call_modes[w.id],
                       "start_mode": sc.call_mode_override.get(w.id, w.call_mode), "keypad_floors": list(w.keypad_floors),
                       "keys": list(w.keypad.keys),
                       "cars": [{"id": e.id, "capacity": e.capacity, "served": list(e.served_floors)}
                                for e in w.elevators]} for w in b.wings],
            "populated": [f for f in b.floor_numbers if b.floors[f].population > 0],
            "tick_s": sc.tick_s, "window_start": sc.window_start, "duration_s": sc.duration_s,
            "drain_s": sc.drain_s, "long_wait_s": sc.long_wait_s, "model": sc.model,
            "scenario": sc.name, "algorithm": self.sim.algorithm_name, "seed": self.sim.seed,
            "replication": self.sim.replication, "t": self.sim.t,
        }

    def finish(self):
        while not self.sim.finished():
            self._apply_due()
            self.sim.step()
        return self.sim.result()

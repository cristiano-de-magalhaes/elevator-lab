# Algorithm SDK (engine 0.5.0)

Source of truth: `engine/elevlab/sdk/` (`controller.py`, `commands.py`, `state.py`).

## Skeleton

```python
"""Plain-language description of the rule."""

from elevlab.sdk import Command, Controller


class MyAlgorithm(Controller):
    name = "My algorithm"
    supports = {"up_down", "keypad", "hybrid"}

    def setup(self, building, rng):            # once; rng = seeded numpy Generator
        self.rng = rng

    def on_tick(self, state):                  # every tick: up/down hall calls
        commands = {}
        for call in state.pending_hall_calls():
            cars = [state.car(c) for c in call.eligible_cars]
            cars = [c for c in cars if c.in_service and c.free_space > 0]
            if cars:
                car = min(cars, key=lambda c: abs(c.position - call.floor))
                commands.setdefault(car.id, []).append(Command.add_stop(call.floor))
        return commands

    def assign(self, call, state):             # keypad: choose a car now, return its id
        return min(state.feasible_cars(call), key=lambda c: abs(c.position - call.floor)).id
```

## Hooks (override what you need)

| Hook | When | Returns |
|---|---|---|
| `setup(building, rng)` | before the run | nothing |
| `on_tick(state)` | every tick | commands or None |
| `assign(call, state)` | a keypad passenger (or freight) confirmed a destination | car id (from `feasible_cars`) |
| `next_stop(car, state)` | car needs its next target | floor or None (default `car.look_next_stop()`) |
| `resolve_code(code, call, state)` | someone typed a `*` code | dict like `{"destination": 12, "priority": True}` or None (fall back to the building's rules) |
| `on_hall_call(call, state)` | a button was pressed | commands or None |
| `on_car_arrived(car, floor, state)` | doors open at a floor | commands or None |
| `on_car_idle(car, state)` | car has nothing to do | commands or None (e.g. park) |
| `on_mode_changed(wing, mode, state)` | wing switched call mode | commands or None |
| `on_breakdown(car, state)` / `on_repair(car, state)` | service changes | commands or None |

Commands are `{car_id: Command}` or `{car_id: [Command, ...]}`.

## Commands

- `Command.add_stop(f)`: stop at f (doors open); order decided by `next_stop`
- `Command.remove_stop(f)`: cancel a stop you added (not cabin or keypad stops)
- `Command.go_to(f)`: go to f next, open doors
- `Command.park(f)`: go to f next, doors stay shut

The engine enforces capacity, served floors and braking distance; invalid commands are rejected
and counted (`rejected_commands`, `rejected_assignments`), never crash the run.

## State (`state`)

- `state.time`: seconds since the start; `state.floors`; `state.building` (lowest, highest,
  lobby_floors, wings, floors[f].population/profile…)
- `state.cars`, `state.car(id)`, `state.wings`, `state.wing(id)`, `state.call_mode(wing_id)`
- `state.hall_calls(wing=None)`: lit buttons, `state.pending_hall_calls(wing=None)` (no car going there yet)
- `state.destination_calls(wing=None)`: keypad passengers still waiting
- `state.feasible_cars(call)`: in-service cars of the call's wing serving its floor and destination
  and carrying what it is (people or freight)

`HallCall`: `wing, floor, direction (+1/-1), since, assigned_cars, eligible_cars`.
`DestinationCall`: `id, wing, floor, destination, direction, since, code, flags, assigned_car, freight, size`.
`WingView`: `id, call_mode, keypad_floors, elevators, serves(f)`.

## Car (`CarView`)

`id, wing, capacity, load` (places taken), `free_space` (0 while carrying freight), `use`,
`has_freight, state, position` (float floors), `floor` (nearest), `speed_mps,
direction` (+1/-1 moving, else 0), `last_direction, announced_direction, is_moving, doors_open,
doors_closing, is_idle, stops, cabin_stops, assigned_stops, keypad_stops, target, in_service,
served_floors, serves(f), can_stop_at(f)` (serves it and can still brake), `look_next_stop()`,
`spec` (ElevatorSpec: speeds, door times…).

## Loading rules

One `Controller` subclass per file (or `CONTROLLER = Class`). Standard library + numpy only.
`name` is what tables and leaderboards show.

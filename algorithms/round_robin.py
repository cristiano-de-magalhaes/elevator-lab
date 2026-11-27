"""Round robin: hand out calls to the cars of a wing in turn, ignoring where they are.

A deliberately naive baseline: anything smarter should beat it.
"""

from elevlab.sdk import Command, Controller


class RoundRobin(Controller):
    name = "Round robin"
    supports = {"up_down", "keypad", "hybrid"}

    def setup(self, building, rng):
        self.turn = {w.id: 0 for w in building.wings}

    def _next_car(self, cars, wing):
        if not cars:
            return None
        car = cars[self.turn[wing] % len(cars)]
        self.turn[wing] += 1
        return car

    def on_tick(self, state):
        commands = {}
        for call in state.pending_hall_calls():
            cars = [c for c in state.wing(call.wing).elevators if c.in_service and c.id in call.eligible_cars]
            car = self._next_car(cars, call.wing)
            if car is not None:
                commands.setdefault(car.id, []).append(Command.add_stop(call.floor))
        return commands

    def assign(self, call, state):
        return self._next_car(state.feasible_cars(call), call.wing).id

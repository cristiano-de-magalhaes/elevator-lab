"""Nearest car: send the closest *suitable* car to each call.

A car is suitable for a call at floor F going in direction D if it is
  - idle and empty, or
  - already heading towards F in direction D (and, if moving, can still brake for F).
Cost = distance in floors + a small penalty per stop it already has.

Keypad mode: the same cost picks a car right away; if no car is suitable, the least-bad one is
chosen (cars that would first go the other way get a big penalty).
"""

from elevlab.sdk import Command, Controller


class NearestCar(Controller):
    name = "Nearest car"
    supports = {"up_down", "keypad", "hybrid"}

    def setup(self, building, rng):
        self.n_floors = building.highest - building.lowest + 1

    def _suitable_cost(self, car, floor, direction):
        if not (car.in_service and car.serves(floor)) or car.free_space <= 0:
            return None
        distance = abs(car.position - floor)
        if car.is_idle and car.load == 0:
            return distance
        heading = car.direction if car.is_moving else (car.announced_direction or car.last_direction)
        if heading == 0:
            return distance + 0.5 * len(car.stops)
        towards = (floor - car.position) * heading >= 0
        if heading == direction and towards and (not car.is_moving or car.can_stop_at(floor)):
            return distance + 0.5 * len(car.stops)
        return None

    def on_tick(self, state):
        commands = {}
        for call in state.pending_hall_calls():
            best, best_cost = None, None
            for car in state.wing(call.wing).elevators:
                if car.id not in call.eligible_cars:
                    continue
                cost = self._suitable_cost(car, call.floor, call.direction)
                if cost is not None and (best_cost is None or cost < best_cost):
                    best, best_cost = car, cost
            if best is not None:
                commands.setdefault(best.id, []).append(Command.add_stop(call.floor))
        return commands

    def assign(self, call, state):
        best, best_cost = None, None
        for car in state.feasible_cars(call):
            cost = self._suitable_cost(car, call.floor, call.direction)
            if cost is None:
                cost = abs(car.position - call.floor) + 2 * self.n_floors + len(car.stops)
            if car.free_space <= 0:
                cost += self.n_floors
            if best_cost is None or cost < best_cost:
                best, best_cost = car, cost
        return best.id

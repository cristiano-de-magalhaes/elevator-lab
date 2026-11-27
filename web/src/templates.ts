// Starting points for new items.

export const NEW_BUILDING = `name: New building
floors: { lowest: -1, highest: 11 }
floor_height_m: 3.5
normal_capacity: 500
wings:
  - id: A
    call_mode: up_down
    elevators:
      - { id: A1, capacity: 13, speed_mps: 2.5, served_floors: all }
      - { id: A2, capacity: 13, speed_mps: 2.5, served_floors: all }
floor_groups:
  - { floors: "-1", profile: parking, population: 0 }
  - { floors: "0", profile: lobby, population: 5 }
  - { floors: "1..11", profile: office, population: auto }
`;

export const NEW_SCENARIO = `name: New scenario
time_window: { from: "07:30", to: "10:00" }
seed: 1
replications: 20
score_profile: comfort_first      # comfort_first | energy_saver | peak_throughput
stress_multiplier: 1.0
traffic:
  model: population
  wing_choice: equal
random_events:
  - { type: breakdown, probability_per_hour: 0.02, duration: { dist: exponential, mean: "00:20" } }
keypad_behavior:
  typo_probability: 0.05
`;

export const NEW_ALGORITHM = `from elevlab.sdk import Command, Controller


class MyAlgorithm(Controller):
    name = "My algorithm"

    def setup(self, building, rng):
        self.rng = rng                                   # seeded: use it instead of \`random\`

    def on_tick(self, state):                          # every tick: up/down buttons
        commands = {}
        for call in state.pending_hall_calls():        # wing, floor, direction, since, eligible_cars
            cars = [state.car(c) for c in call.eligible_cars if state.car(c).free_space > 0]
            if cars:
                car = min(cars, key=lambda c: abs(c.position - call.floor))
                commands.setdefault(car.id, []).append(Command.add_stop(call.floor))
        return commands

    def assign(self, call, state):                     # keypad: choose a car right away
        return min(state.feasible_cars(call), key=lambda c: abs(c.position - call.floor)).id
`;

export const NEW_SCORE = `name: my_score
description: What matters for this building
metrics:                                   # 100 points at target, 0 at worst, then weighted
  - { metric: wait_avg, target: 25, worst: 120, weight: 0.5 }
  - { metric: wait_p95, target: 60, worst: 300, weight: 0.3 }
  - { metric: energy_m_per_passenger, target: 15, worst: 60, weight: 0.2 }
penalties:
  - { metric: unserved, per_unit: 0.5 }    # points lost per person never delivered
`;

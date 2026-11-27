"""Call modes: how passengers tell the building where they want to go."""

UP_DOWN = "up_down"   # classic up/down hall buttons, destination pressed inside the car
KEYPAD = "keypad"     # destination dispatch: destination typed on a keypad at the floor
HYBRID = "hybrid"     # keypad on some floors (default: lobbies and basements), up/down elsewhere

CALL_MODES = (UP_DOWN, KEYPAD, HYBRID)


def passenger_mode(wing_mode: str, floor: int, keypad_floors) -> str:
    """The input a passenger actually uses on this floor (always up_down or keypad)."""
    if wing_mode == HYBRID:
        return KEYPAD if floor in keypad_floors else UP_DOWN
    return wing_mode

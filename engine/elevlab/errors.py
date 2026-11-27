class ConfigError(ValueError):
    """A building, scenario or keypad configuration is invalid."""


class ControllerError(RuntimeError):
    """A user algorithm raised an error or returned something invalid."""

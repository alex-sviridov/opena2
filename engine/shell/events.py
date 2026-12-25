"""Input events of the shell: the backend turns pygame events into these (positions in screen pixels), tests script them."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Move:
    x: int
    y: int


@dataclass(frozen=True)
class Press:
    x: int
    y: int
    button: int = 1


@dataclass(frozen=True)
class Release:
    x: int
    y: int
    button: int = 1


@dataclass(frozen=True)
class Key:
    """`name`: 'escape', 'return', 'tab', 'left', 'right', 'up', 'down', 'pageup', 'pagedown', 'home', 'end', 'backspace', 'delete', a lower-case letter or digit; `ctrl` for
    Ctrl+key, `shift` for Shift+key."""
    name: str
    ctrl: bool = False
    char: str = ""                  # the typed character (text input: the name field), "" for a key without one
    shift: bool = False


@dataclass(frozen=True)
class Wheel:
    x: int
    y: int
    dy: int

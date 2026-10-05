"""3x4 matrix keypad. MatrixKeypad scans real (or MockFactory) pins; SimKeypad takes injected presses."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Protocol

from gpiozero import DigitalInputDevice, DigitalOutputDevice


class Keypad(Protocol):
    def poll(self, now: float) -> list[str]: ...
    def close(self) -> None: ...


class MatrixKeypad:
    """Rows are outputs idling high; columns are inputs with pull-ups. A row is driven low in turn and
    a column reading low means that key is down. A key is reported once, on a debounced press edge."""

    def __init__(
        self,
        rows: list[int],
        cols: list[int],
        layout: list[str],
        settle_s: float = 0.001,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if len(layout) != len(rows) or any(len(r) != len(cols) for r in layout):
            raise ValueError("keypad layout does not match row/col pin counts")
        self.layout = layout
        self.settle_s = settle_s
        self._sleep = sleep
        self._rows = [DigitalOutputDevice(p, initial_value=True) for p in rows]
        self._cols = [DigitalInputDevice(p, pull_up=True) for p in cols]
        self._down: frozenset[str] = frozenset()
        self._candidate: frozenset[str] = frozenset()

    def _select_row(self, i: int) -> None:
        self._rows[i].off()

    def _release_row(self, i: int) -> None:
        self._rows[i].on()

    def scan(self) -> frozenset[str]:
        pressed = set()
        for r in range(len(self._rows)):
            self._select_row(r)
            if self.settle_s:
                self._sleep(self.settle_s)
            for c, col in enumerate(self._cols):
                if col.pin.state == 0:
                    pressed.add(self.layout[r][c])
            self._release_row(r)
        return frozenset(pressed)

    def poll(self, now: float) -> list[str]:
        current = self.scan()
        if current != self._candidate:  # must match on two consecutive polls (debounce)
            self._candidate = current
            return []
        new = sorted(current - self._down)
        self._down = current
        return new

    def close(self) -> None:
        for d in (*self._rows, *self._cols):
            d.close()


class SimKeypad:
    def __init__(self) -> None:
        self._queue: list[str] = []

    def press(self, keys: str) -> None:
        self._queue.extend(keys)

    def poll(self, now: float) -> list[str]:
        out, self._queue = self._queue, []
        return out

    def close(self) -> None:
        pass

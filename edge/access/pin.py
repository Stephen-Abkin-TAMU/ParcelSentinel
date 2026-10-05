"""Resident PIN storage: salted argon2 hash on disk. Plaintext PINs are never stored or logged."""

from __future__ import annotations

import os
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


class PinStore:
    def __init__(self, path: str | Path, min_len: int = 4, max_len: int = 6, hasher: PasswordHasher | None = None):
        self.path = Path(path)
        self.min_len = min_len
        self.max_len = max_len
        self._hasher = hasher or PasswordHasher()

    def valid_format(self, pin: str) -> bool:
        return pin.isdigit() and self.min_len <= len(pin) <= self.max_len

    def is_set(self) -> bool:
        return self.path.exists() and self.path.read_text().strip() != ""

    def set_pin(self, pin: str) -> None:
        if not self.valid_format(pin):
            raise ValueError(f"PIN must be {self.min_len}-{self.max_len} digits")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(self._hasher.hash(pin))
        os.replace(tmp, self.path)

    def verify(self, pin: str) -> bool:
        if not self.valid_format(pin) or not self.is_set():
            return False
        try:
            return self._hasher.verify(self.path.read_text().strip(), pin)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

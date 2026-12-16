"""Atomic, versioned FOMO checkpoint on a single host's private filesystem."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import tempfile


class FileCheckpoint:
    """Store one JSON snapshot, with the revision check shared by all writers."""

    def __init__(self, path):
        self.path = Path(path)
        self.lock = self.path.with_suffix(".lock")

    def read(self):
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, encoding="utf-8") as stream:
            row = json.load(stream)
        if (not isinstance(row, dict) or row.get("version") != 1
                or type(row.get("revision")) is not int or row["revision"] < 1
                or not isinstance(row.get("state"), dict)):
            raise ValueError("Invalid FOMO checkpoint")
        return row["revision"], row["state"]

    @contextmanager
    def _writer(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.lock, os.O_NOFOLLOW | os.O_RDWR | os.O_CREAT, 0o600)
        with os.fdopen(fd, "r+b") as guard:
            fcntl.flock(guard, fcntl.LOCK_EX)
            yield

    def _publish(self, revision, state):
        fd, name = tempfile.mkstemp(prefix=".fomo-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump({"version": 1, "revision": revision, "state": state},
                          stream, allow_nan=False, separators=(",", ":"))
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
            parent = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        finally:
            Path(name).unlink(missing_ok=True)

    def save(self, revision, state):
        with self._writer():
            existing = self.read()
            if (existing[0] if existing else 0) != revision:
                return False
            self._publish(revision + 1, state)
            return True

    def seed(self, revision, state):
        """One-time offline migration. Never replace an existing JSON account."""
        with self._writer():
            if self.read() is not None:
                raise ValueError("JSON checkpoint already exists")
            if type(revision) is not int or revision < 1:
                raise ValueError("Invalid source checkpoint revision")
            self._publish(revision, state)

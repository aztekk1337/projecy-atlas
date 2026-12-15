"""Bound retries across Oracle SQL callers when Prisma blocks operations."""
from contextlib import contextmanager
from hashlib import sha256
from threading import Lock
import time

import psycopg

QUOTA_RETRY = 300
QUOTA_MESSAGE = "Prisma operation limit reached (planLimitReached)"
_BLOCKED = {}
_LOCK = Lock()


def quota_exceeded(error):
    return "planlimitreached" in str(error).lower()


def archive_error(error):
    return OSError(QUOTA_MESSAGE if quota_exceeded(error) else "PostgreSQL contract archive unavailable")


@contextmanager
def oracle_connect(dsn, **kwargs):
    # Retain only a digest, never a raw URL or provider error in shared state.
    key = sha256(dsn.encode()).digest()
    with _LOCK:
        if time.monotonic() < _BLOCKED.get(key, 0):
            raise psycopg.OperationalError(QUOTA_MESSAGE)
    try:
        with psycopg.connect(dsn, prepare_threshold=None, **kwargs) as connection:
            yield connection
    except psycopg.Error as error:
        if quota_exceeded(error):
            with _LOCK:
                _BLOCKED[key] = time.monotonic() + QUOTA_RETRY
            raise psycopg.OperationalError(QUOTA_MESSAGE) from None
        raise

"""Read-only CF Benchmarks backup through Kalshi's documented REST passthrough."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
import base64
import json
import math
from threading import Lock
import time
from urllib.error import HTTPError
from urllib.request import Request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from oracle_contract_data import INDICES

INDEX = "BRTI"
PATH = "/trade-api/v2/cfbenchmarks/latest_values"
URL = "https://external-api.kalshi.com" + PATH + "?id=BRTI&maxResolution=PER_SECOND"
MAX_BYTES = 65536
# Match Atlas HQ live-index freshness so REST ticks stay usable for the same window.
FRESH_WINDOW_SECONDS = 10
SUPPORTED_INDICES = frozenset(INDICES.values())


def latest_url(index_id=INDEX):
    if index_id == INDEX:
        return URL
    return "https://external-api.kalshi.com" + PATH + f"?id={index_id}&maxResolution=PER_SECOND"


def _latest_row(latest_values, index_id):
    if not isinstance(latest_values, dict) or index_id not in SUPPORTED_INDICES:
        return None
    row = latest_values.get(index_id)
    if row is None:
        compact = index_id.replace("_", "")
        if compact != index_id:
            row = latest_values.get(compact)
    return row if isinstance(row, dict) else None


def parse_latest(body, received, index_id=INDEX):
    try:
        data = body["data"]
        if data.get("error"):
            return None
        row = _latest_row(data["payload"]["latest_values"], index_id)
        if row is None:
            return None
        if row.get("repeatOfPreviousValue") or row.get("amendTime") is not None:
            return None
        source = row["time"]
        if (type(source) is not int or source % 1000
                or not 0 <= received - source / 1000 <= FRESH_WINDOW_SECONDS):
            return None
        price = float(Decimal(str(row["value"])))
        if not math.isfinite(price) or price <= 0:
            return None
    except (KeyError, AttributeError, TypeError, ValueError, InvalidOperation, OverflowError):
        return None
    return {"price": price, "source_ms": source, "received": received,
            "window": None, "transport": "CF Benchmarks REST"}


class NoRedirect:
    """Disable redirects so the signed headers never go to another URL."""
    def __init__(self):
        from urllib.request import build_opener, HTTPRedirectHandler
        class BlockRedirect(HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        self.open = build_opener(BlockRedirect()).open


class _IndexPoll:
    def __init__(self):
        self.ticks = deque(maxlen=180)
        self.next, self.future, self.failures = 0., None, 0
        self.status = "REST standby"


class BenchmarkRest:
    def __init__(self, key_id, pem, opener=None, clock=time.time, monotonic=time.monotonic):
        self.key = serialization.load_pem_private_key(pem.replace("\\n", "\n").encode(), password=None)
        if not isinstance(self.key, (ed25519.Ed25519PrivateKey, rsa.RSAPrivateKey)):
            raise ValueError("Unsupported Kalshi signing key")
        self.key_id, self.open = key_id, opener or NoRedirect().open
        self.clock, self.monotonic = clock, monotonic
        self.lock = Lock()
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="atlas-cf-rest")
        self._indices = {index_id: _IndexPoll() for index_id in SUPPORTED_INDICES}

    def _poll(self, index_id):
        return self._indices[index_id]

    @property
    def ticks(self):
        return self._poll(INDEX).ticks

    @ticks.setter
    def ticks(self, value):
        self._poll(INDEX).ticks = value

    @property
    def next(self):
        return self._poll(INDEX).next

    @next.setter
    def next(self, value):
        self._poll(INDEX).next = value

    @property
    def future(self):
        return self._poll(INDEX).future

    @future.setter
    def future(self, value):
        self._poll(INDEX).future = value

    @property
    def failures(self):
        return self._poll(INDEX).failures

    @failures.setter
    def failures(self, value):
        self._poll(INDEX).failures = value

    @property
    def status(self):
        return self._poll(INDEX).status

    @status.setter
    def status(self, value):
        self._poll(INDEX).status = value

    def _fetch(self, index_id=INDEX):
        if index_id not in SUPPORTED_INDICES:
            return 400, None
        stamp = str(int(self.clock() * 1000))
        material = (stamp + "GET" + PATH).encode()
        if isinstance(self.key, ed25519.Ed25519PrivateKey):
            signature = self.key.sign(material)
        else:
            signature = self.key.sign(material,
                                      padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                  salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
        req = Request(latest_url(index_id), headers={"KALSHI-ACCESS-KEY": self.key_id,
                                    "KALSHI-ACCESS-TIMESTAMP": stamp,
                                    "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode(),
                                    "Accept": "application/json"})
        try:
            with self.open(req, timeout=1.4) as res:
                raw = res.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    return 502, None
            received = self.clock()
            return 200, parse_latest(json.loads(raw), received, index_id)
        except HTTPError as exc:
            status = exc.code
            exc.close()
            return status, None
        except (OSError, ValueError):
            return 503, None

    def view(self, index_id=INDEX):
        """Demand-driven, process-wide polling. Never blocks a Streamlit render."""
        if index_id not in SUPPORTED_INDICES:
            return [], "REST standby"
        poll = self._poll(index_id)
        with self.lock:
            mono = self.monotonic()
            if poll.future is not None and poll.future.done():
                status, tick = poll.future.result()
                poll.future = None
                if status in (401, 403):
                    poll.next, poll.status = mono + 900, "REST access denied by Kalshi"
                elif status != 200:
                    poll.failures += 1
                    poll.next = mono + min(120, (15 if status == 429 else 2) * 2 ** min(poll.failures - 1, 6))
                    poll.status = f"REST unavailable (HTTP {status})"
                else:
                    poll.failures = 0
                    poll.status = "REST returned a fresh official tick" if tick else "REST has no fresh official tick"
                    if tick and (not poll.ticks or tick["source_ms"] > poll.ticks[-1]["source_ms"]):
                        poll.ticks.append(tick)
            if poll.future is None and mono >= poll.next:
                poll.next = mono + 1
                poll.future = self.pool.submit(self._fetch, index_id)
                if poll.status == "REST standby":
                    poll.status = "Checking official REST backup"
            now = self.clock()
            valid = (bool(poll.ticks)
                     and now - FRESH_WINDOW_SECONDS <= poll.ticks[-1]["source_ms"] / 1000
                     <= poll.ticks[-1]["received"] <= now)
            return (list(poll.ticks) if valid else []), poll.status


def merge_verified_ticks(socket_ticks, rest_ticks, now):
    """Join exact official timestamps; never let a REST value override a socket tick."""
    rest = {t["source_ms"]: t for t in rest_ticks if t["source_ms"] / 1000 <= t["received"] <= now}
    socket = {t["source_ms"]: t for t in socket_ticks if t["source_ms"] / 1000 <= t["received"] <= now}
    if any(not math.isclose(tick["price"], socket[stamp]["price"], rel_tol=0., abs_tol=1e-8)
           for stamp, tick in rest.items() if stamp in socket):
        return [], True
    return [t for _, t in sorted({**rest, **socket}.items())], False

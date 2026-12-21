"""Read-only BTC benchmark backup through Kalshi's documented REST passthrough."""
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

INDEX = "BRTI"
PATH = "/trade-api/v2/cfbenchmarks/latest_values"
URL = "https://external-api.kalshi.com" + PATH + "?id=BRTI&maxResolution=PER_SECOND"
MAX_BYTES = 65536


def parse_latest(body, received):
    try:
        data = body["data"]
        if data.get("error"):
            return None
        row = data["payload"]["latest_values"][INDEX]
        if row.get("repeatOfPreviousValue") or row.get("amendTime") is not None:
            return None
        source = row["time"]
        if (type(source) is not int or source % 1000
                or not 0 <= received - source / 1000 <= 3):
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


class BenchmarkRest:
    def __init__(self, key_id, pem, opener=None, clock=time.time, monotonic=time.monotonic):
        self.key = serialization.load_pem_private_key(pem.replace("\\n", "\n").encode(), password=None)
        if not isinstance(self.key, (ed25519.Ed25519PrivateKey, rsa.RSAPrivateKey)):
            raise ValueError("Unsupported Kalshi signing key")
        self.key_id, self.open = key_id, opener or NoRedirect().open
        self.clock, self.monotonic = clock, monotonic
        self.lock, self.pool = Lock(), ThreadPoolExecutor(max_workers=1, thread_name_prefix="atlas-cf-rest")
        self.ticks = deque(maxlen=180)
        self.next, self.future, self.failures = 0., None, 0
        self.status = "REST standby"

    def _fetch(self):
        stamp = str(int(self.clock() * 1000))
        material = (stamp + "GET" + PATH).encode()
        if isinstance(self.key, ed25519.Ed25519PrivateKey):
            signature = self.key.sign(material)
        else:
            signature = self.key.sign(material,
                                      padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                  salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
        req = Request(URL, headers={"KALSHI-ACCESS-KEY": self.key_id,
                                    "KALSHI-ACCESS-TIMESTAMP": stamp,
                                    "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode(),
                                    "Accept": "application/json"})
        try:
            with self.open(req, timeout=1.4) as res:
                raw = res.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    return 502, None
            received = self.clock()
            return 200, parse_latest(json.loads(raw), received)
        except HTTPError as exc:
            status = exc.code
            exc.close()
            return status, None
        except (OSError, ValueError):
            return 503, None

    def view(self):
        """Demand-driven, process-wide polling. Never blocks a Streamlit render."""
        with self.lock:
            mono = self.monotonic()
            if self.future is not None and self.future.done():
                status, tick = self.future.result()
                self.future = None
                if status in (401, 403):
                    self.next, self.status = mono + 900, "REST access denied by Kalshi"
                elif status != 200:
                    self.failures += 1
                    self.next = mono + min(120, (15 if status == 429 else 2) * 2 ** min(self.failures - 1, 6))
                    self.status = f"REST unavailable (HTTP {status})"
                else:
                    self.failures = 0
                    self.status = "REST returned a fresh official tick" if tick else "REST has no fresh official tick"
                    if tick and (not self.ticks or tick["source_ms"] > self.ticks[-1]["source_ms"]):
                        self.ticks.append(tick)
            if self.future is None and mono >= self.next:
                self.next = mono + 1
                self.future = self.pool.submit(self._fetch)
                if self.status == "REST standby":
                    self.status = "Checking official REST backup"
            now = self.clock()
            valid = bool(self.ticks) and now - 3 <= self.ticks[-1]["source_ms"] / 1000 <= self.ticks[-1]["received"] <= now
            return (list(self.ticks) if valid else []), self.status


def merge_verified_ticks(socket_ticks, rest_ticks, now):
    """Join exact official timestamps; never let a REST value override a socket tick."""
    rest = {t["source_ms"]: t for t in rest_ticks if t["source_ms"] / 1000 <= t["received"] <= now}
    socket = {t["source_ms"]: t for t in socket_ticks if t["source_ms"] / 1000 <= t["received"] <= now}
    if any(not math.isclose(tick["price"], socket[stamp]["price"], rel_tol=0., abs_tol=1e-8)
           for stamp, tick in rest.items() if stamp in socket):
        return [], True
    return [t for _, t in sorted({**rest, **socket}.items())], False

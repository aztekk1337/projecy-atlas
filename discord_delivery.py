"""Durable, serialized Discord webhook delivery without leaking webhook tokens."""

import errno
import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import re

from oracle_jsonl import Journal


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def webhook_url(value):
    try:
        parts = urlsplit(value)
        if (parts.scheme != "https" or parts.netloc != "discord.com" or parts.query or parts.fragment
                or not re.fullmatch(r"/api/(?:v[0-9]+/)?webhooks/[0-9]+/[A-Za-z0-9_-]+", parts.path)):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Invalid Discord webhook URL") from None
    return urlunsplit((*parts[:3], urlencode({"wait": "true"}), ""))


def retry_seconds(value, fallback=5):
    try:
        seconds = float(value)
        return max(1., seconds) if math.isfinite(seconds) else fallback
    except (TypeError, ValueError, OverflowError):
        return fallback


def post(url, embed, opener=None):
    opener = opener or build_opener(NoRedirect())
    body = json.dumps({"embeds": [embed], "allowed_mentions": {"parse": []}}).encode()
    request = Request(url, data=body, headers={"Content-Type": "application/json",
                                              "User-Agent": "ATLAS LIVE Discord notifier"})
    try:
        with opener.open(request, timeout=8) as response:
            if not 200 <= response.status < 300:
                return "uncertain", 0, None
            cooldown = 0
            if response.headers.get("X-RateLimit-Remaining") == "0":
                cooldown = retry_seconds(response.headers.get("X-RateLimit-Reset-After"))
            try:
                answer = json.loads(response.read(64_000))
                message = answer.get("id") if isinstance(answer, dict) else None
            except (OSError, ValueError):
                message = None
            return ("sent" if isinstance(message, str) and message.isdigit() else "uncertain"), cooldown, message
    except HTTPError as error:
        with error:
            if error.code == 429:
                try:
                    payload = json.loads(error.read(16_000))
                    delay = payload.get("retry_after") if isinstance(payload, dict) else None
                except (OSError, ValueError):
                    delay = None
                return "retry", retry_seconds(delay if delay is not None else error.headers.get("Retry-After")), None
            return ("uncertain" if error.code >= 500 or error.code == 408 else "rejected"), 0, None
    except URLError as error:
        # Retry only when we know the HTTP request wasn't sent.
        reason = error.reason
        if isinstance(reason, OSError) and reason.errno in (errno.ECONNREFUSED, errno.EHOSTUNREACH,
                                                            errno.ENETUNREACH, -2, -3):
            return "retry", 5, None
        return "uncertain", 0, None
    except OSError:
        return "uncertain", 0, None


class Outbox:
    def __init__(self, root, url, sender=post, clock=time.time, journal=Journal):
        self.events = journal(root / "discord-outbox.jsonl")
        self.delivery = journal(root / "discord-delivery.jsonl")
        self.url, self.sender, self.clock = webhook_url(url), sender, clock
        self.pending = {}
        self.offset = 0

    def queue(self, event_id, embed):
        return self.events.put(event_id, {"id": event_id, "embed": embed})

    def flush(self, limit=12):
        if limit < 1:
            return
        # Hold this separate lock across each send. Concurrent collectors share it;
        # the immutable Oracle journals do not block on the network.
        with self.delivery.open() as stream:
            with self.events.open():
                if self.offset > len(self.events.keys):
                    self.pending.clear()
                    self.offset = 0
                for key in self.events.keys[self.offset:]:
                    self.pending[key] = self.events.entries[key]
                self.offset = len(self.events.keys)
            for key in list(self.pending):
                event = self.pending[key]
                now = self.clock()
                if self.delivery.entries.get("$cooldown", {}).get("after", 0) > now:
                    break
                state = self.delivery.entries.get(key, {})
                status = state.get("status")
                if status == "inflight":
                    receipt = {**state, "status": "uncertain", "updated_at": now}
                    self.delivery.append(stream, key, receipt)
                    self.delivery.append(stream, "$last_failure", receipt)
                    self.pending.pop(key)
                    continue
                if status not in (None, "retry"):
                    self.pending.pop(key)
                    continue
                if state.get("after", 0) > now:
                    continue
                attempt = state.get("attempt", 0) + 1
                self.delivery.append(stream, key, {"status": "inflight", "attempt": attempt, "updated_at": now})
                outcome, retry, message_id = self.sender(self.url, event["embed"])
                cooldown = retry
                if outcome == "retry":
                    retry = max(retry, min(300, 2 ** min(attempt, 8)))
                receipt = {"status": outcome, "attempt": attempt, "after": self.clock() + retry,
                           "updated_at": self.clock(), "message_id": message_id}
                self.delivery.append(stream, key, receipt)
                self.delivery.append(stream, "$last_success" if outcome == "sent" else "$last_failure", receipt)
                if outcome != "retry":
                    self.pending.pop(key)
                if cooldown:
                    self.delivery.append(stream, "$cooldown", {"after": self.clock() + cooldown})
                    break
                limit -= 1
                if limit == 0:
                    break


def delivery_health(root):
    events = Journal(root / "discord-outbox.jsonl")
    delivery = Journal(root / "discord-delivery.jsonl")
    with delivery.open(), events.open():
        states = [delivery.entries.get(key, {}) for key in events.keys]
        successes = [row for row in states if row.get("status") == "sent" and row.get("updated_at") is not None]
        failures = [row for row in states if row.get("status") in ("retry", "rejected", "uncertain")
                    and row.get("updated_at") is not None]
        latest = lambda records: max(records, key=lambda row: row["updated_at"], default=None)
        return {"pending": sum(row.get("status") in (None, "retry", "inflight") for row in states),
                "uncertain": sum(row.get("status") == "uncertain" for row in states),
                "success": delivery.entries.get("$last_success") or latest(successes),
                "failure": delivery.entries.get("$last_failure") or latest(failures)}

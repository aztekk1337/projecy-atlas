"""Locked-call and entry-timing advisor. Does not change Oracle probability_yes."""

from collections import deque
from datetime import datetime, timezone
from math import isfinite

CHOP_BOX = 0.0012
FLAT_OPEN = 0.0003
THIN_START, THIN_END = 21, 23
YES_LOCK, NO_LOCK = 0.58, 0.42
YES_LOCK_THIN, NO_LOCK_THIN = 0.63, 0.37
SMART_DRIFT = 4.0
WIDE_SPREAD = 8.0
LOW_VOLUME = 50
EARLY_SECONDS = 180
EV_MIN = 0.0
EV_MIN_THIN = 0.02
HIGH_WARNING = 0.62


def _finite(value):
    return type(value) in (int, float) and isfinite(value)


def _prob(value):
    return float(value) if _finite(value) and 0 <= value <= 1 else None


def _price(value):
    return float(value) if _finite(value) and value > 0 else None


def _quote_price(value):
    return float(value) if _finite(value) and 0 <= value <= 1 else None


def _utc(now):
    if isinstance(now, datetime):
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    return datetime.fromtimestamp(float(now), timezone.utc)


def yes_mid(book):
    book = book or {}
    bid, ask = _quote_price(book.get("yes_bid")), _quote_price(book.get("yes_ask"))
    if bid is not None and ask is not None:
        return (bid + ask) / 2
    if ask is not None:
        return ask
    if bid is not None:
        return bid
    return None


def spread_cents(book):
    book = book or {}
    yes_bid, yes_ask = _quote_price(book.get("yes_bid")), _quote_price(book.get("yes_ask"))
    if yes_bid is not None and yes_ask is not None and yes_ask >= yes_bid:
        return round((yes_ask - yes_bid) * 100, 2)
    no_bid, no_ask = _quote_price(book.get("no_bid")), _quote_price(book.get("no_ask"))
    if no_bid is not None and no_ask is not None and no_ask >= no_bid:
        return round((no_ask - no_bid) * 100, 2)
    return None


def book_volume(book, quote=None):
    for source in (book, quote, (quote or {}).get("volume_observation")):
        if not isinstance(source, dict):
            continue
        value = source.get("volume")
        if _finite(value) and value >= 0:
            return float(value)
    return None


def chop_box(closes):
    if len(closes) < 3:
        return False
    window = [float(value) for value in list(closes)[-3:]]
    mean = sum(window) / 3.0
    if mean <= 0:
        return False
    return (max(window) - min(window)) / mean < CHOP_BOX


def opposing_warning(locked_call, early_warning, pre_reversal, reversal=None):
    if locked_call not in ("YES", "NO"):
        return False
    pre = pre_reversal or {}
    reading = reversal or {}
    score = pre.get("score")
    high = bool(early_warning or pre.get("early_warning") or reading.get("early_warning"))
    if _finite(score) and score >= HIGH_WARNING:
        high = True
    if not high:
        return False
    target = pre.get("target_side")
    if target in ("YES", "NO"):
        return target != locked_call
    origin = reading.get("origin") or reading.get("dominant")
    if origin in ("YES", "NO"):
        return origin == locked_call
    return True


def empty_advisor(now=None):
    hour = _utc(now).hour if now is not None else datetime.now(timezone.utc).hour
    return {
        "locked_call": "SIT_OUT",
        "locked_at_ms": None,
        "action": "SIT_OUT",
        "reasons": ["Advisor waiting for a live cycle"],
        "sit_out_flags": {
            "chop_box": False, "flat_open": False, "thin_session": False,
            "wide_spread": False, "low_volume": False,
        },
        "market_flow": {
            "yes_open_mid": None, "yes_drift_cents": None, "smart_money": None,
            "spread_cents": None, "volume": None,
        },
        "session_utc_hour": hour,
        "open_move_pct": 0.0,
    }


def _shown_volume(volume):
    if volume is None:
        return None
    return int(volume) if float(volume).is_integer() else volume


class OracleAdvisor:
    """Per-asset cycle memory for sit-out filters, Kalshi flow, and locked calls."""

    def __init__(self):
        self.closes = deque(maxlen=3)
        self._clear_cycle()

    def _clear_cycle(self):
        self.ticker = None
        self.open_price = None
        self.last_price = None
        self.yes_open_mid = None
        self.locked_call = "SIT_OUT"
        self.locked_at_ms = None
        self.smart_money = None
        self.opened = None

    def end_cycle(self):
        if self.ticker is not None and self.last_price is not None:
            self.closes.append(self.last_price)
        self._clear_cycle()

    def update(self, ticker, opened, price, probability_yes, now, book=None, quote=None,
               early_warning=False, pre_reversal=None, reversal=None, ev_yes=None, ev_no=None):
        now = _utc(now)
        if ticker != self.ticker:
            if self.ticker is not None:
                self.end_cycle()
            self.ticker = ticker
            self.opened = opened
        price = _price(price)
        if price is not None:
            if self.open_price is None:
                self.open_price = price
            self.last_price = price
        book = dict(book or {})
        if quote:
            for key in ("yes_bid", "yes_ask", "no_bid", "no_ask"):
                if key not in book and key in quote:
                    book[key] = quote[key]
        current_mid = yes_mid(book)
        if self.yes_open_mid is None and current_mid is not None:
            self.yes_open_mid = current_mid
        drift = None
        if current_mid is not None and self.yes_open_mid is not None:
            drift = round((current_mid - self.yes_open_mid) * 100, 2)
        opened_at = opened.timestamp() if isinstance(opened, datetime) else None
        early = opened_at is not None and 0 <= now.timestamp() - opened_at <= EARLY_SECONDS
        if self.smart_money is None and early and drift is not None:
            if drift >= SMART_DRIFT:
                self.smart_money = "YES"
            elif drift <= -SMART_DRIFT:
                self.smart_money = "NO"
        spread = spread_cents(book)
        volume = book_volume(book, quote)
        flags = {
            "chop_box": chop_box(self.closes),
            "flat_open": bool(price is not None and self.open_price
                              and abs(price - self.open_price) / self.open_price < FLAT_OPEN),
            "thin_session": THIN_START <= now.hour < THIN_END,
            "wide_spread": spread is not None and spread >= WIDE_SPREAD,
            "low_volume": volume is not None and volume < LOW_VOLUME,
        }
        p = _prob(probability_yes)
        yes_need = YES_LOCK_THIN if flags["thin_session"] else YES_LOCK
        no_need = NO_LOCK_THIN if flags["thin_session"] else NO_LOCK
        stamp = int(now.timestamp() * 1000)
        if flags["chop_box"]:
            self.locked_call = "SIT_OUT"
            if self.locked_at_ms is None:
                self.locked_at_ms = stamp
        elif self.locked_call not in ("YES", "NO") and p is not None and not flags["flat_open"]:
            if p >= yes_need:
                self.locked_call, self.locked_at_ms = "YES", stamp
            elif p <= no_need:
                self.locked_call, self.locked_at_ms = "NO", stamp
        warning = opposing_warning(self.locked_call, early_warning, pre_reversal, reversal)
        hard_block = flags["chop_box"] or flags["flat_open"] or flags["wide_spread"] or flags["low_volume"]
        ev_need = EV_MIN_THIN if flags["thin_session"] else EV_MIN
        book_ready = spread is not None or current_mid is not None
        action = "SIT_OUT" if flags["chop_box"] else "WAIT"
        if self.locked_call == "YES" and not hard_block and not warning and book_ready:
            if _finite(ev_yes) and ev_yes > ev_need:
                action = "ENTER_YES"
        elif self.locked_call == "NO" and not hard_block and not warning and book_ready:
            if _finite(ev_no) and ev_no > ev_need:
                action = "ENTER_NO"
        reasons = self._reasons(flags, drift, spread, volume, warning, action, p, yes_need)
        open_move = 0.0
        if price is not None and self.open_price:
            open_move = round((price - self.open_price) / self.open_price * 100, 4)
        return {
            "locked_call": self.locked_call,
            "locked_at_ms": self.locked_at_ms,
            "action": action,
            "reasons": reasons,
            "sit_out_flags": flags,
            "market_flow": {
                "yes_open_mid": None if self.yes_open_mid is None else round(self.yes_open_mid, 4),
                "yes_drift_cents": drift,
                "smart_money": self.smart_money,
                "spread_cents": spread,
                "volume": _shown_volume(volume),
            },
            "session_utc_hour": now.hour,
            "open_move_pct": open_move,
        }

    def _reasons(self, flags, drift, spread, volume, warning, action, probability, yes_need):
        reasons = []
        if flags["chop_box"]:
            reasons.append("Chop box across last 3 closes")
        if flags["flat_open"]:
            reasons.append("Flat open (<0.03% move)")
        if flags["wide_spread"] and spread is not None:
            reasons.append(f"Wide Kalshi spread ({spread:.1f}¢)")
        if flags["low_volume"] and volume is not None:
            reasons.append(f"Low Kalshi volume ({_shown_volume(volume)} contracts)")
        if self.smart_money == "YES" and drift is not None:
            reasons.append(f"Smart-money YES drift ({drift:+.1f}¢)")
        elif self.smart_money == "NO" and drift is not None:
            reasons.append(f"Smart-money NO drift ({drift:+.1f}¢)")
        if flags["thin_session"]:
            reasons.append("Thin UTC session (21–23 UTC)")
        if warning and self.locked_call in ("YES", "NO"):
            reasons.append(f"Pre-reversal warning opposes {self.locked_call}")
        if action == "ENTER_YES":
            reasons.append("Locked YES with a clean entry window")
        elif action == "ENTER_NO":
            reasons.append("Locked NO with a clean entry window")
        elif self.locked_call in ("YES", "NO") and action == "WAIT" and len(reasons) < 4:
            reasons.append(f"Locked {self.locked_call}; waiting for a clean entry")
        elif self.locked_call == "SIT_OUT" and not reasons:
            if probability is None:
                reasons.append("Waiting for a live Oracle probability")
            elif flags["thin_session"] or yes_need > YES_LOCK:
                reasons.append("Thin session needs a stronger lock before entry")
            else:
                reasons.append("No locked call yet this cycle")
        return reasons[:4] or ["No locked call yet this cycle"]

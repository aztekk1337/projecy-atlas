"""Read-only Oracle service for a native Atlas HQ frontend.

This process never starts collectors that write history, cash balances, or alerts.
Local listener is loopback only. Managed Render ingress provides HTTPS.
"""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import math
import os
from threading import Event, Lock, Thread
import time
import traceback
from urllib.parse import parse_qs, urlsplit

from atlas_hq_leviathan import age_leviathan, leviathan_shadow
from oracle_advisor import OracleAdvisor, empty_advisor

ASSETS = ("BTC", "ETH", "SOL", "XRP")
KELLY_CAP = 0.05
KELLY_FRACTION = 0.25
KALSHI_CONNECTED = ("Live", "Delayed", "Stale")
# Sampler cycles BTC/ETH/SOL/XRP with a 0.8s pause, and Kalshi/Coinbase REST
# ticks can arrive 3–6s old. Keep live official index ticks fresh for 10s.
FRESH_WINDOW_SECONDS = 10
FRESH_WINDOW_MS = FRESH_WINDOW_SECONDS * 1000
SNAPSHOT_TTL_MS = FRESH_WINDOW_MS + 500


def price(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        return None
    return value


def stamp(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        return None
    return float(value)


def observation_time(observation, now):
    if not isinstance(observation, dict):
        return None
    source, received = stamp(observation.get("source")), stamp(observation.get("received"))
    chosen = source if source is not None else received
    if chosen is None or chosen > now + 1:
        return None
    if received is not None and received > now + 1:
        return None
    return chosen


def newest_quote_time(quote, now):
    times = []
    for key in ("book_event", "ticker_event", "event"):
        observed = observation_time(quote.get(key), now)
        if observed is not None:
            times.append(observed)
    volume = observation_time(quote.get("volume_observation"), now)
    if volume is not None:
        times.append(volume)
    research = observation_time(quote.get("research_book"), now)
    if research is not None:
        times.append(research)
    return max(times) if times else None


def kalshi_fee(ask):
    """Kalshi taker fee for one contract, matching atlas_scheduled.fee."""
    if type(ask) not in (int, float) or not math.isfinite(ask) or not 0 < ask < 1:
        return None
    price_d = Decimal(str(ask))
    return float((Decimal("0.07") * price_d * (1 - price_d)).quantize(Decimal(".01"), rounding=ROUND_CEILING))


def net_ev(probability, ask, fee):
    if probability is None or ask is None or fee is None:
        return None
    if type(probability) not in (int, float) or not math.isfinite(probability):
        return None
    return float(probability) - float(ask) - float(fee)


def quarter_kelly(probability, ask, fee, cap=KELLY_CAP):
    """Quarter-Kelly stake fraction for a $1 binary contract, capped at 5% of bankroll."""
    if probability is None or ask is None or fee is None:
        return None
    cost = float(ask) + float(fee)
    if not 0 < cost < 1 or not math.isfinite(probability):
        return 0.0
    edge = float(probability) - cost
    if edge <= 0:
        return 0.0
    return min(cap, max(0.0, KELLY_FRACTION * edge / (1.0 - cost)))


def factor_value(factors, name):
    row = ((factors or {}).get("measured") or {}).get(name) or {}
    value = row.get("value")
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    return float(value)


def with_newest_event(quote, now):
    quote = dict(quote or {})
    newest, newest_at = None, None
    for key in ("book_event", "ticker_event", "event"):
        observation = quote.get(key)
        observed = observation_time(observation, now)
        if observed is not None and (newest_at is None or observed > newest_at):
            newest, newest_at = observation, observed
    if newest is not None:
        quote["event"] = newest
    return quote


def wire_snapshot(asset, terms, ticks, research, now, transport="websocket"):
    at = now.timestamp()
    start = int(terms.opened.timestamp() * 1000)
    bars = [{"time_ms": p["source_ms"], "value": float(p["price"])}
            for p in ticks if type(p.get("source_ms")) is int and start <= p["source_ms"] <= at * 1000
            and price(p.get("price")) is not None]
    bars = list({p["time_ms"]: p for p in sorted(bars, key=lambda p:p["time_ms"])}.values())[-900:]
    last = bars[-1] if bars else None
    fresh = last is not None and 0 <= at - last["time_ms"] / 1000 <= FRESH_WINDOW_SECONDS
    yes = research.get("probability_yes") if fresh else None
    return {"schema": 1, "mode": "live", "asset": asset,
            "market": terms.as_record(), "observed_at_ms": int(at * 1000), "transport": transport,
            "index": {"status": "fresh" if fresh else "waiting",
                      "value": last["value"] if fresh else None,
                      "source_ms": last["time_ms"] if last else None,
                      "series": bars},
            "experimental": {"yes": yes if type(yes) in (float,int) and 0 <= yes <= 1 else None,
                             "status": "experimental" if yes is not None else "waiting"}}


def enrich(model, terms, research, quote, reversal, now, classify):
    # Only publish observations from this contract and this reference tick.
    est = model["experimental"]
    if research.get("source_ms") != model["index"]["source_ms"] or now >= terms.closes:
        est.update(yes=None, status="waiting")
    p = est["yes"]
    lean = classify(p)
    if lean == "NEUTRAL":
        lean = "WEAK YES" if p > .5 else "WEAK NO" if p < .5 else "NEUTRAL"
    est.update(lean=lean, warmup=research.get("warmup_ticks"),
               reversal=reversal.get("state") if p is not None and model["transport"] == "websocket" else None)
    at = now.timestamp()
    connected = quote.get("status") in KALSHI_CONNECTED
    matched = (quote.get("contract") or {}).get("ticker") == terms.ticker
    observed = newest_quote_time(quote, at)
    # An unchanged Kalshi book stays valid while the socket is connected and the
    # market is open. Age is reported separately so the HQ UI can label quiet quotes.
    if connected and matched and now < terms.closes:
        model["book"] = {"time": int(observed * 1000) if observed is not None else None,
                         "book_age_ms": None if observed is None else max(0, int((at - observed) * 1000))}
        for key in ("yes_bid", "yes_ask", "no_bid", "no_ask"):
            v = quote.get(key)
            if type(v) in (float, int) and 0 <= v <= 1:
                model["book"][key] = v
        volume = quote.get("volume_observation") or {}
        start, end = stamp(volume.get("source")), stamp(volume.get("received"))
        v = volume.get("volume")
        if start and end and start <= end <= at and price(v):
            model["book"].update(volume=v, volume_time=int(start*1000))
    attach_kalshi_edge(model, p)


def attach_kalshi_edge(model, probability):
    book = model.get("book") or {}
    yes_ask, no_ask = book.get("yes_ask"), book.get("no_ask")
    fee_yes, fee_no = kalshi_fee(yes_ask), kalshi_fee(no_ask)
    model.update(fee_yes=fee_yes, fee_no=fee_no,
                 ev_yes=net_ev(probability, yes_ask, fee_yes),
                 ev_no=net_ev(None if probability is None else 1 - probability, no_ask, fee_no),
                 kelly_yes=quarter_kelly(probability, yes_ask, fee_yes),
                 kelly_no=quarter_kelly(None if probability is None else 1 - probability, no_ask, fee_no),
                 kelly_cap=KELLY_CAP)


def unavailable_confirmed_call():
    return {"status": "abstain", "reason": "Confirmed-call gates unavailable",
            "meta_label": None, "conformal_nonconformity": None, "reversal_aware": False}


def confirmed_gates(terms, research, quote, reversal, now):
    try:
        from oracle_confirmed_calls import (conformal_nonconformity, evaluate_evidence,
                                            meta_label, reversal_setup)

        estimate = dict(research or {})
        if reversal:
            estimate["reversal"] = reversal
            estimate["pre_reversal"] = reversal.get("pre_reversal")
            estimate["bocpd"] = reversal.get("bocpd")
        signal, reason = evaluate_evidence(terms, estimate, quote, now)
        gates = {"status": "eligible" if signal else "abstain", "reason": reason,
                 "meta_label": None, "conformal_nonconformity": None, "reversal_aware": False}
        if signal:
            gates.update(meta_label=signal.get("meta_label"),
                         conformal_nonconformity=signal.get("conformal_nonconformity"),
                         reversal_aware=bool(signal.get("reversal_aware")),
                         pick=signal.get("pick"))
            return gates
        p = estimate.get("probability_yes")
        t = (estimate.get("simulation") or {}).get("probability_yes")
        if type(p) in (int, float) and type(t) in (int, float) and math.isfinite(p) and math.isfinite(t):
            side = "YES" if p >= .5 else "NO"
            confidence = min(p, t) if side == "YES" else min(1 - p, 1 - t)
            gates.update(meta_label=meta_label(side, confidence, p, t, estimate, quote, now),
                         conformal_nonconformity=conformal_nonconformity(confidence, p, t, quote, estimate),
                         reversal_aware=bool(reversal_setup(side, estimate)))
        return gates
    except Exception:
        return unavailable_confirmed_call()


def attach_research_fields(model, terms, research, quote, reversal, now):
    reading = reversal or {}
    model["pre_reversal"] = reading.get("pre_reversal")
    model["bocpd"] = reading.get("bocpd")
    model["early_warning"] = bool(reading.get("early_warning"))
    factors = (research or {}).get("factors") or {}
    model["jump_share"] = factor_value(factors, "Jump detection")
    model["lead_lag"] = factor_value(factors, "Lead-lag")
    try:
        model["confirmed_call"] = confirmed_gates(terms, research, quote, reversal, now)
    except Exception:
        model["confirmed_call"] = unavailable_confirmed_call()


class SnapshotStore:
    def __init__(self, now=time.time):
        self.now, self.lock, self.rows = now, Lock(), {}
        self.audit = {}
        self.contexts = {}
        self.status = "starting"

    def note(self, category, outcome):
        # Only enumerated operator diagnostics. Never print headers, secrets,
        # prices, exception messages, or raw upstream payloads.
        with self.lock:
            if category == "feed":
                self.status = outcome
            previous, at = self.audit.get(category, (None, 0))
            now = self.now()
            if previous == outcome and now - at < 45:
                return
            if previous is not None and now - at < 12:
                return
            self.audit[category] = outcome, now
        print(f"Atlas HQ BTC {category}: {outcome}", flush=True)

    def put(self, asset, body, context=None):
        with self.lock:
            if context is None:
                self.contexts.pop(asset, None)
            else:
                self.contexts[asset] = context
            if body is None:
                self.rows.pop(asset, None)
            else:
                self.rows[asset] = body

    def diagnostics_inputs(self, asset):
        with self.lock:
            return self.contexts.get(asset)

    def get(self, asset):
        with self.lock:
            body = self.rows.get(asset)
        now_ms = self.now()*1000
        if body is None or not 0 <= now_ms - body["observed_at_ms"] <= SNAPSHOT_TTL_MS:
            return None
        if "leviathan" in body:
            body = {**body, "leviathan": age_leviathan(body["leviathan"], now_ms)}
        source = body["index"]["source_ms"]
        if source is None or not 0 <= now_ms - source <= FRESH_WINDOW_MS:
            return {**body, "index": {**body["index"], "status":"waiting", "value":None},
                    "experimental":{"yes":None,"status":"waiting"}}
        return body


def make_handler(store, token, finance=None, fomo=None):
    if not isinstance(token,str) or len(token)<32 or not token.isascii() or any(c.isspace() for c in token):
        raise ValueError("Provide a separate random HQ service token (32+ characters)")
    expected = token.encode("ascii")
    from atlas_hq_diagnostics import Diagnostics

    diagnostics = Diagnostics(store.diagnostics_inputs, store.now)

    class Handler(BaseHTTPRequestHandler):
        def version_string(self):
            return "Atlas-HQ"

        def log_message(self, *_args):
            pass

        def reply(self, code, data):
            body = json.dumps(data, allow_nan=False, separators=(",",":")).encode()
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "private, no-store")
                self.send_header("X-Robots-Tag", "noindex, nofollow")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                return

        def do_GET(self):
            if self.path == "/healthz":
                return self.reply(200, {"status":"ok"})
            legacy = self.headers.get("Authorization", "")
            direct = self.headers.get("X-Atlas-HQ-Service-Token")
            provided = direct if direct is not None else (legacy[7:] if legacy.startswith("Bearer ") else "")
            matched = hmac.compare_digest(provided.encode("utf-8"), expected)
            if not matched:
                if self.path.startswith("/v1/oracle?"):
                    source = "HQ header missing" if not provided else ("HQ token rejected" if direct is not None
                                                                       else "legacy bearer rejected")
                    store.note("request",source)
                return self.reply(401, {"error":"Unauthorized"})
            url = urlsplit(self.path)
            if url.path == "/v1/status":
                return self.reply(200,{"schema":1,"oracle_assets":list(ASSETS),"read_only":True})
            if url.path == "/v1/fomo":
                if fomo is None:
                    return self.reply(503, {"error":"FOMO Radar unavailable"})
                return self.reply(*fomo.route(url.query))
            if url.path == "/v1/finance":
                if finance is None:
                    return self.reply(503, {"error": "Finance data is not configured."})
                return self.reply(*finance.route(url.query))
            if url.path not in ("/v1/oracle", "/v1/oracle/diagnostics"):
                return self.reply(404, {"error":"Not found"})
            q = parse_qs(url.query, max_num_fields=1) if url.query.count("&")==0 else {}
            asset = q.get("asset", [""])[0]
            if asset not in ASSETS or set(q) != {"asset"}:
                return self.reply(400, {"error":"Unsupported asset"})
            if url.path == "/v1/oracle/diagnostics":
                return self.reply(*diagnostics.get(asset))
            snapshot = store.get(asset)
            if asset == "BTC":
                store.note("request", "authorized, snapshot returned" if snapshot else "authorized, no snapshot")
            return self.reply(200, snapshot) if snapshot is not None else self.reply(503, {"error":"No fresh snapshot"})

        do_HEAD = do_GET

        def do_POST(self):
            self.reply(405, {"error":"Read-only endpoint"})

    return Handler


def sampler(stream, store, stop, rest=None, leviathan=False, spot_streams=None, microflow=False):
    from oracle_contract_data import official_terms
    from oracle_factors import factor_snapshot
    from oracle_quant_adapter import live_forecast, settlement_call
    from oracle_reversal import Radar, enrich_estimate
    radars = {asset: Radar() for asset in ASSETS}
    advisors = {asset: OracleAdvisor() for asset in ASSETS}

    while not stop.is_set():
        for asset in ASSETS:
            try:
                quote = stream.view(asset)
                now = datetime.now(timezone.utc)
                terms = official_terms(asset, quote.get("contract"))
                if terms is None or not terms.opened <= now < terms.closes:
                    radars[asset] = Radar()
                    advisors[asset].end_cycle()
                    store.put(asset, None)
                    if asset == "BTC":
                        error = quote.get("error")
                        stage = ("Kalshi REST discovery or socket error" if error else
                                 "market terms did not validate" if quote.get("contract") else
                                 "waiting for Kalshi market discovery")
                        if error in ("HTTP 401", "HTTP 403"):
                            stage = "Kalshi rejected WebSocket credentials"
                        store.note("feed",stage)
                    continue
                ticks = stream.reference_chart_ticks(terms.index, now)
                research = live_forecast(terms, ticks, now, simulate=True)
                quote = dict(quote)
                if microflow:
                    try:
                        micro = stream.micro_view(terms.ticker, now.timestamp())
                        if micro:
                            quote["microflow"] = {key:micro[key] for key in ("source","version","features")}
                    except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
                        pass
                research, quote = enrich_estimate(research, quote, ticks, now, spot_streams or {}, asset)
                quote = with_newest_event(quote, now.timestamp())
                try:
                    research["factors"] = factor_snapshot(terms, ticks, quote, research, now)
                except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
                    research["factors"] = {"measured": {}}
                reversal = radars[asset].update(terms.ticker, research, now.timestamp())
                transport = "websocket"
                rest_status = None
                socket_age = None
                if ticks:
                    source_ms = ticks[-1].get("source_ms")
                    if type(source_ms) is int:
                        socket_age = now.timestamp() - source_ms / 1000
                socket_needs_rest = not ticks or socket_age is None or socket_age > 3
                warming = (research.get("warmup_ticks") is not None
                           and (terms.closes - now).total_seconds() > 60)
                if rest and (socket_needs_rest or warming):
                    from oracle_reference_rest import merge_verified_ticks

                    rest_ticks, rest_status = rest.view(terms.index)
                    at = datetime.now(timezone.utc)
                    combined, mismatch = merge_verified_ticks(ticks, rest_ticks, at.timestamp())
                    if not mismatch and any(t.get("transport") == "CF Benchmarks REST" for t in combined):
                        ticks, now, transport = combined, at, "rest"
                        research = (live_forecast(terms, ticks, now, simulate=True)
                                    if (terms.closes - now).total_seconds() > 60 else {})
                        if research:
                            research, quote = enrich_estimate(research, quote, ticks, now, spot_streams or {}, asset)
                            quote = with_newest_event(quote, now.timestamp())
                            try:
                                research["factors"] = factor_snapshot(terms, ticks, quote, research, now)
                            except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
                                research["factors"] = {"measured": {}}
                            reversal = radars[asset].update(terms.ticker, research, now.timestamp())
                model = wire_snapshot(asset, terms, ticks, research, now, transport)
                enrich(model, terms, research, quote, reversal, now, settlement_call)
                attach_research_fields(model, terms, research, quote, reversal, now)
                try:
                    book = dict(model.get("book") or {})
                    if "volume" not in book:
                        observed = (quote.get("volume_observation") or {}).get("volume")
                        if type(observed) in (int, float):
                            book["volume"] = observed
                    probability = research.get("probability_yes")
                    if probability is None:
                        probability = (model.get("experimental") or {}).get("yes")
                    model["advisor"] = advisors[asset].update(
                        terms.ticker, terms.opened, (model.get("index") or {}).get("value"),
                        probability, now, book=book or None, quote=quote,
                        early_warning=bool(model.get("early_warning")),
                        pre_reversal=model.get("pre_reversal"), reversal=reversal,
                        ev_yes=model.get("ev_yes"), ev_no=model.get("ev_no"))
                except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
                    model["advisor"] = empty_advisor(now)
                if leviathan:
                    try:
                        model["leviathan"] = leviathan_shadow(asset, terms.ticker, quote, spot_streams or {}, now.timestamp())
                    except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
                        # Shadow research must not suppress the official Oracle snapshot.
                        pass
                context = None
                if model["experimental"]["yes"] is not None:
                    diagnostic_quote = {key:quote[key] for key in ("contract", "status", "event", "yes_bid",
                                        "yes_ask", "no_bid", "no_ask", "research_book", "spot",
                                        "book_event", "ticker_event") if key in quote}
                    if leviathan and "leviathan" in quote:
                        diagnostic_quote["leviathan"] = quote["leviathan"]
                    if quote.get("microflow"):
                        diagnostic_quote["microflow"] = quote["microflow"]
                    context = (terms, research["source_ms"], ticks, diagnostic_quote, now, reversal, transport)
                store.put(asset, model, context)
                if asset == "BTC":
                    if model["index"]["status"] == "fresh":
                        stage = "fresh official REST tick" if transport == "rest" else "fresh official socket tick"
                    elif rest_status == "REST access denied by Kalshi":
                        stage = "Kalshi denied REST and socket had no fresh tick"
                    elif rest_status and rest_status.startswith("REST unavailable (HTTP"):
                        stage = "REST unavailable and socket had no fresh tick"
                    else:
                        stage = "no fresh official BTC tick"
                    store.note("feed",stage)
            except Exception:
                # Keep the sampler thread alive so one asset or enrichment failure
                # cannot leave the snapshot store empty forever.
                traceback.print_exc()
                if asset == "BTC":
                    store.note("feed","sample could not be assembled")
                continue
        stop.wait(.8)


def normalize_kalshi_pem(value):
    import re
    import textwrap
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

    raw = value.strip().lstrip("\ufeff").strip()
    if len(raw) >= 2 and raw[0] in "\"'" and raw[0] == raw[-1]:
        raw = raw[1:-1].strip()
    raw = raw.replace("\\r", "\r").replace("\\n", "\n")
    raw = raw.strip()
    match = re.fullmatch(r"-----BEGIN ((?:RSA )?PRIVATE KEY)-----\s*([a-zA-Z0-9+/=\s]+?)\s*-----END \1-----", raw)
    if not match:
        raise SystemExit("ATLAS_KALSHI_PRIVATE_KEY needs the full original PEM including both boundary lines.")
    label, data = match.groups()
    body = "\n".join(textwrap.wrap("".join(data.split()), 64))
    pem = f"-----BEGIN {label}-----\n{body}\n-----END {label}-----\n"
    try:
        key = load_pem_private_key(pem.encode("ascii"), password=None)
        if not isinstance(key, RSAPrivateKey):
            raise ValueError()
    except (TypeError, ValueError):
        raise SystemExit("ATLAS_KALSHI_PRIVATE_KEY is not a valid unencrypted Kalshi RSA key.") from None
    return pem


def main():
    for name in ("ATLAS_KALSHI_AUTHORIZED", "ATLAS_CFBENCHMARKS_AUTHORIZED"):
        if os.environ.get(name,"").lower()!="true":
            raise SystemExit("This service requires existing authorized Kalshi and CF Benchmarks access.")
    token = os.environ.get("ATLAS_HQ_SERVICE_TOKEN")
    store, stop = SnapshotStore(), Event()
    from atlas_hq_finance import FinanceRoutes
    from atlas_hq_fomo import FomoRoutes

    handler = make_handler(store, token, FinanceRoutes(), FomoRoutes())
    key, pem = (os.environ.get(k) for k in ("ATLAS_KALSHI_KEY_ID","ATLAS_KALSHI_PRIVATE_KEY"))
    if not key or not pem:
        raise SystemExit("Configure the existing Kalshi credentials in the host secret manager.")
    pem = normalize_kalshi_pem(pem)
    from market_streams import CoinbaseStream, KalshiStream, KrakenTradeStream

    # Managed Render ingress terminates HTTPS and forwards to PORT. All data
    # paths still require the separate service token. Local runs stay loopback-only.
    managed = os.environ.get("RENDER") == "true"
    bind = ("0.0.0.0", int(os.environ["PORT"])) if managed else ("127.0.0.1",int(os.environ.get("ATLAS_HQ_PORT","8711")))
    with ThreadingHTTPServer(bind,handler) as server:
        leviathan = os.environ.get("ATLAS_LEVIATHAN_SHADOW", "").strip().lower() == "true"
        microflow = os.environ.get("ATLAS_MICROFLOW_SHADOW", "").strip().lower() == "true"
        research = leviathan or os.environ.get("ATLAS_QUANT_SHADOW_AUTHORIZED", "").strip().lower() == "true"
        stream = KalshiStream(key, pem, reference=True, research=research, volume=leviathan or microflow).start()
        spot_streams = {}
        if os.environ.get("ATLAS_COINBASE_AUTHORIZED", "").strip().lower() == "true":
            spot_streams["Coinbase"] = CoinbaseStream(volume=True).start()
        if os.environ.get("ATLAS_KRAKEN_AUTHORIZED", "").strip().lower() == "true":
            spot_streams["Kraken"] = KrakenTradeStream().start()
        from oracle_reference_rest import BenchmarkRest

        rest = (BenchmarkRest(key,pem)
                if os.environ.get("ATLAS_CFBENCHMARKS_REST_BACKUP","true").lower() == "true" else None)
        worker = Thread(target=sampler,args=(stream,store,stop,rest,leviathan,spot_streams,microflow),daemon=True)
        worker.start()
        try:
            server.serve_forever()
        finally:
            stop.set()
            stream.stop.set()
            for spot in spot_streams.values():
                spot.stop.set()
            worker.join(timeout=3)
            if rest:
                rest.pool.shutdown(wait=False, cancel_futures=True)


if __name__=="__main__":
    main()

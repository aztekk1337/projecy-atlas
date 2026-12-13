"""Crimson Intelligence Network publisher. Run with the always-on collector."""

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import time
import psycopg
from urllib.request import Request, urlopen

from discord_delivery import Outbox
from market_streams import KalshiStream
from oracle_feed import ASSETS
from oracle_jsonl import Journal, prediction_id, utc, utc_now

CRIMSON = 0x9B193D
GREEN = 0x25A878
RED = 0xED4567
GOLD = 0xCAA35D
BLOODHUNT_LEDGER = "https://raw.githubusercontent.com/aztekk1337/projecy-atlas/bloodhunt-state/bloodhunt.json"


def embed(title, description, event_id, color=CRIMSON, when=None):
    result = {"title": title, "description": description[:3900], "color": color,
              "footer": {"text": f"ATLAS DISCORD · Crimson Intelligence Network · {event_id}"[:2048]}}
    if when is not None:
        result["timestamp"] = utc(when).isoformat()
    return result


def forecast_event(row, resolved=False):
    key = prediction_id(row["asset"], row["issued_at"], row["target_at"])
    probability = row["probability_up"]
    direction = "UP" if probability >= .5 else "NOT UP"
    body = (f"**{row['asset']}-USD · {direction} · P(up) {probability:.1%}**\n"
            f"Issued {utc(row['issued_at']):%Y-%m-%d %H:%M:%S UTC} · "
            f"target {utc(row['target_at']):%Y-%m-%d %H:%M:%S UTC}\n"
            f"Reference ${row['reference_usd']:,.6g} · forecast ${row['predicted_usd']:,.6g}\n"
            f"Model `{row['model_version']}`\nCoinbase Exchange reference")
    if resolved:
        actual = row["actual_usd"]
        if actual is None:
            label, color = "Unverifiable", GOLD
            body += "\nExact target close unavailable."
        else:
            correct = (probability >= .5) == (actual > row["reference_usd"])
            label, color = ("Correct", GREEN) if correct else ("Incorrect", RED)
            body += f"\nVerified close ${actual:,.6g} · absolute error ${abs(actual-row['predicted_usd']):,.6g}"
        body += f"\nResolved {utc(row['resolved_at']):%Y-%m-%d %H:%M:%S UTC}"
        event_id = f"result:{key}"
        return event_id, embed(f"Oracle Coinbase research result · {label}", body, event_id, color, row["resolved_at"])
    event_id = f"prediction:{key}"
    return event_id, embed("Oracle · Coinbase direction research forecast", body, event_id, CRIMSON, row["recorded_at"])


def research_event(row, outcome=None, volatile=False):
    from oracle_quant_adapter import settlement_call

    key = "cf-math-result:" if outcome else "cf-math-prediction:"
    event_id = key + row["id"]
    p = row["probability_yes"]
    body = (f"**{row['ticker']}** · {row['checkpoint']}m checkpoint\n"
            f"Experimental Gaussian YES {p:.1%} · NO {1 - p:.1%}\n"
            f"CF Benchmarks {row['index']} · target {row['target']} USD · model {row['model_version']}\n"
            f"Issued {utc(row['as_of']).isoformat()} · close {row['close']}\nPrediction ID {row['id']}")
    if simulation := row.get("simulation"):
        q = simulation["probability_yes"]
        body += f"\nStudent-t Monte Carlo YES {q:.1%} · NO {1-q:.1%}"
    measured = (row.get("factors") or {}).get("measured", {})
    if measured:
        main = [f"{label} {measured[label]['value']:+.4g}"
                for label in ("Distance to target", "EWMA volatility", "Partial settlement average")
                if label in measured]
        call = settlement_call(p)
        body += f"\n{row['asset']} call · {call} · " + " · ".join(main)
    if volatile:
        body += "\nTemporary record. A process restart can interrupt tracking."
    if outcome:
        actual = outcome["result"] == "yes"
        call = settlement_call(p)
        judgment = "Neutral" if call == "NEUTRAL" else "Correct" if (call == "YES") == actual else "Incorrect"
        body += (f"\nOfficial Kalshi {outcome['result'].upper()} · settlement index {outcome['settlement_index']} USD"
                 f" · {judgment}")
    title = "Oracle math research · Verified result" if outcome else "Oracle math research · Experimental forecast"
    return event_id, embed(title, body, event_id, GOLD, outcome["settled_at"] if outcome else row["as_of"])


def accuracy_text(rows, now):
    lines = []
    for label, days in (("Daily", 1), ("Weekly", 7), ("Lifetime", None)):
        window = [row for row in rows if days is None
                  or utc(row["issued_at"]) >= now - timedelta(days=days)]
        scored = [row for row in window if row["actual_usd"] is not None]
        correct = sum((row["probability_up"] >= .5) == (row["actual_usd"] > row["reference_usd"])
                      for row in scored)
        score = f"{correct / len(scored):.1%}" if scored else "—"
        lines.append(f"**{label}** · {score} · {correct}/{len(scored)} verified · "
                     f"{sum(row['resolved_at'] is None for row in window)} pending · "
                     f"{sum(row['resolved_at'] is not None and row['actual_usd'] is None for row in window)} unverifiable")
    return "\n".join(lines)


def bloodhunt():
    request = Request(BLOODHUNT_LEDGER, headers={"Cache-Control": "no-cache",
                                                  "User-Agent": "ATLAS LIVE/1.0"})
    with urlopen(request, timeout=5) as response:
        state = json.loads(response.read(2_000_000))
    telemetry = state.get("telemetry", {})
    if not telemetry.get("at"):
        return None
    return {"at": utc(telemetry["at"]).isoformat(), "status": str(telemetry.get("status", "Unknown")),
            "new_trades": int(telemetry.get("new_trades", 0)),
            "decisions": [str(text)[:140] for text in telemetry.get("decisions", [])[:5]]}


def kalshi_service(get=os.environ.get):
    if get("ATLAS_KALSHI_AUTHORIZED", "").lower().strip() != "true":
        return None
    key, pem = get("ATLAS_KALSHI_KEY_ID"), get("ATLAS_KALSHI_PRIVATE_KEY")
    if key and pem:
        volume = str(get("ATLAS_LEVIATHAN_SHADOW", "")).strip().lower() == "true"
        research = volume or str(get("ATLAS_QUANT_SHADOW_AUTHORIZED", "")).strip().lower() == "true"
        return KalshiStream(key, pem.replace("\\n", "\n"), research=research,
                            reference=str(get("ATLAS_CFBENCHMARKS_AUTHORIZED", "")).strip().lower() == "true",
                            fast_reference=str(get("ATLAS_CFBENCHMARKS_5HZ_AUTHORIZED", "")).strip().lower() == "true",
                            volume=volume).start()
    return None


class Publisher:
    def __init__(self, root, ledger, feed, url, kalshi=None, bloodhunt_feed=bloodhunt, contracts=None, research=None, legacy=True, reversal=None, leviathan=False, confirmed=False):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.ledger, self.feed, self.kalshi, self.bloodhunt_feed = ledger, feed, kalshi, bloodhunt_feed
        self.contracts = contracts
        self.research = research
        self.reversal = reversal
        self.leviathan = leviathan
        self.confirmed = confirmed
        self.legacy = legacy
        self.started = time.monotonic()
        self.next_health = 0.
        self.state = Journal(root / "discord-state.jsonl")
        self.outbox = Outbox(root, url)
        # The initial cursor is written before the collector starts issuing forecasts.
        self.state.put("cursor", {"at": utc_now() - timedelta(minutes=1)})
        self.feed_streak = {}
        self.next_bloodhunt = 0.

    def previous(self, name):
        with self.state.open():
            return self.state.entries.get(name)

    def notify(self, event_id, title, body, color, now):
        self.outbox.queue(event_id, embed(title, body, event_id, color, now))

    def publish_forecasts(self, now):
        cursor = utc(self.previous("cursor")["at"])
        for asset in ASSETS:
            for row in self.ledger.changes(asset, cursor):
                if cursor <= row["recorded_at"] < now:
                    self.outbox.queue(*forecast_event(row))
                if row["resolved_at"] and cursor <= row["resolved_at"] < now:
                    self.outbox.queue(*forecast_event(row, resolved=True))
        # Replay a small overlap to cover rows committed while the read was in progress.
        self.state.put("cursor", {"at": max(cursor, now - timedelta(minutes=1))}, replace=True)

    def publish_contracts(self):
        if self.contracts is None:
            return
        outcomes = self.contracts.settled()
        for forecast in self.contracts.forecasts.values():
            key = forecast["id"]
            result = outcomes.get(forecast["ticker"])
            p = forecast["probability_yes"]
            body = (f"**{forecast['ticker']}** · {forecast['checkpoint']}m checkpoint\n"
                    f"Official target ${forecast['target']} · closes {forecast['close']}\n"
                    f"YES {p:.1%} · NO {1-p:.1%} · {forecast['index']}\n"
                    f"Issued {forecast['as_of']} · model `{forecast['model_version']}`\nPrediction ID {key}")
            self.notify("kalshi-prediction:" + key, "Oracle V2 · Kalshi contract prediction",
                        body, CRIMSON, forecast["as_of"])
            if result:
                actual_yes = result["result"] == "yes"
                correct = (p >= .5) == actual_yes
                self.notify("kalshi-result:" + key,
                            f"Oracle V2 · Official Kalshi {result['result'].upper()}",
                            body + f"\nOfficial settlement index ${result['settlement_index']} · {'Correct' if correct else 'Incorrect'}",
                            GREEN if correct else RED, result["settled_at"])

    def publish_research(self):
        if self.research is None or self.contracts is None:
            return
        from oracle_quant_adapter import LIVE_VERSION

        outcomes = self.contracts.settled()
        for row in self.research.forecasts.values():
            if row["model_version"] != LIVE_VERSION:
                continue
            self.outbox.queue(*research_event(row))
            if outcome := outcomes.get(row["ticker"]):
                self.outbox.queue(*research_event(row, outcome))

    def publish_confirmed(self, now):
        if not self.confirmed or self.contracts is None:
            return
        rows = self.contracts.confirmed_calls.history(self.contracts.settled(), now)
        for row in rows:
            if row["pick"] not in ("YES", "NO") or now >= utc(row["close"]):
                continue
            side = "UP" if row["pick"] == "YES" else "DOWN"
            body = (f"**BTC · {side} · LOCKED**\n"
                    f"{row['ticker']} · closes {row['close']}\n"
                    f"Experimental estimate {row['confidence']:.1%} · paper ask {row['entry_ask'] * 100:.1f}¢\n"
                    f"Estimated edge {row['edge_estimate'] * 100:+.1f}¢ per contract after assumed fee.\n"
                    "Unvalidated research; no trade executed.")
            self.notify("confirmed-call:" + row["id"], "Oracle · Confirmed paper call",
                        body, GREEN if side == "UP" else RED, row["recorded_at"])

    def publish_reversals(self, now):
        if self.reversal is None:
            return
        with self.reversal.open():
            recent = [self.reversal.entries[key] for key in self.reversal.recent_keys(now - timedelta(minutes=5))]
        for row in recent:
            if utc(row["as_of"]) > now or row["previous_probability"] is None:
                continue
            key = f"reversal-cooldown:{row['asset']}:{row['event']}"
            last = self.previous(key)
            if last and utc(row["as_of"]) < utc(last["at"]) + timedelta(seconds=60):
                continue
            before, after = row["previous_probability"], row["probability_yes"]
            signals = " · ".join(f"{name} {value:+.3g}" for name, value in row["measured"].items())
            self.notify("radar:" + row["id"], "Atlas · Reversal Radar",
                        f"{row['ticker']} · {row['state']}\nYES {before:.1%} → {after:.1%}\n"
                        f"{signals or 'No additional market factors'}\n"
                        f"Observed {row['as_of']} · {row['model_version']} · {row['id']}",
                        GOLD, row["as_of"])
            self.state.put(key, {"at": row["as_of"]}, replace=True)

    def publish_experiments(self):
        if self.contracts is None:
            return
        outcomes = self.contracts.settled()
        for row in self.contracts.experiments.values():
            key = row["id"]
            p = row["probability_yes"]
            body = (f"**{row['ticker']}** · Coinbase USD proxy · Unvalidated\n"
                    f"Gaussian YES {p:.1%} · {row['as_of']} · closes {row['close']}\n"
                    f"Model {row['model_version']} · official settlement uses CF Benchmarks")
            self.notify("proxy-prediction:" + key, "Oracle experiment · Kalshi contract", body, GOLD, row["as_of"])
            result = outcomes.get(row["ticker"])
            if result:
                actual = result["result"]
                self.notify("proxy-result:" + key, "Oracle experiment · Official Kalshi result",
                            body + f"\nOfficial {actual.upper()} · index {result['settlement_index']} USD",
                            GOLD, result["settled_at"])

    def publish_kalshi_report(self, now):
        if self.contracts is None:
            return
        day = now.date().isoformat()
        if self.previous("kalshi-report") == {"day": day}:
            return
        outcomes = self.contracts.settled()
        lines = []
        groups = [("Validated ML", self.contracts.forecasts)]
        if self.research:
            groups.append(("Experimental CF math", self.research.forecasts))
        if self.legacy:
            groups.append(("Experimental Coinbase proxy", self.contracts.experiments))
        for label, journal in groups:
            forecasts = journal.values()
            if not forecasts:
                continue
            lines.append(f"**{label}**")
            for days in (1, 7):
                sample = [row for row in forecasts if utc(row["as_of"]) >= now - timedelta(days=days)]
                scored = [row for row in sample if row["ticker"] in outcomes]
                correct = sum((row["probability_yes"] >= .5) == (outcomes[row["ticker"]]["result"] == "yes")
                              for row in scored)
                accuracy = f"{correct / len(scored):.1%}" if scored else "—"
                lines.append(f"Trailing {days}d · {accuracy} · {correct}/{len(scored)} verified · {len(sample)} issued")
        if lines:
            self.notify(f"kalshi-accuracy:{day}", "Oracle · Kalshi performance", "\n".join(lines), CRIMSON, now)
            self.state.put("kalshi-report", {"day": day}, replace=True)

    def publish_report(self, now):
        day = now.date().isoformat()
        if self.previous("report") == {"day": day}:
            return
        lines = [f"**{asset}**\n{accuracy_text(self.ledger.history(asset), now)}" for asset in ASSETS]
        self.notify(f"accuracy:{day}", "Oracle accuracy · UTC digest", "\n\n".join(lines), CRIMSON, now)
        self.state.put("report", {"day": day}, replace=True)

    def feed_status(self, name, healthy, now):
        if healthy is None:
            return
        key = "feed:" + name
        previous = self.previous(key)
        candidate, count = self.feed_streak.get(name, (healthy, 0))
        count = count + 1 if candidate == healthy else 1
        self.feed_streak[name] = healthy, count
        if count < 2 or (previous and previous["healthy"] == healthy):
            return
        if previous and utc(previous["at"]) > now - timedelta(minutes=2):
            return
        if previous or not healthy:
            label = "reconnected" if healthy else "disconnected or stale"
            self.notify(f"{key}:{now:%Y%m%dT%H%M}:{healthy}", f"{name} · {label}",
                        "Read-only market data connection.", GREEN if healthy else RED, now)
        self.state.put(key, {"healthy": healthy, "at": now}, replace=True)

    def market_alerts(self, now):
        for asset in ASSETS:
            snapshot = self.feed.latest(asset) if self.feed and self.legacy else None
            self.feed_status("Coinbase " + asset, not snapshot.error and snapshot.fresh(now)
                             if snapshot is not None else None, now)
            if self.kalshi is None:
                continue
            quote = self.kalshi.view(asset, now.timestamp())
            self.feed_status("Kalshi " + asset, quote["status"] in ("Live", "Delayed")
                             if quote["status"] != "Connecting" else None, now)
            market = quote.get("contract")
            if self.leviathan and market:
                self.leviathan_alert(asset, market["ticker"], quote.get("leviathan"), now)
            if quote["status"] != "Live" or not market:
                continue
            bid, ask = quote.get("yes_bid"), quote.get("yes_ask")
            if bid is None or ask is None or not 0 <= bid <= ask <= 1:
                continue
            ticker, mid = market["ticker"], (bid + ask) / 2
            key = "kalshi:" + asset
            previous = self.previous(key)
            changed = previous is not None and previous["ticker"] != ticker
            significant = previous and abs(mid - previous["mid"]) >= .10 - 1e-9
            if changed or (significant and now - utc(previous["at"]) >= timedelta(minutes=5)):
                event_id = f"kalshi:{ticker}:{'open' if changed else now.strftime('%Y%m%dT%H%M')}"
                self.notify(event_id, "Kalshi contract rollover" if changed else "Kalshi market moved",
                            f"**{asset} · {ticker}**\nYES bid {bid:.1%} · ask {ask:.1%} · midpoint {mid:.1%}\n"
                            f"Closes {market['close']}\nKalshi market quotes", GOLD, now)
            elif previous:
                continue
            self.state.put(key, {"ticker": ticker, "mid": mid, "at": now, "bid": bid, "ask": ask}, replace=True)

    def leviathan_alert(self, asset, ticker, snapshot, now):
        if not snapshot or not 0 <= now.timestamp() - snapshot["source"] <= 3:
            return
        trades = snapshot["large"]
        spike = (snapshot.get("relative_5s") or 0) >= 3
        if not trades and not spike and not snapshot.get("absorption"):
            return
        key = f"leviathan:{asset}"
        previous = self.previous(key)
        if previous and now - utc(previous["at"]) < timedelta(minutes=2):
            return
        if trades:
            trade = trades[-1]
            side = "YES" if trade["side"] > 0 else "NO"
            detail = f"Large {side} aggressor print · {trade['quantity']:g} contracts · ${trade['notional']:,.2f} notional"
            identity = f"trade:{trade['id']}"
        else:
            detail = snapshot.get("absorption") or f"Five-second volume {snapshot['relative_5s']:.1f}× prior window"
            identity = f"flow:{int(snapshot['source']) // 120}"
        self.notify(f"leviathan:{ticker}:{identity}", "Atlas Leviathan · Observed Kalshi flow",
                    f"{asset} · {ticker}\n{detail}\nSource UTC {datetime.fromtimestamp(snapshot['source'], now.tzinfo).isoformat()}",
                    GOLD, now)
        self.state.put(key, {"at": now}, replace=True)

    def bloodhunt_alerts(self, now):
        if time.monotonic() < self.next_bloodhunt:
            return
        self.next_bloodhunt = time.monotonic() + 60
        try:
            latest = self.bloodhunt_feed()
        except (OSError, ValueError, TypeError, AttributeError):
            self.feed_status("BLOODHUNT scheduled feed", False, now)
            return
        if not latest:
            return
        active = now - utc(latest["at"]) <= timedelta(minutes=45) and latest["status"] != "FEED ERROR"
        self.feed_status("BLOODHUNT scheduled feed", active, now)
        previous = self.previous("bloodhunt")
        if previous and utc(previous["at"]) >= utc(latest["at"]):
            return
        if active and latest["new_trades"] > 0:
            body = f"{latest['new_trades']} simulated orders · {latest['at']}\n"
            body += "\n".join(latest["decisions"])
            self.notify("bloodhunt:" + latest["at"], "BLOODHUNT · paper scan", body, CRIMSON, now)
        self.state.put("bloodhunt", latest, replace=True)

    def collector_alerts(self, now):
        if time.monotonic() < self.next_health or time.monotonic() - self.started < 90:
            return
        self.next_health = time.monotonic() + 60
        workers, _ = self.ledger.health()
        self.feed_status("Oracle collector heartbeat", any(
            0 <= (now - utc(row["heartbeat_at"])).total_seconds() < 90 for row in workers), now)
        if self.kalshi and hasattr(self.kalshi, "reference_diagnostics"):
            from oracle_contract_data import INDICES
            from oracle_reference import CHANNEL

            for asset, index in INDICES.items():
                primary = next((row for row in self.kalshi.reference_diagnostics(index, now)
                                if row["Channel"] == CHANNEL), None)
                if primary:
                    self.feed_status(f"CF Benchmarks {asset}", primary["Status"] == "Live", now)

    def run(self):
        while True:
            try:
                now = utc_now()
                from atlas_feed_watchdog import queue_runtime_health
                queue_runtime_health(self, now)
                self.outbox.flush(limit=1)
                self.publish_contracts()
                self.publish_research()
                self.publish_confirmed(now)
                self.publish_reversals(now)
                self.publish_kalshi_report(now)
                self.market_alerts(now)
                self.collector_alerts(now)
                if self.legacy:
                    self.publish_forecasts(now)
                    self.publish_experiments()
                    self.publish_report(now)
                    self.bloodhunt_alerts(now)
                self.outbox.flush()
                self.state.put("publisher", {"at": now, "status": "Active"}, replace=True)
            except (psycopg.Error, OSError, ValueError, TypeError) as exc:
                print(f"Atlas Discord publisher: {type(exc).__name__}", flush=True)
            time.sleep(5)

    def start(self):
        from atlas_worker import supervise_worker

        return supervise_worker("atlas-discord", self.run)

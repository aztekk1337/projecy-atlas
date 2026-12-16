"""Deterministic pool fixtures. No exchange access, credentials or real trades."""
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import atlas_fomo as fomo
import bloodhunt_data as data
import bloodhunt_engine as paper


NOW = datetime(2026, 12, 15, 18, tzinfo=timezone.utc)
MINUTE = timedelta(minutes=1)


def raw(key="A", age=45):
    address = key * 42
    return {
        "id": "solana_" + address,
        "attributes": {
            "address": address, "name": "Pool " + key, "pool_created_at": (NOW - age * MINUTE).isoformat(),
            "base_token_price_usd": "0.01", "reserve_in_usd": "80000",
            "volume_usd": {"h1": "30000", "m5": "9000"},
            "price_change_percentage": {"h1": "8", "m5": "6"},
            "transactions": {"h1": {"buys": 90, "sells": 40}, "m5": {"buys": 36, "sells": 12}},
        },
        "relationships": {"dex": {"data": {"id": "pumpswap"}},
                          "base_token": {"data": {"id": "solana_" + key * 36 + "pump"}}},
    }


def pool(key="A", **updates):
    return {**fomo.parse_pool(raw(key), NOW), "source": "Trending", **updates}


def quote(now=NOW, **updates):
    return dict({"observed": now.isoformat(), "price": .01, "liquidity": 79000,
                 "sells": 36, "sells_m5": 12, "move_m5": 5.1}, **updates)


class RadarTests(TestCase):
    def test_discover_deduplicates_tracks_and_handles_partial_failure(self):
        def read(url, timeout):
            if url.endswith("trending_pools"):
                raise OSError()
            if "/multi/" in url:
                return {"data": [raw("B", 9)]}
            return {"data": [None, raw(), raw("/"), raw("C", -10)]}
        rows, errors = fomo.discover(["B" * 42], read=read, clock=lambda: NOW)
        self.assertEqual(errors, ["Trending: OSError"])
        self.assertEqual([p["name"] for p in rows], ["Pool A", "Pool B"])
        self.assertEqual(fomo.watch_next(rows), ["B" * 42])
        self.assertEqual(fomo.screen(rows[1]), "Under 10 min")
        self.assertEqual(fomo.screen(rows[0]), "Candidate")

    def test_metrics_exclude_burst_and_account_for_partial_hour(self):
        self.assertAlmostEqual(pool()["burst"], 9000 / 5 / (21000 / 40))
        self.assertEqual(pool()["share"], .75)
        for volume in ("9000", "8000", "nan", None):
            row = raw()
            row["attributes"]["volume_usd"]["h1"] = volume
            self.assertNotEqual(fomo.screen(fomo.parse_pool(row, NOW)), "Candidate")
        for field, value in (("pump", False), ("b5", 3), ("s5", 0), ("share", .4), ("move", 30),
                             ("move", -10), ("move", None), ("v5", 200), ("liquidity", 20), ("burst", 1.5)):
            self.assertNotEqual(fomo.screen(pool(**{field: value})), "Candidate")

    def test_dex_quote_requires_exact_pair_base_and_chain(self):
        p = pool()
        pair = {"chainId": "solana", "pairAddress": p["address"], "baseToken": {"address": p["token"]},
                "priceUsd": ".01", "liquidity": {"usd": "80000"}, "priceChange": {"m5": 4},
                "txns": {"m5": {"sells": 13}, "h1": {"sells": 55}}}
        with patch("bloodhunt_data.get") as read:
            for change in ({"chainId": "base"}, {"baseToken": {"address": p["token"].lower()}},
                           {"pairAddress": p["address"].lower()}):
                read.return_value = {"pairs": [{**pair, **change}]}
                self.assertIsNone(data.dex_quote(p))
            read.return_value = {"pairs": [pair]}
            self.assertEqual(data.dex_quote(p)["sells_m5"], 13)

    def test_scan_only_reports_confirmation_without_trading(self):
        state = paper.fresh()
        fomo.cycle(state, [pool()], [], quotes=lambda items: {p["id"]: quote() for p in items}, clock=lambda: NOW)
        self.assertEqual(state["passed"], 1)
        self.assertEqual(state["history"], [])

    def test_thin_pool_blocks_exit_and_fresh_marks_return_with_entries_off(self):
        state = paper.fresh()
        key = pool()["id"]
        fomo.cycle(state, [pool()], [], armed=True, quotes=lambda _: {key: quote()}, clock=lambda: NOW)
        later = NOW + MINUTE
        fomo.cycle(state, [], [], quotes=lambda _: {key: quote(later, price=.04, liquidity=30)}, clock=lambda: later)
        self.assertFalse(state["positions"][key]["marked"])
        self.assertEqual(state["cash"], 45)
        later += MINUTE
        fomo.cycle(state, [], [], quotes=lambda _: {key: quote(later)}, clock=lambda: later)
        self.assertTrue(state["positions"][key]["marked"])
        self.assertEqual(len(state["history"]), 1)

    def test_unusable_observations_do_not_trade(self):
        for q in (None, quote(sells_m5=0), quote(move_m5=-1), quote(price=.02), quote(liquidity=5),
                  quote(NOW - MINUTE), quote(NOW + MINUTE)):
            state = paper.fresh()
            fomo.cycle(state, [pool()], [], armed=True, quotes=lambda _: {pool()["id"]: q}, clock=lambda: NOW)
            self.assertEqual(state["cash"], 50)
            self.assertEqual(state["passed"], 0)
        state = paper.fresh()
        fomo.cycle(state, [pool()], [], armed=True, quotes=lambda items: self.assertFalse(items) or {},
                   clock=lambda: NOW + 2 * MINUTE)
        self.assertEqual(state["rows"][0]["reason"], "Stale")

    def test_ranking_bounded_quotes_positions_and_duplicate_scan(self):
        state = paper.fresh()
        rows = [pool(key, burst=3+i) for i, key in enumerate("ABCDEF")]
        rows.append(pool("G", token=pool("F")["token"], burst=12))
        fomo.cycle(state, rows, [], armed=True, quotes=lambda items: {p["id"]: quote() for p in items},
                   clock=lambda: NOW)
        self.assertEqual(state["checked"], 4)
        self.assertEqual(state["cash"], 40)
        self.assertEqual([t["name"] for t in state["history"]], ["Pool G", "Pool E"])
        fomo.cycle(state, rows, [], armed=True, quotes=lambda _: self.fail("duplicate"), clock=lambda: NOW)
        self.assertEqual(len(state["history"]), 2)

    def test_exits_during_outages_no_synthetic_proceeds_or_reentry(self):
        for price, elapsed, reason in ((.02, 2, "Gain target"), (.007, 2, "Loss limit"), (.01, 360, "Time limit")):
            state = paper.fresh()
            key = pool()["id"]
            fomo.cycle(state, [pool()], [], armed=True, quotes=lambda _: {key: quote()}, clock=lambda: NOW)
            self.assertEqual(state["cash"], 45)
            fomo.cycle(state, [], ["offline"], quotes=lambda _: {}, clock=lambda: NOW + MINUTE)
            self.assertFalse(state["positions"][key]["marked"])
            self.assertEqual(state["cash"], 45)
            when = NOW + elapsed * MINUTE
            fomo.cycle(state, [], ["offline"], quotes=lambda _: {key: quote(when, price=price)}, clock=lambda: when)
            self.assertEqual([t["side"] for t in state["history"]], ["BUY", "SELL"])
            self.assertEqual(state["history"][-1]["reason"], reason)
            self.assertAlmostEqual(state["cash"], 45 + 5*.995**2*.98*price/(.01*1.02))
            when += MINUTE
            fomo.cycle(state, [pool(observed=when.isoformat())], [], armed=True,
                       quotes=lambda _: {key: quote(when)}, clock=lambda: when)
            self.assertFalse(state["positions"])


class RadarUI(TestCase):
    def test_phone_navigation_auto_off_and_return(self):
        now = fomo.utc_now()
        with patch("atlas_fomo_ui.worker_snapshot", return_value=(None, False, "Test")), \
             patch("atlas_fomo_ui.public_scan", return_value=([pool(observed=now.isoformat())], [])), \
             patch("bloodhunt_data.dex_quote", return_value=quote(now)), \
             patch("oracle_contract_ui.contract_quote", return_value={"status": "Disconnected", "contract": None}), \
             patch("oracle_contract_ui.server_opt_in", return_value=False):
            app = AppTest.from_file("app.py", default_timeout=25).run()
            app.selectbox(key="oracle_performance_view").set_value("FOMO Radar").run()
            self.assertFalse(list(app.exception), [e.message for e in app.exception])
            self.assertEqual(app.radio(key="fomo_account").value, "Background")
            app.radio(key="fomo_account").set_value("This tab").run()
            self.assertFalse(app.toggle(key="fomo_auto").value)
            self.assertFalse(app.toggle(key="fomo_adaptive").value)
            self.assertEqual(app.session_state["fomo_session"]["passed"], 1)
            self.assertFalse(app.session_state["fomo_session"]["history"])
            app.session_state["fomo_session"]["last_scan"] = (now - 2 * MINUTE).isoformat()
            app.toggle(key="fomo_auto").set_value(True).run()
            self.assertEqual(app.session_state["fomo_session"]["cash"], 45)
            app.sidebar.button(key="atlas_nav_crypto").click().run()
            self.assertEqual(app.selectbox(key="oracle_performance_view").value, "Live Probability Engine")
            app.sidebar.button(key="atlas_nav_fomo").click().run()
            self.assertFalse(list(app.exception))
            app.radio(key="fomo_account").set_value("This tab").run()
            self.assertFalse(app.toggle(key="fomo_auto").value)
            self.assertEqual(app.session_state["fomo_session"]["cash"], 45)

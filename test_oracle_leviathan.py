from collections import deque
from datetime import datetime, timezone
from unittest import TestCase

from market_streams import KrakenTradeStream
from oracle_leviathan import Trade, TradeTape, checkpoint_snapshot, liquidity, normalize


class LeviathanTests(TestCase):
    def test_aggressor_normalization_and_quote_currency(self):
        coinbase = {"type": "match", "trade_id": 1, "side": "sell", "size": "2", "price": "100"}
        kraken = {"trade_id": 1, "side": "sell", "qty": "2", "price": "100"}
        kalshi = {"trade_id": "id", "taker_outcome_side": "no", "count_fp": "5", "no_price_dollars": ".67"}
        self.assertEqual(normalize("Coinbase", coinbase, 100, 100.1).direction, 1)
        self.assertEqual(normalize("Kraken", kraken, 100, 100.1).direction, -1)
        contract = normalize("Kalshi", kalshi, 100, 100.1)
        self.assertEqual(contract.direction, -1)
        self.assertAlmostEqual(contract.notional, 3.35)
        self.assertIsNone(normalize("Coinbase", {**coinbase, "type": "last_match"}, 100, 100.1))
        self.assertIsNone(normalize("Coinbase", coinbase, 101, 100))
        self.assertIsNone(normalize("Coinbase", coinbase, 100, 104))

    def test_kraken_batched_updates_are_individual_deduplicated_trades(self):
        at = datetime(2026, 12, 11, tzinfo=timezone.utc)
        feed = KrakenTradeStream()
        feed.connected = True
        rows = [{"symbol": "BTC/USD", "trade_id": i, "side": "buy" if i == 1 else "sell",
                 "qty": i, "price": 100, "timestamp": at.isoformat()} for i in (1, 2)]
        packet = {"channel": "trade", "type": "update", "data": rows}
        for _ in range(2):
            feed.apply(packet, at.timestamp() + .1)
        self.assertEqual(len(feed.tapes["BTC/USD"].rows), 2)
        reading = feed.volume_view("BTC", at.timestamp() + 1.1)
        self.assertIsNotNone(reading)
        self.assertEqual(reading["unit"], "USD notional")
        self.assertIsNone(feed.volume_view("BTC", at.timestamp() + 4))
        feed.connected = False
        self.assertIsNone(feed.volume_view("BTC", at.timestamp() + 1))

    def test_kalshi_windows_use_count_and_yes_equivalent_vwap(self):
        tape = TradeTape("Kalshi")
        tape.observe(Trade("old", 100, 100, .4, 1, 1, .4))
        tape.observe(Trade("buy", 108, 108, .45, 4, 1, 1.8))
        tape.observe(Trade("sell", 109, 109, .60, 2, -1, 1.2))
        result = tape.view(110)
        self.assertEqual(result["unit"], "contracts")
        self.assertEqual(result["windows"]["5"]["delta"], 2)
        self.assertAlmostEqual(result["windows"]["5"]["vwap"], 2.6 / 6)
        self.assertNotIn("15", result["windows"])
        export = checkpoint_snapshot({"contract": {"ticker": "one"}, "leviathan": result}, 110, "one")
        self.assertAlmostEqual(export["pressure"], 1 / 3)
        self.assertNotIn("large", export)
        self.assertTrue(tape.price_path(110, 15))
        self.assertIn("last_price", result)

    def test_adaptive_large_prints_do_not_learn_from_current_batch(self):
        tape = TradeTape("Coinbase")
        for i in range(101):
            instant = 100 + i / 10
            tape.observe(Trade(str(i), instant, instant, 100, 1, 1, 100))
        for i in range(2):
            tape.observe(Trade(f"large-{i}", 112, 112, 100, 12, 1, 1200))
        view = tape.view(113)
        self.assertEqual(view["large_count"], 2)
        self.assertEqual(view["large_delta"], 2400)

    def test_absorption_is_marked_only_on_observed_counterpressure(self):
        tape = TradeTape("Coinbase")
        samples = [(100, 100, 1), (104, 100, 1), (108, 101, 11), (110, 100, 11)]
        for i, (t, price, quantity) in enumerate(samples):
            tape.observe(Trade(str(i), t, t, price, quantity, 1, price * quantity))
        result = tape.view(110)
        self.assertEqual(result["absorption"], "Possible seller absorption")
        self.assertTrue(result["divergence"])
        self.assertEqual(result["windows"]["5"]["sell"], 0)

    def test_depth_depletion_and_capacity_reduce_coverage(self):
        history = deque([(100, 40, .01)])
        view = liquidity(history, {"source": 105, "received": 105, "bid_depth_5": 7,
                                   "ask_depth_5": 13, "spread": .02}, 105)
        self.assertEqual(view["depth_fraction_change"], -.5)
        self.assertEqual(view["spread_change"], .01)
        tape = TradeTape("Kraken", limit=2)
        for t in (100, 101, 104):
            tape.observe(Trade(str(t), t, t, 1, 1, 1, 1))
        self.assertNotIn("5", tape.view(104)["windows"])

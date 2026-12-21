"""HQ display preserves the existing read-only Leviathan model and gating."""
from unittest import TestCase

from atlas_hq_api import SnapshotStore
from atlas_hq_leviathan import age_leviathan, leviathan_shadow
from oracle_leviathan import VERSION

NOW = 1_800_000_001.0
TICKER = "KXBTC15M-FIXTURE"
def snapshot(exchange="Kalshi", source=NOW-1):
    return {"version": VERSION, "exchange": exchange, "source": source, "received": source+.1,
            "windows":{"5":{"imbalance":.8, "buy":8, "sell":1, "vwap":float("nan")}},
            "relative_5s":3.4, "divergence":True, "large_count":1,
            "large":[{"id":"not-exported", "source":source, "receipt":source+.1,
                      "price":.43, "quantity":56,"side":1}]}

class FixtureSpot:
    def volume_view(self, asset, now):
        assert (asset,now) == ("BTC",NOW)
        return snapshot("Coinbase")

class LeviathanTests(TestCase):
    def test_source_reuse_and_redaction(self):
        shadow = leviathan_shadow("BTC", TICKER, {"contract":{"ticker":TICKER},"leviathan":snapshot()},
                                  {"Coinbase":FixtureSpot()}, NOW)
        self.assertEqual((shadow["mode"],shadow["forecast_weight"]), ("shadow",0))
        kalshi, coinbase = shadow["sources"]
        self.assertEqual((kalshi["unit"],coinbase["unit"]), ("contracts","USD notional"))
        self.assertEqual(kalshi["windows"]["5"]["imbalance"],.8)
        self.assertIsNone(kalshi["windows"]["5"]["vwap"])
        self.assertNotIn("id",kalshi["large"][0])
        self.assertEqual(len(age_leviathan(shadow,(NOW+2.1)*1000)["sources"]),2)

    def test_contract_mismatch_and_future_or_stale_rejected(self):
        for quote in [
            {"contract":{"ticker":"previous"},"leviathan":snapshot()},
            {"contract":{"ticker":TICKER},"leviathan":snapshot(source=NOW+1)},
            {"contract":{"ticker":TICKER},"leviathan":snapshot(source=NOW-3.1)},
        ]:
            with self.subTest(quote=quote):
                row, = leviathan_shadow("BTC", TICKER, quote, {}, NOW)["sources"]
                self.assertEqual(row["status"],"waiting")
                self.assertNotIn("windows",row)

    def test_index_and_shadow_freshness_independent_no_model_weight(self):
        now = [NOW]
        store = SnapshotStore(now=lambda:now[0])
        body = {"observed_at_ms":int(NOW*1000), "index":{"source_ms":int(NOW*1000), "status":"fresh","value":95000},
                "experimental":{"yes":.71}}
        store.put("BTC", body)
        self.assertNotIn("leviathan", store.get("BTC"))
        body["leviathan"] = leviathan_shadow("BTC", TICKER,
            {"contract":{"ticker":TICKER},"leviathan":snapshot(source=NOW-2)}, {}, NOW)
        store.put("BTC",body)
        self.assertEqual(store.get("BTC")["leviathan"]["sources"][0]["status"],"fresh")
        now[0]+=1.1
        visible=store.get("BTC")
        self.assertEqual(visible["leviathan"]["sources"][0]["status"],"waiting")
        self.assertEqual(visible["index"]["status"],"fresh")
        self.assertEqual(visible["experimental"],{"yes":.71})

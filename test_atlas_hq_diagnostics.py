from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase

from atlas_hq_diagnostics import Diagnostics, render
from oracle_quant_adapter import live_forecast

NOW = datetime(2026,12,21,10,4,tzinfo=timezone.utc)
SOURCE = int(NOW.timestamp()*1000)
TERMS = SimpleNamespace(asset="BTC",ticker="KXBTC15M-FIXTURE",index="BRTI",target=Decimal("95000"),
                        precision=2,opened=NOW-timedelta(minutes=4),closes=NOW+timedelta(minutes=11))
TICKS = [{"source_ms": SOURCE + i*1000, "received":NOW.timestamp()+i,
          "price":95000.0+i*0.9+(i%4)*0.3} for i in range(-35,1)]
QUOTE = {"contract":{"ticker": TERMS.ticker}}
REV = {}

class DiagnosticsTests(TestCase):
    def test_real_research_reuses_live_baseline_and_separate_simulation(self):
        result = render(TERMS, TICKS, QUOTE, NOW, REV, "websocket")
        expected = live_forecast(TERMS,TICKS,NOW,simulate=False)["probability_yes"]
        self.assertEqual(result["mode"],"research_only")
        self.assertEqual(result["confirmed_call"]["status"],"unavailable")
        self.assertEqual(result["forecast_weight"],0)
        self.assertEqual(result["diagnostics"]["apex"]["contributors"],["Quant"])
        self.assertEqual(result["diagnostics"]["apex"]["independent_yes"],expected)
        self.assertIsNone(result["diagnostics"]["apex"]["market_informed_yes"])
        self.assertGreater(result["diagnostics"]["simulation"]["paths"],0)
        self.assertIn("factors",result["diagnostics"])

    def test_request_freshness_retains_no_stale_diagnostic(self):
        context = TERMS,SOURCE,TICKS,QUOTE,NOW,REV,"websocket"
        clock = [NOW.timestamp()+1]
        service = Diagnostics(lambda _asset:context, lambda:clock[0])
        status,payload = service.get("BTC")
        self.assertEqual(status,200)
        self.assertEqual(payload["valid_for_ms"],2000)
        clock[0]+=2.1
        self.assertEqual(service.get("BTC")[0],503)
        self.assertEqual(Diagnostics(lambda _asset:None, lambda:clock[0]).get("BTC")[0],503)

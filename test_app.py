"""Offline integration smoke test with a deterministic market data fixture."""
import unittest
from unittest.mock import patch
import pandas as pd
from streamlit.testing.v1 import AppTest

def sample_quote(symbol):
    index = pd.date_range("2025-01-01", periods=250, freq="D")
    close = pd.Series(range(100,350), index=index, dtype=float)
    frame = pd.DataFrame({"Open":close-.5,"High":close+1,"Low":close-1,"Close":close})
    frame["SMA50"]=frame.Close.rolling(50).mean()
    frame["SMA200"]=frame.Close.rolling(200).mean()
    return dict(price=float(close.iloc[-1]),fast=float(frame.SMA50.iloc[-1]),slow=float(frame.SMA200.iloc[-1]),date=str(index[-1].date()),chart=frame),""

class AppSmokeTest(unittest.TestCase):
    def test_mobile_styles_loaded(self):
        from atlas_mobile import MOBILE_CSS
        self.assertIn("min-height: 44px",MOBILE_CSS)
        self.assertIn("repeat(3, minmax(0, 1fr))",MOBILE_CSS)
        self.assertIn("safe-area-inset-bottom",MOBILE_CSS)
        with patch("market_data.quote",side_effect=sample_quote), patch("urllib.request.urlopen",side_effect=OSError("offline")), patch("live_ui.snapshot",return_value=(None,"offline")):
            app=AppTest.from_file("app.py",default_timeout=30).run()
            self.assertTrue(any("grid-template-columns: repeat(3, minmax(0, 1fr))" in m.value for m in app.markdown))
            app.radio(key="atlas_module").set_value("ORACLE").run()
            self.assertFalse(list(app.exception),[e.message for e in app.exception])
            self.assertTrue(any("grid-template-columns: repeat(3, minmax(0, 1fr))" in m.value for m in app.markdown))

    def test_dashboard_renders_without_network(self):
        with patch("market_data.quote",side_effect=sample_quote), patch("urllib.request.urlopen",side_effect=OSError("offline")), patch("live_ui.snapshot",return_value=(None,"offline")):
            app = AppTest.from_file("app.py", default_timeout=30).run()
            self.assertFalse(list(app.exception), [e.message for e in app.exception])
            self.assertIn("$50.00",[m.value for m in app.metric])
            self.assertTrue(any(b.label=="Paper BUY" for b in app.button))
            self.assertTrue(any(b.label=="Paper SELL" for b in app.button))

    def test_stock_auto_scan_records_real_activity(self):
        with patch("market_data.quote",side_effect=sample_quote), patch("urllib.request.urlopen",side_effect=OSError("offline")), patch("live_ui.snapshot",return_value=(None,"offline")):
            app=AppTest.from_file("app.py",default_timeout=30).run()
            app.toggle(key="atlas_auto").set_value(True).run()
            self.assertFalse(list(app.exception),[e.message for e in app.exception])
            self.assertEqual(len(app.session_state["atlas_scan_events"]),1)
            self.assertEqual(app.session_state["atlas_scan_events"][0]["orders"],1)
            self.assertEqual(len(app.session_state["atlas_account"]["history"]),1)
            app.run()
            self.assertEqual(len(app.session_state["atlas_scan_events"]),1)
            self.assertEqual(len(app.session_state["atlas_account"]["history"]),1)
            app.toggle(key="atlas_auto").set_value(False).run()
            self.assertFalse(list(app.exception),[e.message for e in app.exception])

    def test_oracle_preview_isolated_and_navigation_keeps_account(self):
        with patch("market_data.quote",side_effect=sample_quote), patch("urllib.request.urlopen",side_effect=OSError("offline")), patch("live_ui.snapshot",return_value=(None,"offline")):
            app=AppTest.from_file("app.py",default_timeout=30).run()
            app.text_input(key="atlas_watchlist").set_value("SPY, BTC-USD").run()
            app.toggle(key="atlas_auto").set_value(True).run()
            self.assertEqual(len(app.session_state["atlas_account"]["history"]),1)
            app.radio(key="atlas_module").set_value("ORACLE").run()
            self.assertFalse(list(app.exception),[e.message for e in app.exception])
            self.assertFalse(app.session_state["atlas_auto"])
            self.assertFalse(any(b.label=="Paper BUY" for b in app.button))
            self.assertTrue(all(b.disabled for b in app.button if b.label in ("Paper YES","Paper NO")))
            app.toggle(key="oracle_demo").set_value(True).run()
            self.assertTrue(any(m.label=="Example virtual bankroll" and m.value=="$50.00" for m in app.metric))
            app.selectbox(key="oracle_asset").set_value("ETH").run()
            app.toggle(key="oracle_demo").set_value(False).run()
            self.assertFalse(list(app.exception),[e.message for e in app.exception])
            self.assertTrue(any(m.label=="Reference UP probability" and m.value=="—" for m in app.metric))
            app.radio(key="atlas_module").set_value("ATLAS").run()
            self.assertFalse(list(app.exception),[e.message for e in app.exception])
            self.assertEqual(app.text_input(key="atlas_watchlist").value,"SPY, BTC-USD")
            self.assertFalse(app.toggle(key="atlas_auto").value)
            self.assertEqual(len(app.session_state["atlas_account"]["history"]),1)
            app.radio(key="atlas_module").set_value("ORACLE").run()
            self.assertEqual(app.selectbox(key="oracle_asset").value,"ETH")
            self.assertFalse(app.toggle(key="oracle_demo").value)

    def test_oracle_live_path_with_fixture(self):
        import os
        from datetime import datetime,timezone,timedelta
        import math
        from live_data import parse_markets
        now=datetime.now(timezone.utc)
        index=pd.date_range(end=pd.Timestamp(now).floor("min")-pd.Timedelta(minutes=1),periods=7200,freq="min")
        history=pd.Series([100+.002*i+math.sin(i/11)+.2*math.sin(i/3) for i in range(len(index))],index=index)
        fixture=dict(ticker="KXBTC15M-TEST",title="Fixture contract",status="active",
                     open_time=(now-timedelta(minutes=1)).isoformat(),close_time=(now+timedelta(minutes=14)).isoformat(),
                     yes_bid_dollars="0.40",yes_ask_dollars="0.60",no_bid_dollars="0.40",no_ask_dollars="0.60")
        rows=parse_markets({"markets":[fixture]},"BTC",now)
        with patch.dict(os.environ,{"ATLAS_KALSHI_AUTHORIZED":"true"}), patch("market_data.quote",side_effect=sample_quote), patch("urllib.request.urlopen",side_effect=OSError("offline")), patch("oracle_prediction_ui.snapshot",return_value=({"history":history},"")), patch("live_ui.market_snapshot",return_value=(rows,"")):
            app=AppTest.from_file("app.py",default_timeout=30).run()
            app.radio(key="atlas_module").set_value("ORACLE").run()
            self.assertFalse(list(app.exception),[e.message for e in app.exception])
            self.assertTrue(any(m.label=="YES ask" and m.value=="60.0¢" for m in app.metric))
            self.assertTrue(any(m.label=="Reference UP probability" and m.value!="—" for m in app.metric))
            app.button(key="oracle_record_once").click().run()
            self.assertFalse(list(app.exception),[e.message for e in app.exception])
            self.assertEqual(len(app.session_state["oracle_prediction_log"]),1)
            app.run()
            self.assertEqual(len(app.session_state["oracle_prediction_log"]),1)

    def test_bloodhunt_panel_renders(self):
        from bloodhunt_engine import fresh
        from test_bloodhunt import p
        from bloodhunt_telemetry import run_scan
        state=fresh()
        run_scan(state,[p(liquidity=1)],[],lambda _:None,auto=False)
        with patch("market_data.quote",side_effect=sample_quote), patch("urllib.request.urlopen",side_effect=OSError("offline")), patch("bloodhunt_ui.remote",return_value=state):
            app=AppTest.from_file("app.py",default_timeout=30).run()
            app.radio(key="atlas_module").set_value("BLOODHUNT").run()
            self.assertFalse(list(app.exception),[e.message for e in app.exception])
            self.assertTrue(any(m.label=="Pools found" and m.value=="1" for m in app.metric))
            self.assertTrue(any(m.label=="Rejected" and m.value=="1" for m in app.metric))

if __name__=="__main__":
    unittest.main()

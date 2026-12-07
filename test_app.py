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
    def test_dashboard_renders_without_network(self):
        with patch("market_data.quote",side_effect=sample_quote), patch("urllib.request.urlopen",side_effect=OSError("offline")):
            app = AppTest.from_file("app.py", default_timeout=30).run()
            self.assertFalse(list(app.exception), [e.message for e in app.exception])
            self.assertIn("$50.00",[m.value for m in app.metric])
            self.assertTrue(any(b.label=="Paper BUY" for b in app.button))
            self.assertTrue(any(b.label=="Paper SELL" for b in app.button))

    def test_stock_auto_scan_records_real_activity(self):
        with patch("market_data.quote",side_effect=sample_quote), patch("urllib.request.urlopen",side_effect=OSError("offline")):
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

    def test_bloodhunt_panel_renders(self):
        from bloodhunt_engine import fresh
        from test_bloodhunt import p
        from bloodhunt_telemetry import run_scan
        state=fresh()
        run_scan(state,[p(liquidity=1)],[],lambda _:None,auto=False)
        with patch("market_data.quote",side_effect=sample_quote), patch("urllib.request.urlopen",side_effect=OSError("offline")), patch("bloodhunt_ui.remote",return_value=state):
            app=AppTest.from_file("app.py",default_timeout=30).run()
            app.checkbox(key="bloodhunt_open").check().run()
            self.assertFalse(list(app.exception),[e.message for e in app.exception])
            self.assertTrue(any(m.label=="Pools found" and m.value=="1" for m in app.metric))
            self.assertTrue(any(m.label=="Rejected" and m.value=="1" for m in app.metric))

if __name__=="__main__":
    unittest.main()

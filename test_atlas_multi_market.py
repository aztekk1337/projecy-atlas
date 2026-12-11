from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from oracle_finance import FinanceFeed, settlement_adapter
from oracle_finance_monitor import FinanceMonitor, configured_series
from test_oracle_finance import NOW, SERIES


class MultiMarketTests(TestCase):
    def test_sidebar_defaults_and_remembers_categories(self):
        app = AppTest.from_string("""
import streamlit as st
from atlas_market_nav import market_sidebar, remember_choice, selection
category = market_sidebar()
options = ['BTC','ETH'] if category == 'crypto' else ['EUR/USD','USD/JPY']
param = f'symbol_{category}'
st.selectbox('Asset', options, index=selection(param, options), key=param,
             on_change=remember_choice, args=(param,param))
st.write(category)
""").run()
        self.assertFalse(list(app.exception))
        self.assertEqual(app.selectbox[0].value, "BTC")
        app.selectbox[0].select("ETH").run()
        app.sidebar.button(key="atlas_nav_finance").click().run()
        self.assertEqual(app.selectbox[0].value, "EUR/USD")
        app.selectbox[0].select("USD/JPY").run()
        app.sidebar.button(key="atlas_nav_collapse").click().run()
        self.assertEqual(app.query_params["atlas_rail"], "1")
        app.sidebar.button(key="atlas_nav_crypto").click().run()
        self.assertEqual(app.selectbox[0].value, "ETH")
        app.sidebar.button(key="atlas_nav_finance").click().run()
        self.assertEqual(app.selectbox[0].value, "USD/JPY")

    def test_finance_monitor_is_bounded_and_does_not_publish_prices(self):
        self.assertEqual(configured_series("KXEURUSD15M,KXEURUSD15M"), (SERIES.ticker,))
        with self.assertRaises(ValueError):
            configured_series("KXAAA15M,KXBBB15M,KXCCC15M,KXDDD15M,KXEEE15M")
        with self.assertRaises(ValueError):
            configured_series("KXEURUSD15MTEST")
        with TemporaryDirectory() as directory:
            feed = Mock()
            feed.catalog.return_value = ([SERIES], "")
            feed.snapshot.return_value = ([{"yes_bid": .46}], "")
            monitor = FinanceMonitor(directory, (SERIES.ticker,), feed)
            row = monitor.cycle(NOW)[SERIES.ticker]
            self.assertEqual(row["status"], "Available")
            self.assertNotIn("yes_bid", (Path(directory) / "finance-monitor.json").read_text())
            feed.snapshot.return_value = ([], "")
            self.assertEqual(monitor.cycle(NOW)[SERIES.ticker]["status"], "No active contract")
            feed.catalog.assert_called_once()

    def test_finance_adapter_keeps_freshness_and_source_separate(self):
        result = settlement_adapter(SERIES, {"rules": "Pyth Network Close Price"})
        self.assertEqual(result["method"], "Pyth exchange-rate close")
        self.assertEqual(result["forecast"], "Unavailable")
        feed = FinanceFeed()
        with patch.object(feed, "read") as network:
            with self.assertRaises(ValueError):
                feed.orderbook(SERIES, "KXBTC15M-WRONG")
            network.assert_not_called()

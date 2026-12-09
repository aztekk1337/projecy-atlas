"""Exercise the JSONL history bridge and separate Streamlit performance routes."""

from datetime import datetime, timedelta, timezone
from http.server import HTTPServer
import json
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from streamlit.testing.v1 import AppTest

from oracle_contract_data import official_terms
from oracle_contract_service import ContractArchive
from oracle_history_snapshot import make_handler, read_snapshot, snapshot
from oracle_quant_adapter import LIVE_VERSION
from oracle_quant_capture import QuantArchive
from test_oracle_contract import market


class OracleHistoryTest(TestCase):
    def fixture(self, root):
        now = datetime.now(timezone.utc)
        terms = official_terms("BTC", market(now - timedelta(minutes=30)))
        issued = terms.closes - timedelta(minutes=5)
        raw = {**terms.as_record(), "as_of": issued, "id": "historical-fixture", "checkpoint": 5,
               "probability_yes": .8, "model_version": LIVE_VERSION, "target": str(terms.target)}
        QuantArchive(root).forecasts.put(raw["id"], raw)
        ContractArchive(root).settlements.put(terms.ticker, {
            "ticker": terms.ticker, "result": "yes", "settlement_index": "50001",
            "settled_at": terms.closes + timedelta(seconds=1)})
        return snapshot(root, "BTC")

    def test_bridge_restricts_access_to_read_only_and_keeps_model_groups_separate(self):
        token = "x" * 48
        with TemporaryDirectory() as root:
            self.fixture(root)
            with HTTPServer(("127.0.0.1", 0), make_handler(root, token)) as server:
                worker = Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    url = f"http://127.0.0.1:{server.server_port}/oracle-history/BTC"
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(url, timeout=3)
                    self.assertEqual(denied.exception.code, 401)
                    header = {"Authorization": "Bearer " + token}
                    with urlopen(Request(url, headers=header), timeout=3) as response:
                        data = json.load(response)
                    self.assertEqual(data["models"]["research"]["rows"][0]["id"], "historical-fixture")
                    self.assertFalse(data["models"]["validated"]["rows"])
                    with self.assertRaises(HTTPError) as readonly:
                        urlopen(Request(url, headers=header, method="POST"), timeout=3)
                    self.assertEqual(readonly.exception.code, 501)
                finally:
                    server.shutdown()
                    worker.join(timeout=3)

    def test_remote_history_renders_research_accuracy_and_no_chart_without_local_storage(self):
        with TemporaryDirectory() as root:
            data = self.fixture(root)
        url, token = "https://atlas.fixture/oracle-history", "x" * 48
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(data, default=str).encode()
        self.assertEqual(read_snapshot(url, token, "BTC", opener=opener)["asset"], "BTC")
        self.assertEqual(opener.open.call_args.args[0].get_header("Authorization"), "Bearer " + token)
        with patch.dict("os.environ", {"ATLAS_ORACLE_HISTORY_URL": url, "ATLAS_ORACLE_HISTORY_TOKEN": token,
                                       "ATLAS_ORACLE_DATA_DIR": "", "ATLAS_DISCORD_STATE_DIR": "",
                                       "ATLAS_QUANT_SHADOW_AUTHORIZED": "false", "ATLAS_COINBASE_AUTHORIZED": "false",
                                       "ATLAS_KALSHI_AUTHORIZED": "false"}), \
             patch("oracle_performance.history_snapshot", return_value=data), \
             patch("oracle_contract_ui.benchmark_chart") as chart:
            app = AppTest.from_file("app.py", default_timeout=30).run()
            app.radio(key="oracle_performance_view").set_value("Performance & prediction log").run()
            self.assertFalse(list(app.exception))
            self.assertEqual(next(m.value for m in app.metric if m.label == "Recorded-window accuracy"), "100.0%")
            next(widget for widget in app.radio if widget.label == "Kalshi prediction records").set_value("Validated ML").run()
            self.assertTrue(any("No validated ml forecasts" in item.value for item in app.info))
            chart.assert_not_called()

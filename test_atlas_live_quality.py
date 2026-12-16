"""Smoke-check hosted routes without starting external feeds."""
from unittest import TestCase
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


class RoutedCollectorTests(TestCase):
    def test_fomo_bookmark_starts_oracle_without_opening_crypto_first(self):
        with patch("oracle_ui.recording_status") as start, \
                patch("atlas_fomo_ui.worker_snapshot", return_value=(None, False, "Test")):
            app = AppTest.from_string("""
from oracle_ui import production_panel
import streamlit as st
st.query_params['atlas_market'] = 'fomo'
production_panel()
""").run()
            self.assertFalse(list(app.exception), [e.message for e in app.exception])
            start.assert_called_once()
            self.assertTrue(any(h.value == "FOMO Radar" for h in app.subheader))

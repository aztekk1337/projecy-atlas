from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from oracle_hosted_recovery import refresh_contract_ui


class HostedOverlaysTests(TestCase):
    def test_refresh_rebinds_only_the_old_display_modules_once(self):
        chart = SimpleNamespace(benchmark_chart=lambda *_: None)
        summary = SimpleNamespace()
        ui = SimpleNamespace(STABLE_CHART_SLOT="atlas_live_contract_chart",
                             benchmark_chart=chart.benchmark_chart)
        modules = {"oracle_terminal": chart, "oracle_terminal_summary": summary, "oracle_contract_ui": ui}

        def swap(module):
            if module is chart:
                chart.COMPACT_REVERSAL_MARKERS = 1
                chart.benchmark_chart = lambda *_: None
            elif module is summary:
                summary.REVERSAL_MARKER_SCHEMA = 1
            elif module is ui:
                ui.benchmark_chart = chart.benchmark_chart
                ui.REFERENCE_CONTINUITY = 1

        with patch("oracle_hosted_recovery.import_module", side_effect=modules.__getitem__), \
                patch("oracle_hosted_recovery.reload", side_effect=swap) as reload:
            refresh_contract_ui()
            refresh_contract_ui()
        self.assertEqual([call.args[0] for call in reload.call_args_list], [chart, summary, ui])

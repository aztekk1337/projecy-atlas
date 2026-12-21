from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from oracle_hosted_chart import refresh_contract_ui


class HostedContractUiTests(TestCase):
    def test_old_module_is_reloaded_once_across_reruns(self):
        old_ui = SimpleNamespace(contract_panel=lambda: None, terminal_reference_ticks=lambda *_: ([], None))

        def bring_in_compatible_ui(module):
            self.assertIs(module, old_ui)
            module.STABLE_CHART_SLOT = "atlas_live_contract_chart"
            return module

        with patch("oracle_hosted_chart.import_module", return_value=old_ui) as load, \
             patch("oracle_hosted_chart.reload", side_effect=bring_in_compatible_ui) as reload:
            refresh_contract_ui()
            refresh_contract_ui()
        reload.assert_called_once_with(old_ui)
        self.assertEqual([call.args for call in load.call_args_list],
                         [("oracle_contract_ui",), ("oracle_contract_ui",)])

    def test_current_ui_is_not_reloaded(self):
        current_ui = SimpleNamespace(STABLE_CHART_SLOT="atlas_live_contract_chart")
        with patch("oracle_hosted_chart.import_module", return_value=current_ui), \
             patch("oracle_hosted_chart.reload") as reload:
            refresh_contract_ui()
        reload.assert_not_called()

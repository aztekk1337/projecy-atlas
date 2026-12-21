"""Load the revised Oracle chart on a running Streamlit deployment."""

from importlib import import_module, reload
from threading import Lock

_contract_ui_lock = Lock()


def refresh_contract_ui():
    """Refresh outdated display modules without clearing state or stopping feeds."""
    with _contract_ui_lock:
        chart = import_module("oracle_terminal")
        if not getattr(chart, "COMPACT_REVERSAL_MARKERS", None):
            reload(chart)
        summary = import_module("oracle_terminal_summary")
        if not getattr(summary, "REVERSAL_MARKER_SCHEMA", None):
            reload(summary)
        ui = import_module("oracle_contract_ui")
        # A warm Python process may still hold functions imported by name.
        if (not getattr(ui, "REFERENCE_CONTINUITY", None)
                or getattr(ui, "benchmark_chart", None) is not chart.benchmark_chart):
            reload(ui)

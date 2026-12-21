"""Load the fixed contract UI on a running Streamlit deployment."""

from importlib import import_module, reload
from threading import Lock

_contract_ui_lock = Lock()


def refresh_contract_ui():
    """Replace the pre-fix UI module without clearing state or stopping feeds."""
    with _contract_ui_lock:
        module = import_module("oracle_contract_ui")
        # Streamlit Cloud can pull new source without replacing objects already
        # imported by the server. This helper first ships with the fixed UI.
        if not callable(getattr(module, "terminal_reference_ticks", None)):
            reload(module)

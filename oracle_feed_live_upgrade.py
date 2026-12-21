"""Apply the reference recovery fix without discarding warm Streamlit state."""
from importlib import import_module, reload
from threading import Lock

_lock = Lock()


def enable_ordered_reference_recovery():
    with _lock:
        reference = import_module("oracle_reference")
        watchdog = import_module("atlas_feed_watchdog")
        if (getattr(reference, "ORDERED_REFERENCE_RECOVERY", 0) == 1
                and getattr(watchdog, "ORDERED_REFERENCE_RECOVERY", 0) == 1):
            return
        old_reference = reference.ReferenceSubscriptions
        old_watchdog = watchdog.ReferenceWatchdog
        if getattr(reference, "ORDERED_REFERENCE_RECOVERY", 0) != 1:
            reload(reference)
        if getattr(watchdog, "ORDERED_REFERENCE_RECOVERY", 0) != 1:
            reload(watchdog)
        # Cached workers retain these original classes and their state. The
        # revised methods initialize retirement state lazily if necessary.
        for name in ("reset", "apply", "diagnostics"):
            setattr(old_reference, name, getattr(reference.ReferenceSubscriptions, name))
        old_watchdog.poll = watchdog.ReferenceWatchdog.poll

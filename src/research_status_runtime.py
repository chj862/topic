from importlib import reload
from threading import Lock

from research import auto_analysis, pipeline
from src import analytics_ui

_RELOAD_LOCK = Lock()


def ensure_status_modules():
    # Streamlit may retain imported modules after refreshing the entry point.
    with _RELOAD_LOCK:
        for module, marker in ((auto_analysis, "STATUS_VERSION"),
                               (pipeline, "STATUS_PAYLOAD_SUPPORTED"),
                               (analytics_ui, "APP_STATUS_MESSAGES")):
            if not hasattr(module, marker):
                reload(module)

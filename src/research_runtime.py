from importlib import reload
from pathlib import Path
from threading import Lock

from src import research_store

_RELOAD_LOCK = Lock()


def ensure_research_interfaces():
    if callable(getattr(research_store, "refresh_after_event", None)):
        return
    with _RELOAD_LOCK:
        if callable(getattr(research_store, "refresh_after_event", None)):
            return
        expected = Path(__file__).with_name("research_store.py").resolve()
        origin = getattr(getattr(research_store, "__spec__", None), "origin", None)
        if origin is None or Path(origin).resolve() != expected:
            raise RuntimeError("Unexpected research module origin")
        reload(research_store)
        if not callable(getattr(research_store, "refresh_after_event", None)):
            raise RuntimeError("Research refresh interface unavailable")

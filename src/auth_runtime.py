"""Recover the authentication interface after an in-process Streamlit source update."""

from importlib import reload
from pathlib import Path
from threading import Lock

from src import db

_AUTH_LOCK = Lock()


def ensure_auth_interfaces():
    def ready():
        return callable(getattr(db, "register_user", None)) and callable(getattr(db, "login_user", None))

    if ready():
        return
    with _AUTH_LOCK:
        if ready():
            return
        expected = Path(__file__).with_name("db.py").resolve()
        origin = getattr(getattr(db, "__spec__", None), "origin", None)
        if origin is None or Path(origin).resolve() != expected:
            raise RuntimeError("Unexpected authentication module origin")
        reload(db)
        if not ready():
            raise RuntimeError("Authentication interfaces unavailable in deployed database module")

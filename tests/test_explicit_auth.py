import pytest

from src import auth_runtime, db


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("ENABLE_DYNAMIC_RESEARCH", "0")
    db.init_db()
    return db


def test_registration_login_and_password_hash(store):
    account = store.register_user("auth-a", "Original", "pass-alpha")
    assert "$" in account["password_hash"]
    assert "pass-alpha" not in account["password_hash"]
    assert store.login_user("auth-a", "pass-alpha")["student_id"] == "auth-a"
    with pytest.raises(ValueError, match="密码不正确"):
        store.login_user("auth-a", "pass-wrong")
    with pytest.raises(ValueError, match="尚未注册"):
        store.login_user("missing", "pass-alpha")
    assert store.get_user("missing") is None


def test_duplicate_preserves_account_and_private_records(store):
    store.register_user("auth-a", "Original", "pass-alpha")
    store.register_user("auth-b", "Other", "pass-bravo")
    aid = store.add_achievement("auth-a", "Private", "R001", "进行中",
                                business_answers=([], "Private note"))
    with pytest.raises(ValueError, match="已注册"):
        store.register_user("auth-a", "Replacement", "pass-bravo")
    assert store.login_user("auth-a", "pass-alpha")["display_name"] == "Original"
    with pytest.raises(ValueError, match="密码不正确"):
        store.login_user("auth-a", "pass-bravo")
    assert store.get_achievement("auth-b", aid) is None
    assert not store.achievement_answers("auth-b", aid)
    assert store.achievement_answers("auth-a", aid)["growth_note"] == "Private note"


def test_reloads_stale_database_module_before_authentication(store, monkeypatch):
    monkeypatch.delattr(store, "register_user")
    monkeypatch.delattr(store, "login_user")
    auth_runtime.ensure_auth_interfaces()
    store.register_user("fresh", "Recovered", "pass-fresh")
    assert store.login_user("fresh", "pass-fresh")["display_name"] == "Recovered"


def test_reloads_stale_research_event_hook(monkeypatch):
    from src import research_runtime, research_store

    monkeypatch.delattr(research_store, "refresh_after_event")
    research_runtime.ensure_research_interfaces()
    assert callable(research_store.refresh_after_event)

from concurrent.futures import ThreadPoolExecutor

from src import db, research_store, teacher_demo


def test_demo_cannot_use_production_or_research(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://should-never-be-used.invalid/demo")
    monkeypatch.setenv("ENABLE_DYNAMIC_RESEARCH", "1")

    def unexpected(url):
        raise AssertionError("demo reached PostgreSQL")

    monkeypatch.setattr(db, "_connect_postgres", unexpected)
    sandbox = teacher_demo.create()
    try:
        db.use_demo_database(sandbox.path)
        assert not research_store.enabled()
        assert db.get_user(teacher_demo.ACCOUNT)["display_name"] == teacher_demo.NAME
        assert len(db.list_achievements(teacher_demo.ACCOUNT)) == 3
        assert len(db.list_activities(teacher_demo.ACCOUNT)) == 2
        assert db.get_profile(teacher_demo.ACCOUNT)["weighted_average"] == 85
        with research_store.connect_app() as conn:
            assert conn.execute("SELECT count(*) FROM sqlite_master WHERE name LIKE 'research_%'").fetchone()[0] == 0
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(db.in_demo_database).result() is False
    finally:
        db.use_demo_database(None)
        sandbox.close()
    assert not sandbox.path.exists()


def test_demo_edits_restore_and_remain_isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "student.sqlite3"))
    monkeypatch.setenv("ENABLE_DYNAMIC_RESEARCH", "0")
    db.get_or_create_user("student", "学生", "test-password")
    student_item = db.add_achievement("student", "学生个人记录", "R001", "进行中")
    first, second = teacher_demo.create(), teacher_demo.create()
    try:
        db.use_demo_database(first.path)
        assert db.get_user("student") is None
        assert db.get_achievement("student", student_item) is None
        row = db.list_achievements(teacher_demo.ACCOUNT)[0]
        before = db.achievement_answers(teacher_demo.ACCOUNT, row["id"])
        assert before["rule_channels"] and before["growth_note"]
        assert db.update_achievement(teacher_demo.ACCOUNT, row["id"], title="演示临时修改",
                                     business_answers=([research_store.RULE_CHANNELS[1]], "修改后"))
        assert db.achievement_answers(teacher_demo.ACCOUNT, row["id"])["growth_note"] == "修改后"
        db.use_demo_database(second.path)
        assert db.get_achievement(teacher_demo.ACCOUNT, row["id"])["title"] == row["title"]
        assert db.achievement_answers(teacher_demo.ACCOUNT, row["id"]) == before
    finally:
        db.use_demo_database(None)
        first.close()
        second.close()
    assert db.get_achievement("student", student_item)["title"] == "学生个人记录"
    assert db.get_user(teacher_demo.ACCOUNT) is None

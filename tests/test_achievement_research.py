import json

import pytest

from research import pipeline
from research.auto_analysis import achievement_question_metrics
from src import db, research_store as store


def test_achievement_answers_require_consent_and_follow_record_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "research.db"))
    monkeypatch.setenv("ENABLE_DYNAMIC_RESEARCH", "1")
    db.init_db()
    with store.connect_app() as conn:
        store.setup(conn)
    for account in ("case-a", "case-b"):
        db.get_or_create_user(account, account, "test-password")
    answers = ([store.RULE_CHANNELS[0]], "通过测试项目练习了协作")
    before = db.add_achievement("case-a", "早期成果", "R001", "进行中", research_answers=answers)
    assert store.achievement_answers("case-a", before) is None

    store.grant("case-a")
    store.confirm("case-a", "core")
    store.grant("case-b")
    item = db.add_achievement("case-a", "测试成果", "R001", "进行中", research_answers=answers)
    assert store.achievement_answers("case-a", item)["growth_note"] == answers[1]
    assert store.achievement_answers("case-b", item) is None
    assert not db.update_achievement("case-b", item, research_answers=([], ""))
    with pytest.raises(ValueError, match="请取消"):
        db.update_achievement("case-a", item, title="不应提交",
                              research_answers=([store.RULE_CHANNELS[0], store.RULE_CHANNELS[-1]], ""))
    assert db.get_achievement("case-a", item)["title"] == "测试成果"
    db.update_achievement("case-a", item, title="更新名称")
    assert store.achievement_answers("case-a", item)["rule_channels"] == answers[0]

    with store.connect_app() as conn:
        assert pipeline.publish(conn) == "success"
        assert pipeline.publish(conn) == "unchanged"
        raw = store.query(conn, "SELECT payload FROM r.clean").fetchall()
        assert len(raw) == 1
        assert json.loads(raw[0]["payload"])["growth_reported"] is True
        assert answers[1] not in raw[0]["payload"]
        conn.commit()
    store.withdraw("case-a")
    with store.connect_app() as conn:
        assert store.query(conn, "SELECT COUNT(*) AS n FROM r.observations").fetchone()["n"] == 0


def test_achievement_metrics_count_people_and_suppress_small_cells():
    first, second = store.RULE_CHANNELS[:2]
    data = [{"participant": i, "rule_channels": [first, second], "growth_reported": True}
            for i in range(5)]
    data += [{"participant": 0, "rule_channels": [first], "growth_reported": True}]
    data += [{"participant": i} for i in range(5, 10)]
    metrics = achievement_question_metrics(data, 10)
    assert metrics[store.RULE_CHANNEL_METRIC] == {"n": 5, "values": {first: 5, second: 5}}
    assert metrics[store.GROWTH_NOTE_METRIC] == {"n": 10, "values": {"填写成长价值": 5}}
    assert store.GROWTH_NOTE_METRIC not in achievement_question_metrics(data, 11)
    data.append({"participant": 5, "rule_channels": [first], "growth_reported": True})
    assert achievement_question_metrics(data, 10) == {}


def test_filters_use_category_channel_and_original_quarter():
    from research.auto_analysis import achievement_breakdowns

    first, second = store.RULE_CHANNELS[:2]
    rows = [
        {"participant": i, "rule": "R001", "quarter": "2026-Q3",
         "rule_channels": [channel], "growth_reported": True}
        for i, channel in enumerate([first] * 5 + [second] * 5)
    ]
    result = achievement_breakdowns(rows + [rows[0]], 10)
    assert result["项目类型"]["科研成果类"][store.GROWTH_NOTE_METRIC]["n"] == 10
    assert result["信息渠道"][first][store.RULE_CHANNEL_METRIC] == {"n": 5, "values": {first: 5}}
    assert result["登记季度"]["2026-Q3"][store.GROWTH_NOTE_METRIC]["values"] == {"填写成长价值": 10}
    assert achievement_breakdowns(rows[:-1], 9) == {}


def test_answer_update_archive_restore_delete_and_demo(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "lifecycle.db"))
    monkeypatch.setenv("ENABLE_DYNAMIC_RESEARCH", "1")
    db.init_db()
    with store.connect_app() as conn:
        store.setup(conn)
    db.get_or_create_user("forms-member", "测试", "test-password")
    db.get_or_create_user("DEMO-forms", "演示", "test-password")
    with pytest.raises(ValueError, match="演示账号"):
        store.grant("DEMO-forms")
    with pytest.raises(ValueError, match="演示账号"):
        store.confirm("DEMO-forms", "core")
    assert db.add_achievement("DEMO-forms", "演示成果", "R001", "进行中",
                              research_answers=([store.RULE_CHANNELS[0]], "演示文本"))
    store.grant("forms-member")
    store.confirm("forms-member", "core")
    db.seed_demo_achievements("forms-member")
    for row in db.list_achievements("forms-member"):
        assert store.achievement_answers("forms-member", row["id"]) is None
    item = db.add_achievement("forms-member", "独立成果", "R001", "进行中",
                              research_answers=([store.RULE_CHANNELS[0]], "成长文本一"))
    revised = ([store.RULE_CHANNELS[1]], "成长文本二")
    assert db.update_achievement("forms-member", item, research_answers=revised)
    assert db.update_achievement("forms-member", item, research_answers=revised)
    with store.connect_app() as conn:
        assert store.query(conn, "SELECT count(*) AS n FROM r.observations").fetchone()["n"] == 2
    assert db.archive_achievements("forms-member", [item]) == 1
    assert db.restore_archived_achievements("forms-member") == 1
    assert store.achievement_answers("forms-member", item) == {
        "rule_channels": revised[0], "growth_note": revised[1]}
    assert db.delete_achievement("forms-member", item)
    assert store.achievement_answers("forms-member", item) == {}
    with store.connect_app() as conn:
        latest = store.query(conn, "SELECT payload FROM r.observations ORDER BY revision DESC LIMIT 1").fetchone()
        assert json.loads(latest["payload"]) == {"state": "deleted"}


def test_private_business_answers_without_any_research_tables(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "business.db"))
    monkeypatch.setenv("ENABLE_DYNAMIC_RESEARCH", "0")
    for account in ("business-a", "business-b"):
        db.get_or_create_user(account, account, "test-password")
    first, second = store.RULE_CHANNELS[:2]
    item = db.add_achievement("business-a", "测试", "R001", "进行中",
                              business_answers=([first], "私人原文"))
    assert db.achievement_answers("business-a", item) == {"rule_channels": [first], "growth_note": "私人原文"}
    assert db.achievement_answers("business-b", item) == {}
    assert not db.update_achievement("business-b", item, business_answers=([second], "越权"))
    monkeypatch.setenv("ENABLE_DYNAMIC_RESEARCH", "1")
    assert db.update_achievement("business-a", item, business_answers=([second], "更新后"))
    assert db.achievement_answers("business-a", item) == {"rule_channels": [second], "growth_note": "更新后"}
    assert db.archive_achievements("business-a", [item]) == 1
    assert db.achievement_answers("business-a", item) == {}
    assert db.restore_archived_achievements("business-a") == 1
    assert db.achievement_answers("business-a", item)["growth_note"] == "更新后"
    assert db.delete_achievement("business-a", item)
    with store.connect_app() as conn:
        assert conn.execute("SELECT COUNT(*) FROM achievement_answers").fetchone()[0] == 0


def test_business_answers_only_reach_research_when_explicitly_shared(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "shared.db"))
    monkeypatch.setenv("ENABLE_DYNAMIC_RESEARCH", "1")
    with store.connect_app() as conn:
        store.setup(conn)
    first, second = store.RULE_CHANNELS[:2]
    for account in ("member", "nonmember", "DEMO-forms-shared"):
        db.get_or_create_user(account, account, "test-password")
    store.grant("member")
    answers = ([first], "私人原文")
    item = db.add_achievement("member", "测试", "R001", "进行中", business_answers=answers)
    assert store.achievement_answers("member", item) == {}
    db.update_achievement("member", item, business_answers=answers, research_answers=answers)
    assert store.achievement_answers("member", item) == {}
    store.confirm("member", "core")
    db.update_achievement("member", item, business_answers=answers, research_answers=answers)
    assert store.achievement_answers("member", item)["growth_note"] == "私人原文"
    db.update_achievement("member", item, business_answers=([second], "不共享的更新"))
    assert db.achievement_answers("member", item)["growth_note"] == "不共享的更新"
    assert store.achievement_answers("member", item)["growth_note"] == "私人原文"
    store.withdraw("member")
    assert store.achievement_answers("member", item) is None
    assert db.achievement_answers("member", item)["growth_note"] == "不共享的更新"
    for account in ("nonmember", "DEMO-forms-shared"):
        other = db.add_achievement(account, "测试", "R001", "进行中",
                                   business_answers=answers, research_answers=answers)
        assert db.achievement_answers(account, other)["growth_note"] == "私人原文"
        assert store.achievement_answers(account, other) is None
    with store.connect_app() as conn:
        assert store.query(conn, "SELECT COUNT(*) AS n FROM r.observations").fetchone()["n"] == 0

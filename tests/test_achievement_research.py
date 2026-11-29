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

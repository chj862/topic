# -*- coding: utf-8 -*-
"""SQLite 存储层测试：登录、隔离、状态约束、隐私字段。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import db  # noqa: E402


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "test_app.db"))
    db.init_db()
    return db


def test_login_requires_password_and_verifies(store):
    user = store.get_or_create_user("20250001", "小明", "abcd")
    assert user["student_id"] == "20250001"

    with pytest.raises(ValueError):
        store.get_or_create_user("20250001", "小明", "wrong")
    assert store.get_or_create_user("20250001", "小明", "abcd")["display_name"] == "小明"
    with pytest.raises(ValueError):
        store.get_or_create_user("20250002", "小红", "")


def test_achievements_are_isolated_between_users(store):
    store.get_or_create_user("A", "甲", "passA")
    store.get_or_create_user("B", "乙", "passB")

    aid = store.add_achievement("A", "A 的论文", "R001", "已获得", True, "a.pdf")
    bid = store.add_achievement("B", "B 的竞赛", "R005", "已获得", True, "b.pdf")

    a_ids = [r["id"] for r in store.list_achievements("A")]
    b_ids = [r["id"] for r in store.list_achievements("B")]
    assert a_ids == [aid] and b_ids == [bid]

    # 猜 id 也不能读/改/删别人的数据
    assert store.get_achievement("B", aid) is None
    assert store.update_achievement("B", aid, title="被篡改") is False
    assert store.delete_achievement("B", aid) is False
    assert store.get_achievement("A", aid)["title"] == "A 的论文"


def test_profile_is_isolated(store):
    store.get_or_create_user("A", "甲", "passA")
    store.get_or_create_user("B", "乙", "passB")
    store.ensure_profile("A")
    store.ensure_profile("B")

    store.save_profile("A", {"academic_score": 88.0, "weighted_average": 88.0,
                             "is_current": 1})
    assert store.get_profile("A")["academic_score"] == 88.0
    assert store.get_profile("B")["academic_score"] is None


def test_in_progress_cannot_be_marked_verified(store):
    store.get_or_create_user("A", "甲", "passA")
    aid = store.add_achievement("A", "正在参赛", "R029", "进行中",
                                college_verified=True, materials="x.pdf")
    row = store.get_achievement("A", aid)
    assert row["status"] == "进行中"
    assert row["college_verified"] == 0, "进行中不得被视为已通过审核"

    store.update_achievement("A", aid, status="已获得", college_verified=False)
    assert store.get_achievement("A", aid)["college_verified"] == 0

    with pytest.raises(ValueError):
        store.add_achievement("A", "非法状态", "R001", "已完成")


def test_activities_are_isolated(store):
    store.get_or_create_user("A", "甲", "passA")
    store.get_or_create_user("B", "乙", "passB")
    act = store.add_activity("A", "德勤数字化", "会计专业类", "R005",
                             "2027-04-15", "未报名", "备注")
    assert len(store.list_activities("B")) == 0
    assert store.update_activity("B", act, name="篡改") is False
    assert store.delete_activity("B", act) is False
    assert store.list_activities("A")[0]["name"] == "德勤数字化"


def test_seed_activities_is_idempotent(store):
    store.get_or_create_user("A", "甲", "passA")
    first = store.seed_activities("A")
    assert first > 0
    assert store.seed_activities("A") == 0
    assert len(store.list_activities("A")) == first


def test_privacy_field_is_stored_but_only_owner_reads(store):
    store.get_or_create_user("A", "甲", "passA")
    store.get_or_create_user("B", "乙", "passB")
    aid = store.add_achievement("A", "论文", "R001", "已获得", True,
                                "期刊原件.pdf|检索报告.pdf")
    assert "期刊原件.pdf" in store.get_achievement("A", aid)["materials"]
    assert store.get_achievement("B", aid) is None

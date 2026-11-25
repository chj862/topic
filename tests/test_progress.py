# -*- coding: utf-8 -*-
"""进度汇总测试：状态过滤、计分、同类冲突、综合测评与用户隔离。

这里验证的是"页面看到的结果是否可信"，不重复测试 calculator 内部算法
（那部分由 test_calculator.py 覆盖）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import db  # noqa: E402
from src import progress as progress_mod  # noqa: E402
from src.calculator import load_rules  # noqa: E402


@pytest.fixture(scope="module")
def rules():
    return load_rules()


@pytest.fixture()
def users(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "progress.db"))
    db.init_db()
    db.get_or_create_user("A", "甲", "passA")
    db.get_or_create_user("B", "乙", "passB")
    db.ensure_profile("A")
    db.ensure_profile("B")
    return db


def test_in_progress_is_never_counted(users, rules):
    users.add_achievement("A", "正在参赛", "R094", "进行中", True, "证书.pdf")
    result = progress_mod.compute_progress("A", rules)

    assert result["bonus"].bonus_total == 0
    ids = [o.achievement.achievement_id for o in result["bonus"].outcomes]
    assert ids == [], "进行中的成果不应进入任何计分判断"
    assert len(result["in_progress"]) == 1


def test_only_verified_with_materials_counts(users, rules):
    users.add_achievement("A", "德勤国赛", "R005", "已获得", True, "证书.pdf")
    users.add_achievement("A", "C 刊论文", "R001", "已获得", True, "")      # 无材料
    users.add_achievement("A", "校级三好", "R090", "待审核", False, "证书.pdf")
    result = progress_mod.compute_progress("A", rules)

    assert result["bonus"].bonus_total == 8, "只有材料齐全且审核通过的成果计分"
    assert result["research_total"] == 8
    assert result["quality_total"] == 0
    pending_ids = {o.achievement.achievement_id for o in result["bonus"].pending}
    rows = {str(r["id"]): r for r in users.list_achievements("A")}
    for rid, row in rows.items():
        if row["rule_id"] in {"R001", "R090"}:
            assert rid in pending_ids, "缺材料/未审核的成果应进入待审核"


def test_same_category_keeps_highest_only(users, rules):
    users.clear_demo("A")
    users.add_achievement("A", "德勤国赛", "R005", "已获得", True, "证书.pdf")
    users.add_achievement("A", "智慧财经省赛", "R029", "已获得", True, "证书.pdf")
    result = progress_mod.compute_progress("A", rules)

    assert result["bonus"].bonus_total == 8
    assert len(result["bonus"].conflicts) == 1
    conflict = result["bonus"].conflicts[0]
    assert conflict.selected_rule_id == "R005"
    assert conflict.provisional is True
    assert [r for _, r, _ in conflict.dropped] == ["R029"]


def test_comprehensive_score_uses_calculator_formula(users, rules):
    users.clear_demo("A")
    users.save_profile("A", {"academic_score": 88.0, "weighted_average": 88.0})
    users.add_achievement("A", "德勤国赛", "R005", "已获得", True, "证书.pdf")
    result = progress_mod.compute_progress("A", rules)

    assert result["academic"] == 88.0
    assert result["comprehensive"] == pytest.approx(88 * 0.7 + 8 * 0.3, abs=0.01)
    assert result["comprehensive"] == 64.0


def test_users_do_not_see_each_other(users, rules):
    users.add_achievement("A", "A 的成果", "R005", "已获得", True, "a.pdf")
    a = progress_mod.compute_progress("A", rules)
    b = progress_mod.compute_progress("B", rules)

    assert a["bonus"].bonus_total == 8
    assert b["bonus"].bonus_total == 0
    assert b["rows"] == []


def test_eligibility_is_separate_from_bonus(users, rules):
    users.clear_demo("A")
    users.save_profile("A", {
        "academic_score": 88.0, "weighted_average": 88.0,
        "is_current": 1, "is_second": 0, "is_foreign": 0,
        "credits_complete": 1, "deferred_ok": 1, "exchange_done": 1,
        "cet4": 540, "foreign_valid": 1,
        "no_exam": 1, "no_academic": 1, "no_discipline": 1,
        "political": 1, "ideological": 1,
    })
    users.add_achievement("A", "德勤国赛", "R005", "已获得", True, "证书.pdf")
    result = progress_mod.compute_progress("A", rules)

    assert result["bonus"].bonus_total == 8
    assert result["eligibility"].status == "符合"

    # 加分不变的情况下，把成绩降到 75 以下，资格应变为"不符合"
    users.save_profile("A", {"academic_score": 70.0, "weighted_average": 70.0})
    after = progress_mod.compute_progress("A", rules)
    assert after["bonus"].bonus_total == 8
    assert after["eligibility"].status == "不符合"

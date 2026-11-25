# -*- coding: utf-8 -*-
"""src/calculator.py 的单元测试。

覆盖：规则读取、成果匹配、待审核判定、同类冲突、三类上限、
综合测评成绩公式、学业资格独立性、CSV/JSON 成果读取、演示案例。
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.calculator import (  # noqa: E402
    DEFAULT_RULES_CSV,
    GROUP_QUALITY,
    GROUP_RESEARCH,
    Achievement,
    AcademicProfile,
    Caps,
    Rule,
    apply_caps,
    calculate_bonus,
    comprehensive_score,
    evaluate_academic_eligibility,
    load_achievements,
    load_rules,
    match_achievements,
    resolve_conflicts,
    run_demo,
)


@pytest.fixture(scope="module")
def rules() -> list[Rule]:
    return load_rules(DEFAULT_RULES_CSV)


def verified(aid: str, rid: str, category: str, **kwargs) -> Achievement:
    defaults = dict(
        achievement_id=aid,
        rule_id=rid,
        category=category,
        evidence=("证明.pdf",),
        verified=True,
    )
    defaults.update(kwargs)
    return Achievement(**defaults)


# ---------------------------------------------------------------- 读取与匹配
def test_load_rules_from_processed_csv(rules) -> None:
    assert len(rules) == 112
    assert rules[0].rule_id == "R001"
    assert rules[0].score == 4
    assert all(r.source_page for r in rules), "每条规则都应保留来源页码"
    assert any(r.needs_review for r in rules), "应保留 needs_review 标记"


def test_match_by_rule_id(rules) -> None:
    outcomes = match_achievements([verified("A1", "R005", "学科竞赛类／会计专业类")], rules)
    assert outcomes[0].status == "matched"
    assert outcomes[0].rule.rule_id == "R005"
    assert outcomes[0].score == 8
    assert outcomes[0].matched_by == "rule_id"


def test_match_by_category_level_award(rules) -> None:
    ach = Achievement(
        "A1", category="个人荣誉称号", competition_level="省（部）级",
        award_level="—", evidence=("证书.pdf",), verified=True,
    )
    outcomes = match_achievements([ach], rules)
    assert outcomes[0].status == "matched"
    assert outcomes[0].rule.rule_id == "R088"
    assert outcomes[0].score == 15
    assert outcomes[0].matched_by == "类别/竞赛级别/获奖等级"


def test_ambiguous_match_is_pending(rules) -> None:
    # 科研成果类四档共用级别/等级「—」，未给 rule_id 或 project 时会命中多条
    ach = Achievement(
        "A1", category="科研成果类", competition_level="—", award_level="—",
        evidence=("证书.pdf",), verified=True,
    )
    outcomes = match_achievements([ach], rules)
    assert outcomes[0].status == "pending"
    assert "匹配到" in outcomes[0].reason


def test_no_match_is_pending(rules) -> None:
    ach = Achievement("A1", category="不存在类别", evidence=("证书.pdf",), verified=True)
    outcomes = match_achievements([ach], rules)
    assert outcomes[0].status == "pending"
    assert outcomes[0].rule is None


# ---------------------------------------------------------------- 待审核条件
@pytest.mark.parametrize(
    "factory, keyword",
    [
        (lambda: Achievement("A", rule_id="R072", evidence=("x",), verified=True), "needs_review"),
        (lambda: Achievement("A", rule_id="R091", evidence=("x",), verified=True), "未给出具体分值"),
        (lambda: Achievement("A", rule_id="R005", evidence=("x",), verified=False), "审核"),
        (lambda: Achievement("A", rule_id="R005", evidence=(), verified=True), "证明材料"),
        (lambda: Achievement("A", rule_id="R005", evidence=("x",), verified=True,
                             during_undergraduate=False), "本科学习期间"),
    ],
)
def test_pending_reasons(rules, factory, keyword) -> None:
    outcome = match_achievements([factory()], rules)[0]
    assert outcome.status == "pending", outcome.reason
    assert keyword in outcome.reason


def test_verified_achievement_with_evidence_is_scored(rules) -> None:
    outcome = match_achievements(
        [verified("A1", "R005", "学科竞赛类／会计专业类")], rules
    )[0]
    assert outcome.status == "matched"
    assert outcome.score == 8


# ---------------------------------------------------------------- 冲突处理
def test_conflict_picks_highest_provisionally(rules) -> None:
    outcomes = match_achievements(
        [
            verified("A1", "R001", "科研成果类"),   # 4 分
            verified("A2", "R003", "科研成果类"),   # 12 分
        ],
        rules,
    )
    result = resolve_conflicts(outcomes)
    assert len(result.selected) == 1
    assert result.selected[0].rule.rule_id == "R003"
    assert len(result.conflicts) == 1
    conflict = result.conflicts[0]
    assert conflict.category == "科研成果类"
    assert conflict.provisional is True
    assert conflict.dropped == [("A1", "R001", 4)]


def test_conflict_honors_college_selection(rules) -> None:
    outcomes = match_achievements(
        [
            verified("A1", "R005", "学科竞赛类／会计专业类"),  # 8 分
            verified("A2", "R032", "学科竞赛类／会计专业类", college_selected=True),  # 1 分
        ],
        rules,
    )
    result = resolve_conflicts(outcomes)
    assert result.selected[0].rule.rule_id == "R032"
    assert result.conflicts[0].provisional is False
    assert "学院" in result.conflicts[0].basis


def test_multiple_college_selections_need_manual_decision(rules) -> None:
    outcomes = match_achievements(
        [
            verified("A1", "R005", "学科竞赛类／会计专业类", college_selected=True),
            verified("A2", "R029", "学科竞赛类／会计专业类", college_selected=True),
        ],
        rules,
    )
    result = resolve_conflicts(outcomes)
    assert result.selected == []
    assert result.conflicts[0].selected_rule_id == ""
    assert "人工" in result.conflicts[0].reason


def test_different_categories_are_not_conflicts(rules) -> None:
    outcomes = match_achievements(
        [
            verified("A1", "R003", "科研成果类"),
            verified("A2", "R005", "学科竞赛类／会计专业类"),
        ],
        rules,
    )
    result = resolve_conflicts(outcomes)
    assert len(result.selected) == 2
    assert result.conflicts == []


# ---------------------------------------------------------------- 上限
def test_total_cap_100() -> None:
    raw_rules = [
        Rule("X1", GROUP_RESEARCH, "科研成果类", "p", "", "—", "—", 60, "", "", "", "", "4", "", False, ""),
        Rule("X2", GROUP_QUALITY, "体育类", "p", "", "—", "—", 40, "", "", "", "", "7", "", False, ""),
    ]
    caps = Caps(group={GROUP_RESEARCH: 60, GROUP_QUALITY: 40}, school={}, total=100,
                school_levels=frozenset())
    outcomes = match_achievements(
        [
            verified("A1", "X1", "科研成果类"),
            verified("A2", "X2", "体育类"),
        ],
        raw_rules,
    )
    _, _, _, total, _ = apply_caps(resolve_conflicts(outcomes).selected, caps)
    assert total == 100


def test_school_cap_research_9(rules) -> None:
    # 校/院级科研最多9分：天健杯1 + 光华创业3 + 四川校赛3 = 7，未超标
    achievements = [
        verified("A1", "R032", "学科竞赛类／会计专业类"),  # 院赛 1 分
        verified("A2", "R078", "学科竞赛类／创新创业类"),  # 校级 3 分
        verified("A3", "R030", "学科竞赛类／会计专业类"),  # 校赛 3 分
    ]
    bonus = calculate_bonus(achievements, rules)
    assert bonus.school_totals[GROUP_RESEARCH] <= 9


def test_school_cap_applies_when_exceeded() -> None:
    # 自造规则仅用于测试上限逻辑，不写入规则库
    school_rules = [
        Rule(f"S{i}", GROUP_RESEARCH, f"类别{i}", "p", "", "校级", "一等奖", 5,
             "", "", "", "", "x", "", False, "")
        for i in range(3)
    ]
    outcomes = match_achievements(
        [verified(f"A{i}", f"S{i}", f"类别{i}") for i in range(3)], school_rules
    )
    items, groups, school, total, notes = apply_caps(resolve_conflicts(outcomes).selected)
    # 细则写的是"加分总数应不超过 9 分"（对合计的约束），不是"整项作废"。
    # 5+5+5=15 → 计 5+4+0=9，最后一项只计入剩余额度。
    assert school[GROUP_RESEARCH] == 9
    assert groups[GROUP_RESEARCH] == 9
    assert total == 9
    assert any("校级/院级" in n for n in notes)
    assert sorted(it.applied_score for it in items) == [0, 4, 5]


def test_group_cap_truncates_instead_of_dropping_items() -> None:
    """科研 20+15+15+15+3=68：按细则应计 60，而不是丢掉整项只计 53。"""
    raw_rules = [
        Rule(f"P{i}", GROUP_RESEARCH, f"类别{i}", "p", "", "—", "—", score,
             "", "", "", "", "10", "", False, "")
        for i, score in enumerate([20, 15, 15, 15, 3])
    ]
    outcomes = match_achievements(
        [verified(f"A{i}", f"P{i}", f"类别{i}") for i in range(len(raw_rules))],
        raw_rules,
    )
    items, groups, _, total, notes = apply_caps(resolve_conflicts(outcomes).selected)
    assert groups[GROUP_RESEARCH] == 60
    assert total == 60
    assert any("只计入" in n for n in notes)
    assert sum(it.applied_score for it in items) == 60


def test_quality_cap_truncates_to_40() -> None:
    """素质 15+15+8+6+3=47：按细则应计 40。"""
    raw_rules = [
        Rule(f"Q{i}", GROUP_QUALITY, f"类别{i}", "p", "", "—", "—", score,
             "", "", "", "", "12", "", False, "")
        for i, score in enumerate([15, 15, 8, 6, 3])
    ]
    outcomes = match_achievements(
        [verified(f"A{i}", f"Q{i}", f"类别{i}") for i in range(len(raw_rules))],
        raw_rules,
    )
    items, groups, _, total, _ = apply_caps(resolve_conflicts(outcomes).selected)
    assert groups[GROUP_QUALITY] == 40
    assert total == 40
    assert sum(it.applied_score for it in items) == 40


def test_group_cap_quality_40(rules) -> None:
    outcomes = match_achievements(
        [
            verified("A1", "R088", "个人荣誉称号"),  # 15
            verified("A2", "R094", "体育类"),        # 3
            verified("A3", "R112", "劳动教育类"),    # 1
        ],
        rules,
    )
    _, groups, _, _, _ = apply_caps(resolve_conflicts(outcomes).selected)
    assert groups[GROUP_QUALITY] == 19 <= 40


# ---------------------------------------------------------------- 主函数
def test_calculate_bonus_full_flow(rules) -> None:
    bonus = calculate_bonus(
        [
            verified("A1", "R003", "科研成果类"),
            verified("A2", "R005", "学科竞赛类／会计专业类"),
            verified("A3", "R072", "学科竞赛类／创新创业类"),  # needs_review
            verified("A4", "R091", "大学生服兵役"),            # 无分值
        ],
        rules,
    )
    assert len(bonus.pending) == 2
    assert bonus.bonus_total == 20
    assert bonus.group_totals[GROUP_RESEARCH] == 20
    assert bonus.group_totals[GROUP_QUALITY] == 0
    assert bonus.school_totals == {GROUP_RESEARCH: 0, GROUP_QUALITY: 0}


def test_comprehensive_score_formula() -> None:
    assert comprehensive_score(86.5, 50) == 75.55
    assert comprehensive_score(100, 0) == 70.0
    assert comprehensive_score(75, 0) == 52.5
    assert comprehensive_score(90, 100) == 93.0


def test_eligibility_logic_does_not_touch_bonus() -> None:
    """资格检查必须是独立的纯函数：源码里不出现加分计算，结果也不受成果影响。"""
    import inspect

    source = inspect.getsource(evaluate_academic_eligibility)
    assert "bonus" not in source
    assert "calculate_bonus" not in source
    assert "Achievement" not in source

    profile = _passing_profile()
    before = evaluate_academic_eligibility(profile)
    after = evaluate_academic_eligibility(profile)
    assert before.status == after.status == "符合"
    assert [c.name for c in before.checks] == [c.name for c in after.checks]
    assert comprehensive_score(0, 100) == 30.0


# ---------------------------------------------------------------- 学业资格
def _passing_profile() -> AcademicProfile:
    return AcademicProfile(
        student_id="T001",
        is_current_undergraduate_graduate=True,
        is_second_bachelor=False,
        credits_complete=True,
        deferred_credits_available_before_recommendation=True,
        exchange_credits_converted=True,
        weighted_average_first_attempt=80,
        is_foreign_related_major=False,
        cet6=450,
        no_exam_misconduct=True,
        no_academic_misconduct=True,
        no_unresolved_discipline=True,
        political_review_passed=True,
        ideological_moral_passed=True,
    )


def test_eligibility_all_pass() -> None:
    result = evaluate_academic_eligibility(_passing_profile())
    assert result.status == "符合"
    assert all(c.passed is True for c in result.checks)


def test_eligibility_fails_even_with_high_score() -> None:
    """高综合测评成绩不得替代学业资格。"""
    profile = _passing_profile()
    profile.weighted_average_first_attempt = 60  # 低于75分
    result = evaluate_academic_eligibility(profile)
    assert result.status == "不符合"
    assert "不等同于推免资格" in result.disclaimer
    # 高分综合测评仍然可以算出，但资格为不符合
    assert comprehensive_score(100, 100) == 100.0


def test_eligibility_pending_when_missing_material() -> None:
    profile = _passing_profile()
    profile.cet6 = None
    result = evaluate_academic_eligibility(profile)
    assert result.status == "待审核"


def test_foreign_related_major_threshold() -> None:
    profile = _passing_profile()
    profile.is_foreign_related_major = True
    profile.cet6 = 450  # 涉外需 530
    # 其他外语成绩均低于涉外门槛，且材料齐全 → 明确不符合
    profile.ielts = 6.0        # 涉外需 6.5
    profile.toefl_pct = 60     # 涉外需 70%
    profile.gmat_pct = 60      # 涉外需 70%
    profile.gre_pct = 70       # 涉外需 85%
    profile.foreign_test_scores_valid = True
    assert evaluate_academic_eligibility(profile).status == "不符合"
    # 六级达到 530 → 满足涉外专业条件
    profile.cet6 = 540
    assert evaluate_academic_eligibility(profile).status == "符合"


def test_foreign_test_validity_is_checked() -> None:
    profile = _passing_profile()
    profile.ielts = 7.0
    profile.foreign_test_scores_valid = False  # 已过有效期
    result = evaluate_academic_eligibility(profile)
    assert result.status == "不符合"


# ---------------------------------------------------------------- 输入/演示
def test_load_achievements_csv_and_json(tmp_path: Path) -> None:
    ach = verified("A1", "R005", "学科竞赛类／会计专业类")
    csv_path = tmp_path / "a.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(ach.to_row().keys()))
        writer.writeheader()
        writer.writerow(ach.to_row())
    loaded_csv = load_achievements(csv_path)
    assert loaded_csv[0].achievement_id == "A1"
    assert loaded_csv[0].verified is True
    assert loaded_csv[0].evidence == ("证明.pdf",)

    json_path = tmp_path / "a.json"
    json_path.write_text(json.dumps({"achievements": [ach.to_row()]}), encoding="utf-8")
    loaded_json = load_achievements(json_path)
    assert loaded_json[0].rule_id == "R005"


def test_demo_case_writes_report(tmp_path: Path) -> None:
    report = tmp_path / "demo.md"
    achievements = tmp_path / "achievements.csv"
    result = run_demo(report, achievements)
    assert report.is_file() and achievements.is_file()
    text = report.read_text(encoding="utf-8")
    assert "综合测评成绩" in text
    assert "待审核" in text
    assert "同类冲突处理" in text
    assert result["bonus"]["综合能力加分"] == 50
    assert result["comprehensive_score"] == 75.55
    assert result["eligibility_status"] == "符合"

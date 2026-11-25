# -*- coding: utf-8 -*-
"""把数据库里的个人成果接到 calculator，供页面直接使用。

页面只调用 ``compute_progress(student_id)``，不重复实现任何计分逻辑：
  · 计分、同类取最高、上限、资格检查全部由 src/calculator.py 完成；
  · 本模块只做两件事：字段映射 + 状态过滤。
"""

from __future__ import annotations

from typing import Any, Sequence

from . import db
from .calculator import (
    GROUP_QUALITY,
    GROUP_RESEARCH,
    AcademicProfile,
    Achievement,
    BonusResult,
    calculate_bonus,
    comprehensive_score,
    evaluate_academic_eligibility,
)


def _tri(value: Any) -> bool | None:
    """SQLite 的 0/1/NULL → False/True/None（None 表示材料不足）。"""
    if value is None:
        return None
    return bool(value)


def _num(value: Any) -> float | None:
    return None if value is None else float(value)


def profile_from_row(row: dict[str, Any] | None) -> AcademicProfile:
    if not row:
        return AcademicProfile()
    academic = row.get("weighted_average")
    if academic is None:
        academic = row.get("academic_score")
    return AcademicProfile(
        student_id=str(row.get("student_id", "")),
        is_current_undergraduate_graduate=_tri(row.get("is_current")),
        is_second_bachelor=_tri(row.get("is_second")),
        credits_complete=_tri(row.get("credits_complete")),
        deferred_credits_available_before_recommendation=_tri(row.get("deferred_ok")),
        exchange_credits_converted=_tri(row.get("exchange_done")),
        weighted_average_first_attempt=_num(academic),
        is_foreign_related_major=_tri(row.get("is_foreign")),
        cet4=_num(row.get("cet4")),
        cet6=_num(row.get("cet6")),
        ielts=_num(row.get("ielts")),
        toefl_pct=_num(row.get("toefl_pct")),
        gmat_pct=_num(row.get("gmat_pct")),
        gre_pct=_num(row.get("gre_pct")),
        foreign_test_scores_valid=_tri(row.get("foreign_valid")),
        no_exam_misconduct=_tri(row.get("no_exam")),
        no_academic_misconduct=_tri(row.get("no_academic")),
        no_unresolved_discipline=_tri(row.get("no_discipline")),
        political_review_passed=_tri(row.get("political")),
        ideological_moral_passed=_tri(row.get("ideological")),
    )


def to_calc_achievements(rows: Sequence[dict[str, Any]]) -> list[Achievement]:
    """只把"可以参与计分判断"的成果送进 calculator。

    - ``进行中``：直接排除，不参与任何计分（硬性要求）；
    - ``待审核``：送入但 verified=False，calculator 会判为不计分；
    - ``已获得``：仅当学院审核通过且登记了材料才 verified=True，
      否则 calculator 同样判为待审核，避免"自己说拿到就算分"。
    """
    result: list[Achievement] = []
    for row in rows:
        status = row.get("status", "")
        if status == "进行中":
            continue

        materials = str(row.get("materials") or "").strip()
        evidence = tuple(
            part.strip()
            for part in materials.replace("|", "\n").splitlines()
            if part.strip()
        ) if status == "已获得" else ()

        verified = status == "已获得" and bool(row.get("college_verified"))
        result.append(Achievement(
            achievement_id=str(row.get("id", "")),
            rule_id=str(row.get("rule_id", "") or ""),
            evidence=evidence,
            verified=verified,
            during_undergraduate=True,
            note=str(row.get("note", "") or ""),
        ))
    return result


def achievement_feedback(bonus: BonusResult) -> dict[str, dict[str, Any]]:
    """按成果 id 汇总计算结论，用于列表展示（计入 / 不计入 + 原因）。"""
    feedback: dict[str, dict[str, Any]] = {}
    for item in bonus.items:
        rule = item.outcome.rule
        feedback[item.outcome.achievement.achievement_id] = {
            "counted": True,
            "applied": item.applied_score,
            "raw": item.raw_score,
            "rule_id": rule.rule_id if rule else "",
            "category": rule.category if rule else "",
            "reason": item.adjustment or "计入",
        }
    for outcome in bonus.pending:
        rule = outcome.rule
        feedback[outcome.achievement.achievement_id] = {
            "counted": False,
            "applied": 0,
            "raw": rule.score if rule and rule.score is not None else 0,
            "rule_id": rule.rule_id if rule else "",
            "category": rule.category if rule else "",
            "reason": outcome.reason or "待审核",
        }
    return feedback


def compute_progress(student_id: str, rules=None) -> dict[str, Any]:
    """一次算清楚首页需要的全部数字（不缓存，数据量很小）。"""
    rows = db.list_achievements(student_id)
    bonus = calculate_bonus(to_calc_achievements(rows), rules)
    profile = profile_from_row(db.get_profile(student_id))
    eligibility = evaluate_academic_eligibility(profile)

    academic = profile.weighted_average_first_attempt
    comprehensive = (comprehensive_score(academic, bonus.bonus_total)
                     if academic is not None else None)

    in_progress = [r for r in rows if r["status"] == "进行中"]
    return {
        "rows": rows,
        "bonus": bonus,
        "profile": profile,
        "eligibility": eligibility,
        "academic": academic,
        "comprehensive": comprehensive,
        "research_total": bonus.group_totals.get(GROUP_RESEARCH, 0),
        "quality_total": bonus.group_totals.get(GROUP_QUALITY, 0),
        "in_progress": in_progress,
        "feedback": achievement_feedback(bonus),
    }

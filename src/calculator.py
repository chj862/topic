# -*- coding: utf-8 -*-
"""推免加分计算模块（确定性计算，不替用户认定获奖资格）。

数据来源
--------
- 加分规则：``data/processed/rules.csv``（由 ``src/build_rules_db.py`` 从 PDF 生成）
- 用户成果：由调用方提供（CSV / JSON / Achievement 对象列表）

设计原则
--------
1. 只按规则表中真实存在的分值计分；标记 ``needs_review`` 或原文无分值的规则不计分。
2. 同一类别（细则二级类别）只能申请一项：默认暂取最高分作为**暂定项**，
   并生成冲突记录；若学院已指定采用项（``college_selected=True``），按学院结果计。
   本模块**不自行认定**哪一项最终有效，所有同类多项都需学院审核确认。
3. 未标记 ``verified``（学院审核鉴定/答辩通过）或无证明材料的成果一律待审核，不计分。
4. 校/院级上限、分项上限、总上限逐层生效，每一次扣减都留下说明。
5. 学业资格单独计算，综合测评成绩只用于排序，**不等同于推免资格**。

运行演示案例：:

    python src/calculator.py --demo
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RULES_CSV = ROOT / "data" / "processed" / "rules.csv"
DEFAULT_DEMO_ACHIEVEMENTS = ROOT / "data" / "processed" / "demo_achievements.csv"
DEFAULT_DEMO_REPORT = ROOT / "data" / "processed" / "demo_calculation.md"

GROUP_RESEARCH = "科研创新能力加分"
GROUP_QUALITY = "素质能力加分"
GROUP_CAP = {GROUP_RESEARCH: 60, GROUP_QUALITY: 40}
SCHOOL_CAP = {GROUP_RESEARCH: 9, GROUP_QUALITY: 6}
TOTAL_CAP = 100
SCHOOL_LEVELS = frozenset({"校级", "校赛", "院赛", "院级"})
WEIGHT_ACADEMIC = 0.70
WEIGHT_BONUS = 0.30

EMPTY_MARKERS = frozenset({"", "—", "-", "--", "无", "none", "null"})
LEADING_NUMBER = re.compile(r"^\s*\d+\s*[\.．、)）]\s*")


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def _norm(value: object) -> str:
    """归一化用于匹配的文本：NFKC、去空白、去开头编号。不改写原文，只用于比较。"""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).strip()
    text = LEADING_NUMBER.sub("", text)
    return re.sub(r"\s+", "", text)


def _is_empty(value: object) -> bool:
    return _norm(value).lower() in EMPTY_MARKERS


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    text = str(value).strip().lower()
    return text in {"1", "true", "yes", "y", "是", "已确认", "通过"}


def _parse_evidence(value: object) -> tuple[str, ...]:
    """CSV 中证明材料用 ``|`` 分隔；也接受 JSON 数组字符串。"""
    if isinstance(value, (list, tuple)):
        return tuple(str(v).strip() for v in value if str(v).strip())
    if value is None:
        return ()
    text = str(value).strip()
    if not text:
        return ()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return tuple(str(v).strip() for v in parsed if str(v).strip())
        except (ValueError, TypeError):
            pass
    return tuple(part.strip() for part in text.split("|") if part.strip())


# --------------------------------------------------------------------------- #
# 数据结构
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Rule:
    """规则库中的一条加分规则，字段与 rules.csv 一一对应。"""

    rule_id: str
    group: str
    category: str
    project: str
    competition_name: str
    competition_level: str
    award_level: str
    score: int | None
    score_detail: str
    applicable_conditions: str
    count_limit: str
    category_cap: str
    source_page: str
    source_text: str
    needs_review: bool
    review_reason: str

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> "Rule":
        raw_score = row.get("score", "")
        score = None if _is_empty(raw_score) else int(float(raw_score))
        return cls(
            rule_id=str(row.get("rule_id", "")).strip(),
            group=str(row.get("group", "")).strip(),
            category=str(row.get("category", "")).strip(),
            project=str(row.get("project", "")).strip(),
            competition_name=str(row.get("competition_name", "") or "").strip(),
            competition_level=str(row.get("competition_level", "") or "").strip(),
            award_level=str(row.get("award_level", "") or "").strip(),
            score=score,
            score_detail=str(row.get("score_detail", "") or "").strip(),
            applicable_conditions=str(row.get("applicable_conditions", "") or "").strip(),
            count_limit=str(row.get("count_limit", "") or "").strip(),
            category_cap=str(row.get("category_cap", "") or "").strip(),
            source_page=str(row.get("source_page", "")).strip(),
            source_text=str(row.get("source_text", "") or "").strip(),
            needs_review=_as_bool(row.get("needs_review", False)),
            review_reason=str(row.get("review_reason", "") or "").strip(),
        )

    @property
    def is_school_level(self) -> bool:
        return self.competition_level in SCHOOL_LEVELS


@dataclass
class Achievement:
    """用户已获得的一项成果。所有资格判断所需信息都必须由外部明确提供。"""

    achievement_id: str
    category: str = ""                 # 细则二级类别，如「学科竞赛类／会计专业类」
    project: str = ""                  # 可选：项目名称（科研成果类用它区分期刊档次）
    competition_name: str = ""         # 竞赛名称
    competition_level: str = ""        # 竞赛级别（全国赛/省赛/校赛/院赛/国家级…）
    award_level: str = ""              # 获奖等级
    rule_id: str = ""                  # 推荐：直接指定 rules.csv 中的规则编号
    evidence: tuple[str, ...] = ()     # 证明材料清单
    verified: bool = False             # 学院审核鉴定/答辩是否已通过
    college_selected: bool = False     # 学院是否已指定本项为该类采用项
    during_undergraduate: bool = True  # 是否在本科学习期间获得
    note: str = ""

    def to_row(self) -> dict[str, object]:
        data = asdict(self)
        data["evidence"] = "|".join(self.evidence)
        for key in ("verified", "college_selected", "during_undergraduate"):
            data[key] = "true" if data[key] else "false"
        return data


@dataclass
class MatchOutcome:
    """一条成果与规则的匹配结果。status 为 matched 或 pending。"""

    achievement: Achievement
    rule: Rule | None
    status: str
    reason: str = ""
    matched_by: str = ""

    @property
    def score(self) -> int:
        return self.rule.score if self.rule and self.rule.score is not None else 0


@dataclass
class Conflict:
    """同一类别多项成果的冲突记录。selected 为空表示必须由人工指定采用项。"""

    category: str
    selected_achievement_id: str
    selected_rule_id: str
    selected_score: int
    dropped: list[tuple[str, str, int]]
    basis: str
    provisional: bool
    reason: str


@dataclass
class ConflictResolution:
    selected: list[MatchOutcome]
    conflicts: list[Conflict]


@dataclass(frozen=True)
class Caps:
    group: dict[str, int] = field(default_factory=lambda: dict(GROUP_CAP))
    school: dict[str, int] = field(default_factory=lambda: dict(SCHOOL_CAP))
    total: int = TOTAL_CAP
    school_levels: frozenset[str] = SCHOOL_LEVELS


DEFAULT_CAPS = Caps()


@dataclass
class CappedItem:
    outcome: MatchOutcome
    raw_score: int
    applied_score: int
    adjustment: str = ""


@dataclass
class BonusResult:
    outcomes: list[MatchOutcome]
    pending: list[MatchOutcome]
    conflicts: list[Conflict]
    items: list[CappedItem]
    group_totals: dict[str, int]
    school_totals: dict[str, int]
    bonus_total: int
    notes: list[str]

    def summary(self) -> dict[str, object]:
        return {
            "成果总数": len(self.outcomes),
            "可计分成果数": len(self.items),
            "待审核成果数": len(self.pending),
            "同类冲突数": len(self.conflicts),
            "分项加分": dict(self.group_totals),
            "校/院级加分": dict(self.school_totals),
            "综合能力加分": self.bonus_total,
            "说明": list(self.notes),
        }


@dataclass
class EligibilityCheck:
    name: str
    passed: bool | None       # True 符合 / False 不符合 / None 材料不足
    detail: str
    source_page: str


@dataclass
class EligibilityResult:
    student_id: str
    checks: list[EligibilityCheck]
    status: str               # 符合 / 不符合 / 待审核
    disclaimer: str = (
        "学业资格由学院工作小组审核确定；综合测评成绩仅用于排序，不等同于推免资格。"
    )


# --------------------------------------------------------------------------- #
# 读取
# --------------------------------------------------------------------------- #
def load_rules(path: str | Path = DEFAULT_RULES_CSV) -> list[Rule]:
    """从 rules.csv 读取规则库。默认使用由 PDF 生成的 data/processed/rules.csv。"""
    csv_path = Path(path)
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        return [Rule.from_row(row) for row in csv.DictReader(f)]


def load_achievements(path: str | Path) -> list[Achievement]:
    """读取用户成果，支持 .csv 与 .json。"""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"成果文件不存在：{p}")

    if p.suffix.lower() == ".json":
        raw = json.loads(p.read_text(encoding="utf-8"))
        rows = raw.get("achievements", []) if isinstance(raw, dict) else raw
        result = []
        for row in rows:
            item = dict(row)
            item["evidence"] = _parse_evidence(item.get("evidence", ()))
            for key in ("verified", "college_selected", "during_undergraduate"):
                item[key] = _as_bool(item.get(key, False))
            result.append(Achievement(**item))
        return result

    with p.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return [
        Achievement(
            achievement_id=str(row.get("achievement_id", "")).strip(),
            category=str(row.get("category", "") or "").strip(),
            project=str(row.get("project", "") or "").strip(),
            competition_name=str(row.get("competition_name", "") or "").strip(),
            competition_level=str(row.get("competition_level", "") or "").strip(),
            award_level=str(row.get("award_level", "") or "").strip(),
            rule_id=str(row.get("rule_id", "") or "").strip(),
            evidence=_parse_evidence(row.get("evidence", "")),
            verified=_as_bool(row.get("verified", False)),
            college_selected=_as_bool(row.get("college_selected", False)),
            during_undergraduate=_as_bool(row.get("during_undergraduate", True)),
            note=str(row.get("note", "") or "").strip(),
        )
        for row in rows
    ]


# --------------------------------------------------------------------------- #
# 匹配与待审核判定
# --------------------------------------------------------------------------- #
def _rule_matches(rule: Rule, ach: Achievement) -> bool:
    if ach.rule_id:
        return rule.rule_id == ach.rule_id.strip()
    if _norm(ach.category) != _norm(rule.category):
        return False
    if _norm(ach.competition_level) != _norm(rule.competition_level):
        return False
    if _norm(ach.award_level) != _norm(rule.award_level):
        return False
    if not _is_empty(ach.competition_name):
        if _norm(ach.competition_name) != _norm(rule.competition_name):
            return False
    if not _is_empty(ach.project):
        a, r = _norm(ach.project), _norm(rule.project)
        if a not in r and r not in a:
            return False
    return True


def match_achievements(
    achievements: Sequence[Achievement], rules: Sequence[Rule]
) -> list[MatchOutcome]:
    """把成果匹配到规则，并把规则不明、材料不足、未经审核的条目标记待审核。"""
    outcomes: list[MatchOutcome] = []

    for ach in achievements:
        if ach.rule_id:
            candidates = [r for r in rules if r.rule_id == ach.rule_id.strip()]
            matched_by = "rule_id"
        else:
            candidates = [r for r in rules if _rule_matches(r, ach)]
            matched_by = "类别/竞赛级别/获奖等级"

        if not candidates:
            outcomes.append(
                MatchOutcome(
                    ach, None, "pending",
                    "无法唯一匹配规则：请检查类别、竞赛名称、竞赛级别、获奖等级，"
                    "或直接提供 rule_id；规则不明确时不计分。",
                    matched_by,
                )
            )
            continue
        if len(candidates) > 1:
            ids = ", ".join(r.rule_id for r in candidates[:6])
            outcomes.append(
                MatchOutcome(
                    ach, None, "pending",
                    f"匹配到 {len(candidates)} 条规则（{ids}），规则不明确，"
                    "需指定 rule_id 或由学院确认采用项；不计分。",
                    matched_by,
                )
            )
            continue

        rule = candidates[0]
        if rule.needs_review:
            reason = rule.review_reason or "原文跨页或表述不明确"
            outcomes.append(
                MatchOutcome(
                    ach, rule, "pending",
                    f"规则标记 needs_review：{reason}；不计分。", matched_by,
                )
            )
            continue
        if rule.score is None:
            outcomes.append(
                MatchOutcome(
                    ach, rule, "pending",
                    f"原文未给出分值（依据：{rule.source_text}），不得自行推断；不计分。",
                    matched_by,
                )
            )
            continue
        if not ach.during_undergraduate:
            outcomes.append(
                MatchOutcome(
                    ach, rule, "pending",
                    "细则要求加分必须在本科学习期间获得；该成果时间条件不符合，不计分。",
                    matched_by,
                )
            )
            continue
        if not ach.verified:
            outcomes.append(
                MatchOutcome(
                    ach, rule, "pending",
                    "尚未经学院工作小组审核鉴定/答辩通过，不得由本模块自行认定资格；不计分。",
                    matched_by,
                )
            )
            continue
        if not ach.evidence:
            outcomes.append(
                MatchOutcome(
                    ach, rule, "pending",
                    "证明材料不足（如期刊原件、获奖证书等），不计分。", matched_by,
                )
            )
            continue

        outcomes.append(MatchOutcome(ach, rule, "matched", "", matched_by))

    return outcomes


# --------------------------------------------------------------------------- #
# 规则冲突处理
# --------------------------------------------------------------------------- #
def resolve_conflicts(outcomes: Sequence[MatchOutcome]) -> ConflictResolution:
    """处理「同一类别只能申请一项」限制。

    - 学院已明确指定唯一采用项（``college_selected=True``）→ 按学院结果计分；
    - 否则暂按细则取该类别最高分，全部标记为**暂定**，并记录被取代项；
    - 若多项都被标记为学院指定 → 无法自动决定，该类暂不计分，转人工处理。
    """
    eligible = [o for o in outcomes if o.status == "matched"]
    by_category: dict[str, list[MatchOutcome]] = defaultdict(list)
    for item in eligible:
        by_category[item.rule.category].append(item)  # type: ignore[union-attr]

    selected: list[MatchOutcome] = []
    conflicts: list[Conflict] = []

    for category in sorted(by_category):
        items = by_category[category]
        if len(items) == 1:
            selected.append(items[0])
            continue

        designated = [o for o in items if o.achievement.college_selected]
        dropped = [
            (o.achievement.achievement_id, o.rule.rule_id, o.score)  # type: ignore[union-attr]
            for o in items
        ]

        if len(designated) > 1:
            ids = ", ".join(o.rule.rule_id for o in designated)  # type: ignore[union-attr]
            conflicts.append(
                Conflict(
                    category=category,
                    selected_achievement_id="",
                    selected_rule_id="",
                    selected_score=0,
                    dropped=dropped,
                    basis="人工处理",
                    provisional=False,
                    reason=f"多项被标记为学院指定（{ids}），无法自动确定唯一采用项，"
                           "本类别暂不计分，需人工确认。",
                )
            )
            continue

        if designated:
            winner = designated[0]
            basis = "学院审核指定（college_selected）"
            provisional = False
            reason = "按学院审核结果采用该项；同类别其他成果不再计分。"
        else:
            winner = max(items, key=lambda o: (o.score, o.achievement.achievement_id))
            basis = "细则同类仅一项，暂按最高分选取"
            provisional = True
            reason = ("同一类别只能申请一项；已暂取最高分作为计算依据，"
                      "最终采用哪一项须经学院审核确认。")

        selected.append(winner)
        conflicts.append(
            Conflict(
                category=category,
                selected_achievement_id=winner.achievement.achievement_id,
                selected_rule_id=winner.rule.rule_id,  # type: ignore[union-attr]
                selected_score=winner.score,
                dropped=[
                    d for d in dropped
                    if d[0] != winner.achievement.achievement_id
                ],
                basis=basis,
                provisional=provisional,
                reason=reason,
            )
        )

    return ConflictResolution(selected=selected, conflicts=conflicts)


# --------------------------------------------------------------------------- #
# 上限处理与总分
# --------------------------------------------------------------------------- #
def _cap_items(items: list[CappedItem], cap: int, scope: str,
               notes: list[str]) -> None:
    """把一组条目的合计压到 cap：先扣满额项，最后一项按剩余额度部分计入。

    细则写的是"最高加分为 X 分"（对合计的约束），不是"整项作废"。
    因此 20+15+15+15+3=68 应计 60 分，而不是丢掉一个 15 分的成果只计 53 分。
    部分计入时会在 adjustment 里写清"原 N 分，只计入 M 分"。
    """
    total = sum(it.applied_score for it in items)
    if total <= cap:
        return

    remaining = cap
    for it in sorted(items, key=lambda x: (-x.applied_score,
                                           x.outcome.rule.rule_id)):  # type: ignore[union-attr]
        applied = it.applied_score
        if applied <= 0:
            continue
        if applied <= remaining:
            remaining -= applied
            continue
        rule_id = it.outcome.rule.rule_id  # type: ignore[union-attr]
        if remaining > 0:
            notes.append(
                f"{scope}上限 {cap} 分：{rule_id} 原 {applied} 分，"
                f"只计入 {remaining} 分，超出部分不计。"
            )
            it.applied_score = remaining
            it.adjustment = f"{scope}上限截断（计入 {remaining} 分）"
            remaining = 0
        else:
            notes.append(
                f"{scope}上限 {cap} 分：{rule_id}（{applied} 分）超出额度，不计入。"
            )
            it.applied_score = 0
            it.adjustment = f"超出{scope}上限"
    notes.append(f"{scope}合计 {total} 分，按上限 {cap} 分计。")


def apply_caps(
    selected: Sequence[MatchOutcome], caps: Caps = DEFAULT_CAPS
) -> tuple[list[CappedItem], dict[str, int], dict[str, int], int, list[str]]:
    """依次应用校/院级上限、分项上限、总上限。返回逐项生效分值与汇总。"""
    items = [CappedItem(o, o.score, o.score) for o in selected]
    notes: list[str] = []

    # ① 校级/院级奖励上限
    for group, cap in caps.school.items():
        school = [it for it in items if it.outcome.rule.group == group  # type: ignore[union-attr]
                  and it.outcome.rule.competition_level in caps.school_levels]  # type: ignore[union-attr]
        _cap_items(school, cap, f"{group}中校级/院级奖励", notes)

    # ② 分项上限
    group_totals: dict[str, int] = {}
    for group, cap in caps.group.items():
        sub = [it for it in items if it.outcome.rule.group == group]  # type: ignore[union-attr]
        _cap_items(sub, cap, group, notes)
        group_totals[group] = sum(it.applied_score for it in sub)

    # ③ 综合加总上限（默认 100，与 60+40 相同；自定义 caps 时才可能触发）
    if sum(group_totals.values()) > caps.total:
        _cap_items(items, caps.total, "综合能力加分", notes)
        for group in caps.group:
            group_totals[group] = sum(
                it.applied_score for it in items
                if it.outcome.rule.group == group)  # type: ignore[union-attr]

    total = sum(group_totals.values())
    school_totals = {
        group: sum(
            it.applied_score for it in items
            if it.outcome.rule.group == group  # type: ignore[union-attr]
            and it.outcome.rule.competition_level in caps.school_levels  # type: ignore[union-attr]
        )
        for group in caps.school
    }
    return items, group_totals, school_totals, total, notes


def calculate_bonus(
    achievements: Sequence[Achievement],
    rules: Sequence[Rule] | None = None,
    *,
    rules_path: str | Path = DEFAULT_RULES_CSV,
    caps: Caps = DEFAULT_CAPS,
) -> BonusResult:
    """加分计算主函数：匹配 → 待审核判定 → 同类冲突 → 上限 → 汇总。"""
    if rules is None:
        rules = load_rules(rules_path)

    outcomes = match_achievements(achievements, rules)
    resolution = resolve_conflicts(outcomes)
    items, group_totals, school_totals, bonus, notes = apply_caps(resolution.selected, caps)

    return BonusResult(
        outcomes=outcomes,
        pending=[o for o in outcomes if o.status == "pending"],
        conflicts=resolution.conflicts,
        items=items,
        group_totals=group_totals,
        school_totals=school_totals,
        bonus_total=bonus,
        notes=notes,
    )


def comprehensive_score(academic_score: float, bonus_total: float) -> float:
    """综合测评成绩 = 学业成绩 × 70% + 综合能力加分 × 30%。"""
    return round(academic_score * WEIGHT_ACADEMIC + bonus_total * WEIGHT_BONUS, 2)


# --------------------------------------------------------------------------- #
# 学业资格（与综合测评成绩严格分离）
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class QualificationPolicy:
    policy_id: str
    cohort: str
    minimum_weighted_average: int
    source: str

    @property
    def grade_requirement(self) -> str:
        return f"前三年加权平均分（第一次总评成绩）≥{self.minimum_weighted_average}"


CURRENT_QUALIFICATION_POLICY = QualificationPolicy(
    policy_id="KJ-2025-PROJECT",
    cohort="会计学院 2025 级",
    minimum_weighted_average=75,
    source="学院内部口径（由项目方转达）",
)


@dataclass
class AcademicProfile:
    """学业资格条件输入。None 表示材料不足，不能视为通过。"""

    student_id: str = ""
    is_current_undergraduate_graduate: bool | None = None
    is_second_bachelor: bool | None = None
    credits_complete: bool | None = None
    deferred_credits_available_before_recommendation: bool | None = None
    exchange_credits_converted: bool | None = None
    weighted_average_first_attempt: float | None = None
    is_foreign_related_major: bool | None = None
    cet4: int | None = None
    cet6: int | None = None
    ielts: float | None = None
    toefl_pct: float | None = None
    gmat_pct: float | None = None
    gre_pct: float | None = None
    foreign_test_scores_valid: bool | None = None
    no_exam_misconduct: bool | None = None
    no_academic_misconduct: bool | None = None
    no_unresolved_discipline: bool | None = None
    political_review_passed: bool | None = None
    ideological_moral_passed: bool | None = None


def _check(
    profile: AcademicProfile,
    name: str,
    value: bool | None,
    detail: str,
    page: str,
) -> EligibilityCheck:
    return EligibilityCheck(name, value, detail, page)


def _language_check(profile: AcademicProfile) -> EligibilityCheck:
    if profile.is_foreign_related_major is None:
        return EligibilityCheck("外语条件", None, "未提供是否涉外专业信息", "2-3")

    if profile.is_foreign_related_major:
        thresholds = [
            ("大学英语六级", profile.cet6, 530),
            ("雅思IELTS", profile.ielts, 6.5),
            ("托福TOFEL（满分百分比）", profile.toefl_pct, 70),
            ("GMAT（满分百分比）", profile.gmat_pct, 70),
            ("GRE（满分百分比）", profile.gre_pct, 85),
        ]
        required = "六级≥530 / 雅思≥6.5 / 托福、GMAT≥70% / GRE≥85%（涉外专业）"
    else:
        thresholds = [
            ("大学英语四级", profile.cet4, 530),
            ("大学英语六级", profile.cet6, 430),
            ("雅思IELTS", profile.ielts, 6.0),
            ("托福TOFEL（满分百分比）", profile.toefl_pct, 65),
            ("GMAT（满分百分比）", profile.gmat_pct, 65),
            ("GRE（满分百分比）", profile.gre_pct, 80),
        ]
        required = "四级≥530 / 六级≥430 / 雅思≥6.0 / 托福、GMAT≥65% / GRE≥80%（非涉外专业）"

    passed_items = [(name, value) for name, value, threshold in thresholds
                    if value is not None and value >= threshold]
    if not passed_items:
        missing = any(value is None for _, value, _ in thresholds)
        return EligibilityCheck(
            "外语条件", None if missing else False,
            "未满足任一条件；需满足：" + required, "2-3",
        )

    # 雅思/托福/GMAT/GRE 须在成绩单标注的有效期内
    external = {"雅思IELTS", "托福TOFEL（满分百分比）",
                "GMAT（满分百分比）", "GRE（满分百分比）"}
    used_external = [name for name, _ in passed_items if name in external]
    if used_external:
        if profile.foreign_test_scores_valid is None:
            return EligibilityCheck("外语条件", None, "所用作外语成绩的有效期未提供", "3")
        if not profile.foreign_test_scores_valid:
            return EligibilityCheck("外语条件", False, "雅思/托福/GMAT/GRE 成绩已过有效期", "3")

    return EligibilityCheck(
        "外语条件", True,
        "满足：" + "、".join(name for name, _ in passed_items) + "；" + required, "2-3",
    )


def evaluate_academic_eligibility(
    profile: AcademicProfile,
    policy: QualificationPolicy = CURRENT_QUALIFICATION_POLICY,
) -> EligibilityResult:
    """单独计算学业资格条件；**不使用综合测评成绩**，也不替代学院审核。"""
    avg = profile.weighted_average_first_attempt
    checks = [
        _check(profile, "应届本科毕业生（不含第二学士学位）",
               None if profile.is_current_undergraduate_graduate is None else
               (profile.is_current_undergraduate_graduate and not profile.is_second_bachelor),
               "细则第三条（二）", "1"),
        _check(profile, "前三年必修与限选学分全部修完",
               profile.credits_complete, "细则第三条（五）1；未修完则不具备基本资格", "2"),
        _check(profile, "缓考课程在推免工作开始前取得学分",
               profile.deferred_credits_available_before_recommendation,
               "细则第三条（五）1；缓考未取得学分则不具备资格", "2"),
        _check(profile, "外出交流生完成学分认定及成绩转换",
               profile.exchange_credits_converted, "细则第五条（二）", "4"),
        _check(profile, policy.grade_requirement,
               None if avg is None else avg >= policy.minimum_weighted_average,
               policy.source + "；当前值：" + ("未提供" if avg is None else str(avg)), "2"),
        _language_check(profile),
        _check(profile, "无考试作弊记录", profile.no_exam_misconduct, "细则第三条（三）", "2"),
        _check(profile, "无学术不端行为记录", profile.no_academic_misconduct, "细则第三条（三）", "2"),
        _check(profile, "无未解除的纪律处分", profile.no_unresolved_discipline, "细则第三条（三）", "2"),
        _check(profile, "政审合格", profile.political_review_passed, "细则第三条（三）", "2"),
        _check(profile, "思想品德考核合格", profile.ideological_moral_passed,
               "细则第四条（三）；思想品德考核不合格不予推荐录取", "3"),
    ]

    if any(c.passed is False for c in checks):
        status = "不符合"
    elif any(c.passed is None for c in checks):
        status = "待审核"
    else:
        status = "符合"

    return EligibilityResult(
        student_id=profile.student_id, checks=checks, status=status,
        disclaimer=("学业资格由学院工作小组审核确定；综合测评成绩仅用于排序，"
                    "不等同于推免资格。"),
    )


# --------------------------------------------------------------------------- #
# 演示案例
# --------------------------------------------------------------------------- #
DEMO_PROFILE = AcademicProfile(
    student_id="20250001",
    is_current_undergraduate_graduate=True,
    is_second_bachelor=False,
    credits_complete=True,
    deferred_credits_available_before_recommendation=True,
    exchange_credits_converted=True,
    weighted_average_first_attempt=86.5,
    is_foreign_related_major=False,
    cet6=492,
    no_exam_misconduct=True,
    no_academic_misconduct=True,
    no_unresolved_discipline=True,
    political_review_passed=True,
    ideological_moral_passed=True,
)

# 学术成绩（满分100），按细则第五条（二）口径计算
DEMO_ACADEMIC_SCORE = 86.5

DEMO_ACHIEVEMENTS: list[Achievement] = [
    # 科研成果类：两项同类成果 → 暂取最高分，需学院确认
    Achievement("A001", rule_id="R001", category="科研成果类",
                evidence=("C级期刊原件.pdf",), verified=True),
    Achievement("A002", rule_id="R003", category="科研成果类",
                evidence=("A级期刊原件.pdf", "复印件.pdf"), verified=True),
    # 会计专业类：学院指定采用院赛一等奖（1分），全国赛8分不再计
    Achievement("A003", rule_id="R005", category="学科竞赛类／会计专业类",
                evidence=("德勤税务挑战赛获奖证书.pdf",), verified=True),
    Achievement("A004", rule_id="R032", category="学科竞赛类／会计专业类",
                evidence=("天健杯获奖证书.pdf",), verified=True, college_selected=True),
    # 数学类：国家级15分
    Achievement("A005", rule_id="R045", category="学科竞赛类／数学类",
                evidence=("数学建模国赛证书.pdf",), verified=True),
    # 创新创业类：规则跨页待复核；校级光华创业大赛可计
    Achievement("A006", rule_id="R072", category="学科竞赛类／创新创业类",
                evidence=("互联网+国赛证书.pdf",), verified=True),
    Achievement("A007", rule_id="R078", category="学科竞赛类／创新创业类",
                evidence=("光华创业大赛证书.pdf",), verified=True),
    # 个人荣誉称号：省级15分与校级3分同类，暂取15分
    Achievement("A008", rule_id="R088", category="个人荣誉称号",
                evidence=("省级三好学生证书.pdf",), verified=True),
    Achievement("A009", rule_id="R090", category="个人荣誉称号",
                evidence=("校级优秀学生干部证书.pdf",), verified=True),
    # 体育类：两项同类，暂取最高分
    Achievement("A010", rule_id="R094", category="体育类",
                evidence=("光华杯篮球冠军证书.pdf",), verified=True),
    Achievement("A011", rule_id="R094", category="体育类",
                evidence=("秋季运动会田径冠军证书.pdf",), verified=True),
    # 劳动教育类：校级1分
    Achievement("A012", rule_id="R112", category="劳动教育类",
                evidence=("寝室之星证书.pdf",), verified=True),
    # 待审核：无证明材料
    Achievement("A013", rule_id="R048", category="学科竞赛类／数学类",
                evidence=(), verified=True),
    # 待审核：未经学院审核鉴定
    Achievement("A014", rule_id="R029", category="学科竞赛类／会计专业类",
                evidence=("省赛证书.pdf",), verified=False),
    # 待审核：原文无分值
    Achievement("A015", rule_id="R091", category="大学生服兵役",
                evidence=("退役证明.pdf",), verified=True),
    # 待审核：无法匹配规则
    Achievement("A016", category="未列项目", competition_name="某校级征文比赛",
                competition_level="校级", award_level="一等奖",
                evidence=("证书.pdf",), verified=True),
]


def _format_demo_report(
    bonus: BonusResult,
    eligibility: EligibilityResult,
    academic_score: float,
    comprehensive: float,
) -> str:
    lines = [
        "# 模拟用户加分计算案例",
        "",
        f"- 学号：{eligibility.student_id}",
        f"- 学业成绩：{academic_score} 分",
        f"- 规则来源：`data/processed/rules.csv`（第10—12页表格已逐格核对）",
        "",
        "## 一、加分计算明细",
        "",
        "| 成果ID | 规则ID | 类别 | 级别 | 等级 | 原分值 | 生效分值 | 处理说明 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for it in sorted(bonus.items, key=lambda x: (x.outcome.rule.group, x.outcome.rule.rule_id)):  # type: ignore[union-attr]
        r = it.outcome.rule
        assert r is not None
        lines.append(
            f"| {it.outcome.achievement.achievement_id} | {r.rule_id} | {r.category} | "
            f"{r.competition_level} | {r.award_level} | {it.raw_score} | {it.applied_score} | "
            f"{it.adjustment or '计入'} |"
        )

    lines += ["", "### 待审核（不计分）", "",
              "| 成果ID | 规则ID | 原因 |", "| --- | --- | --- |"]
    for o in bonus.pending:
        lines.append(
            f"| {o.achievement.achievement_id} | "
            f"{o.rule.rule_id if o.rule else '未匹配'} | {o.reason} |"
        )

    lines += ["", "### 同类冲突处理", "",
              "| 类别 | 暂定采用 | 分值 | 被取代项 | 依据 | 是否暂定 | 说明 |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for c in bonus.conflicts:
        dropped = ", ".join(f"{a}/{r}({s})" for a, r, s in c.dropped) or "无"
        lines.append(
            f"| {c.category} | {c.selected_rule_id or '人工指定'} | {c.selected_score} | "
            f"{dropped} | {c.basis} | {'是' if c.provisional else '否'} | {c.reason} |"
        )

    lines += [
        "",
        "## 二、上限与合计",
        "",
        f"- 科研创新能力加分：{bonus.group_totals.get(GROUP_RESEARCH, 0)} / 60",
        f"- 素质能力加分：{bonus.group_totals.get(GROUP_QUALITY, 0)} / 40",
        f"- 校/院级奖励：科研 {bonus.school_totals.get(GROUP_RESEARCH, 0)} / 9；"
        f"素质 {bonus.school_totals.get(GROUP_QUALITY, 0)} / 6",
        f"- **综合能力加分合计：{bonus.bonus_total} / 100**",
        "",
        "## 三、综合测评成绩",
        "",
        f"综合测评成绩 = {academic_score} × 70% + {bonus.bonus_total} × 30% = **{comprehensive}**",
        "",
        "## 四、学业资格（单独计算，不等同于推免资格）",
        "",
        f"资格结论：**{eligibility.status}**",
        "",
        "| 条件 | 结论 | 依据 |", "| --- | --- | --- |",
    ]
    for c in eligibility.checks:
        mark = "符合" if c.passed is True else ("不符合" if c.passed is False else "待审核")
        lines.append(f"| {c.name} | {mark} | 第{c.source_page}页 {c.detail} |")

    lines += [
        "",
        f"> {eligibility.disclaimer}",
        "",
        "## 五、说明",
        "",
        "1. 本案例中所有计分成果均需学院审核鉴定/答辩通过，本模块仅按输入数据计算。",
        "2. 同一类别多项成果取最高分为**暂定**处理，最终采用项以学院审核结果为准。",
        "3. 标记 `needs_review` 的规则、原文无分值的规则、无证明材料的成果均不计分。",
        "4. 综合测评成绩只用于排名，不产生推免资格。",
        "",
    ]
    return "\n".join(lines)


def run_demo(
    output_path: str | Path = DEFAULT_DEMO_REPORT,
    achievements_path: str | Path = DEFAULT_DEMO_ACHIEVEMENTS,
) -> dict[str, object]:
    """运行完整模拟案例，写出可读报告并返回结构化结果。"""
    achievements_path = Path(achievements_path)
    if not achievements_path.is_file():
        with achievements_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(DEMO_ACHIEVEMENTS[0].to_row().keys()))
            writer.writeheader()
            for ach in DEMO_ACHIEVEMENTS:
                writer.writerow(ach.to_row())
    achievements = load_achievements(achievements_path)

    bonus = calculate_bonus(achievements)
    eligibility = evaluate_academic_eligibility(DEMO_PROFILE)
    comprehensive = comprehensive_score(DEMO_ACADEMIC_SCORE, bonus.bonus_total)

    report = _format_demo_report(bonus, eligibility, DEMO_ACADEMIC_SCORE, comprehensive)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")

    return {
        "bonus": bonus.summary(),
        "comprehensive_score": comprehensive,
        "eligibility_status": eligibility.status,
        "report_path": str(out),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="推免加分计算模块")
    parser.add_argument("--demo", action="store_true", help="运行模拟用户完整案例")
    parser.add_argument("--achievements", help="用户成果 CSV/JSON 路径")
    parser.add_argument("--rules", default=str(DEFAULT_RULES_CSV), help="规则库 CSV 路径")
    parser.add_argument("--academic-score", type=float, help="学业成绩（演示用）")
    args = parser.parse_args()

    if args.demo or args.achievements is None:
        result = run_demo()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    achievements = load_achievements(args.achievements)
    bonus = calculate_bonus(achievements, rules_path=args.rules)
    print(json.dumps(bonus.summary(), ensure_ascii=False, indent=2))
    if args.academic_score is not None:
        print("综合测评成绩：", comprehensive_score(args.academic_score, bonus.bonus_total))


if __name__ == "__main__":
    main()

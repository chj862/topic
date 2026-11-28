"""只读查询现有政策索引、两套规则及研究项目族。"""
from __future__ import annotations

import csv
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRAFT_ID = "KJ-2025-DRAFT"
DRAFT_TITLE = "会计学院 2025 级推免细则修订草案"
DRAFT_FILE = "data/raw/推免细则.pdf"
LEGACY = "旧版 60 条"
PROCESSED = "新版 112 条"

POLICY_SCOPES = {
    "KJ-2025-PROJECT": ("会计学院", ("2025级",), "看板当前资格口径 · 生效日期待核实"),
    "KJ-2025-FINAL": ("会计学院", ("2025级",), "已发布 · 项目中的历史来源"),
    DRAFT_ID: ("会计学院", ("2025级",), "修订草案 · 未核实生效"),
    "KJ-2024-FINAL": ("会计学院", ("2024级",), "已发布 · 历史来源"),
    "KJ-2023-FINAL": ("会计学院", ("2023级",), "官方报名附件 · 历史来源"),
    "SWUFE-2024-49": ("校级", ("2021级", "2022级", "2023级", "2024级", "2025级", "2026级"), "校级文件 · 含过渡安排"),
}

# 只列已逐项核对的差异。页码为 PDF 物理页，描述为摘要。
OFFICIAL_CHANGES = (
    ("新增", "学科竞赛特等奖折算", "附表注释规定全国赛取前三等级，光华创业大赛单列特等奖折算。",
     "附表注释明确设特等奖时按一等奖、二等奖、三等奖顺次折算特、一、二等奖。", "11、12", "12"),
    ("删除", "会计学院学生工作突出贡献奖",
     "在个人荣誉条文和附表中明列。",
     "个人荣誉条文和附表均取消明列；单独认定结果需向学院核实。", "6、11", "6、11"),
    ("修改", "外语成绩取得时间与有效期", "各项外语成绩须在大学期间考试取得。",
     "大学英语等级考试须在大学期间取得；雅思、托福、GMAT 和 GRE 按成绩单有效期。", "3", "3"),
    ("修改", "学术期刊等级认定依据", "引用学校 2018 版学术期刊目录。",
     "改用学校 2025 年修订的教师教学科研社会服务成果认定办法。", "4", "4"),
    ("修改", "省赛及省（部）级最高奖项", "会计专业类相关赛事的省赛档，以及外语、数学类的省（部）级档列特／一等奖。",
     "上述附表档明确限最高奖项，括注特／一等奖；对应分值维持 2、6、6 分。", "10", "10"),
)

SOURCES = {
    "policies": "docs/policy_version_comparison.csv",
    LEGACY: "data/rules.csv",
    PROCESSED: "data/processed/rules.csv",
    "families": "research/data/templates/project_catalog.csv",
}


@lru_cache(maxsize=None)
def _read(path: str) -> tuple[dict[str, str], ...]:
    with (ROOT / path).open(encoding="utf-8-sig", newline="") as handle:
        return tuple(csv.DictReader(handle))


def _search(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def matches(query: str, *values: str) -> bool:
    searchable = _search(" ".join(values))
    return all(token in searchable for token in _search(query).split())


def find_policies(college: str = "", cohort: str = "", version: str = "",
                  query: str = "") -> list[dict]:
    results = []
    for row in _read(SOURCES["policies"]):
        scope, cohorts, status = POLICY_SCOPES[row["policy_id"]]
        if college and scope != college or cohort and cohort not in cohorts:
            continue
        if version and row["policy_id"] != version:
            continue
        if matches(query, *row.values(), scope, status):
            results.append({**row, "college": scope, "status": status})
    return results


def find_families(query: str = "") -> list[dict[str, str]]:
    return [dict(row) for row in _read(SOURCES["families"]) if matches(query, *row.values())]


def _ids(family: dict[str, str], edition: str) -> list[str]:
    column = "legacy_rule_ids" if edition == LEGACY else "processed_rule_ids"
    return family[column].split("|") if family[column] else []


def _legacy_cap(row: dict[str, str]) -> str:
    research = row["cat_l1"] == "科研创新"
    cap = "科研创新合计 60 分" if research else "素质能力合计 40 分"
    if row["level"] in {"校级", "院级", "校赛", "院赛"}:
        cap += f"；校院级奖励合计上限 {9 if research else 6} 分"
    return cap


def find_rules(edition: str, query: str = "", category: str = "",
               review_only: bool = False) -> list[dict[str, str]]:
    families_by_rule: dict[str, list[str]] = {}
    for family in find_families():
        for rule_id in _ids(family, edition):
            families_by_rule.setdefault(rule_id, []).extend(
                (family["canonical_name"], family["aliases"], family["project_id"])
            )
    results = []
    exact_id = _search(query).strip()
    for raw in _read(SOURCES[edition]):
        rid = raw["rule_id"]
        if re.fullmatch(r"r\d{2,3}", exact_id) and exact_id != rid.casefold():
            continue
        if edition == LEGACY:
            name, group, cat = raw["item"], raw["cat_l1"], raw["cat_l2"]
            level, award, score, pages = raw["level"], raw["award"], raw["points"], raw["page"]
            cap, excerpt, conditions = _legacy_cap(raw), "", raw["note"]
            pending = not score or "待核" in raw["note"] or "待复核" in raw["note"]
            status = "待复核／待认定 · 不计分" if pending else "旧版参考"
        else:
            name = raw["competition_name"] or raw["project"]
            group, cat = raw["group"], raw["category"]
            level, award, score, pages = (raw[k] for k in ("competition_level", "award_level", "score", "source_page"))
            cap, excerpt = raw["category_cap"], raw["source_text"]
            conditions = "；".join(raw[k] for k in ("applicable_conditions", "count_limit", "review_reason") if raw[k])
            pending = raw["needs_review"].lower() == "true" or not score
            status = "待复核／待认定 · 不计分" if pending else "草案编码 · 查阅参考"
        if (category and cat != category) or (review_only and not pending):
            continue
        if not matches(query, *raw.values(), *families_by_rule.get(rid, []), status):
            continue
        results.append({
            "rule_id": rid, "name": name, "group": group, "category": cat, "level": level,
            "award": award, "score": score, "score_detail": raw.get("score_detail", ""),
            "cap": cap, "status": status, "pages": pages, "excerpt": excerpt,
            "conditions": conditions, "source": raw.get("source", DRAFT_TITLE),
        })
    return results


def compare_family(project_id: str) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    family = next(row for row in find_families() if row["project_id"] == project_id)
    results = []
    for edition in (LEGACY, PROCESSED):
        by_id = {rule["rule_id"]: rule for rule in find_rules(edition)}
        results.append([by_id[rid] for rid in _ids(family, edition) if rid in by_id])
    return results[0], results[1]


def policy_changes(before: str, after: str) -> tuple:
    if (before, after) == ("KJ-2024-FINAL", "KJ-2025-FINAL"):
        return OFFICIAL_CHANGES
    if (before, after) == (DRAFT_ID, "KJ-2025-FINAL"):
        return (("修改", "学业加权成绩门槛", "草案原文为 75 分。",
                 "发布附件原文为 80 分；看板当前资格口径为 75 分。", "2", "2"),)
    if (before, after) == ("KJ-2025-FINAL", "KJ-2024-FINAL") or (before, after) == ("KJ-2025-FINAL", DRAFT_ID):
        reverse = {"新增": "删除", "删除": "新增", "修改": "修改"}
        return tuple((reverse[kind], title, new, old, new_page, old_page)
                     for kind, title, old, new, old_page, new_page in policy_changes(after, before))
    return ()


def policy_source_label(doc_id: str) -> str:
    return "会计学院 2025 级当前资格口径（学院内部口径由项目方转达）" if doc_id == "E02" else DRAFT_TITLE

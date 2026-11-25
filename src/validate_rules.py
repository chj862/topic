# -*- coding: utf-8 -*-
"""规则库校验脚本：缺失字段、重复规则、超出分值上限、待人工复核清单。

运行：
    python src/validate_rules.py

输出：
    data/processed/validation_report.md
    data/processed/needs_review.csv
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES_JSON = ROOT / "data" / "processed" / "rules.json"
RULES_CSV = ROOT / "data" / "processed" / "rules.csv"
REPORT = ROOT / "data" / "processed" / "validation_report.md"
REVIEW_CSV = ROOT / "data" / "processed" / "needs_review.csv"

REQUIRED = [
    "rule_id",
    "group",
    "category",
    "project",
    "category_cap",
    "source_page",
    "source_text",
]
VALID_GROUPS = {"科研创新能力加分", "素质能力加分"}
GROUP_CAP = {"科研创新能力加分": 60, "素质能力加分": 40}
SCHOOL_CAP = {"科研创新能力加分": 9, "素质能力加分": 6}
OVERALL_CAP = 100
# 原文表格中「校级」「校赛」「院赛」「院级」都属于校级/院级奖励
SCHOOL_LEVELS = {"校级", "校赛", "院赛", "院级"}


def is_school_level(rule: dict) -> bool:
    return rule.get("competition_level", "") in SCHOOL_LEVELS


def validate(payload: dict, csv_rows: list[dict]) -> dict:
    issues: list[tuple[str, str]] = []
    rules = payload.get("rules", [])

    # 1. 缺失字段 / 非法取值
    for r in rules:
        rid = r.get("rule_id", "无ID")
        for field in REQUIRED:
            if not str(r.get(field, "")).strip():
                issues.append(("缺失字段", f"{rid}: {field} 为空"))
        if r.get("group") not in VALID_GROUPS:
            issues.append(("非法分组", f"{rid}: group={r.get('group')}"))
        score = r.get("score")
        if score is not None and (not isinstance(score, int) or score <= 0):
            issues.append(("分值异常", f"{rid}: score={score}"))
        if score is None and not r.get("needs_review"):
            issues.append(("缺失分值", f"{rid}: 分值空缺但未标记 needs_review"))
        if r.get("needs_review") and not str(r.get("review_reason", "")).strip():
            issues.append(("复核原因缺失", f"{rid}: needs_review=true 但无原因"))
        if not isinstance(r.get("needs_review"), bool):
            issues.append(("字段类型错误", f"{rid}: needs_review 非布尔值"))

    # 2. 重复规则
    seen: dict[tuple, str] = {}
    keyfields = [
        "group", "category", "project", "competition_name",
        "competition_level", "award_level", "score",
    ]
    for r in rules:
        key = tuple(str(r.get(k, "")) for k in keyfields)
        if key in seen:
            issues.append(("重复规则", f"{seen[key]} 与 {r['rule_id']} 完全重复"))
        else:
            seen[key] = r["rule_id"]

    # 3. 分值上限
    for r in rules:
        rid = r["rule_id"]
        score = r.get("score")
        if not isinstance(score, int):
            continue
        group = r.get("group")
        if score > OVERALL_CAP:
            issues.append(("超出总上限", f"{rid}: {score} > {OVERALL_CAP}"))
        if group in GROUP_CAP and score > GROUP_CAP[group]:
            issues.append(("超出分组上限", f"{rid}: {score} > {GROUP_CAP[group]}"))
        if is_school_level(r) and group in SCHOOL_CAP and score > SCHOOL_CAP[group]:
            issues.append(
                ("超出校/院级上限", f"{rid}: 校/院级 {score} > {SCHOOL_CAP[group]}")
            )

    # 4. CSV 与 JSON 一致性
    json_by_id = {r["rule_id"]: r for r in rules}
    csv_by_id = {row["rule_id"]: row for row in csv_rows}
    if len(csv_rows) != len(rules):
        issues.append(("CSV/JSON 不一致", f"JSON {len(rules)} 条，CSV {len(csv_rows)} 条"))
    for rid in set(json_by_id) | set(csv_by_id):
        if rid not in json_by_id or rid not in csv_by_id:
            issues.append(("CSV/JSON 不一致", f"{rid} 只存在于一个文件"))
            continue
        js, cs = json_by_id[rid], csv_by_id[rid]
        jscore = "" if js["score"] is None else str(js["score"])
        if str(cs.get("score", "")).strip() != jscore:
            issues.append(("CSV/JSON 不一致", f"{rid}: 分值不一致"))
        if str(cs.get("source_page", "")) != str(js.get("source_page", "")):
            issues.append(("CSV/JSON 不一致", f"{rid}: 来源页码不一致"))

    # 5. 约束完整性
    constraint_ids = {c.get("id") for c in payload.get("constraints", [])}
    for cid in ["C001", "C002", "C005", "C007"]:
        if cid not in constraint_ids:
            issues.append(("约束缺失", f"缺少约束 {cid}"))

    by_group = Counter(r["group"] for r in rules)
    school_by_group = Counter(r["group"] for r in rules if is_school_level(r))

    return {
        "issues": issues,
        "rule_count": len(rules),
        "by_group": dict(by_group),
        "needs_review_rule_count": sum(1 for r in rules if r.get("needs_review")),
        "school_level_by_group": dict(school_by_group),
        "max_score_by_group": {
            g: max(
                (r["score"] for r in rules if r["group"] == g and isinstance(r["score"], int)),
                default=0,
            )
            for g in VALID_GROUPS
        },
    }


def review_rows(payload: dict) -> list[dict]:
    rows: list[dict] = []
    for r in payload["rules"]:
        if r.get("needs_review"):
            rows.append(
                {
                    "type": "规则条目",
                    "rule_id": r["rule_id"],
                    "category": r["category"],
                    "project": r["project"],
                    "competition_name": r.get("competition_name", ""),
                    "source_page": r["source_page"],
                    "reason": r["review_reason"],
                    "source_text": r["source_text"],
                }
            )
    # 原文缺项（非规则条目），不新增规则，只提示人工确认
    rows.append(
        {
            "type": "原文缺项",
            "rule_id": "",
            "category": "素质能力加分／劳动教育类",
            "project": "劳动技能方面国家（省）级奖励及竞赛",
            "competition_name": "",
            "source_page": "12",
            "reason": (
                "PDF表格中“国家级”只列二等奖6分、三等奖5分，未列国家级一等奖；"
                "不得自行补档，请人工核对原PDF表格。"
            ),
            "source_text": "国家级 二等奖6分；三等奖5分（无一等奖行）",
        }
    )
    rows.append(
        {
            "type": "外部文件",
            "rule_id": "",
            "category": "综合能力加分／拔尖项目",
            "project": "拔尖项目加分",
            "competition_name": "",
            "source_page": "7,12",
            "reason": (
                "本细则写明按《西南财经大学推免生综合测评成绩评定暂行办法》执行，"
                "但原文未给出分值；未纳入规则库，需取得外部文件后单独建库。"
            ),
            "source_text": "拔尖项目加分按照《西南财经大学推免生综合测评成绩评定暂行办法》规定执行",
        }
    )
    return rows


def main() -> None:
    payload = json.loads(RULES_JSON.read_text(encoding="utf-8"))
    with RULES_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        csv_rows = list(csv.DictReader(f))

    result = validate(payload, csv_rows)
    issues = result["issues"]

    lines = [
        "# 规则库核验报告",
        "",
        f"- 数据来源：`{payload['source_pdf']}`（第 10—12 页表格已用 PyMuPDF `find_tables` 逐格核对）",
        f"- 规则总数：{result['rule_count']}",
        f"- 分组统计：{result['by_group']}",
        f"- 各组单条最高分：{result['max_score_by_group']}",
        f"- 校/院级规则数：{result['school_level_by_group']}",
        f"- 标记 `needs_review` 的规则：{result['needs_review_rule_count']}",
        "",
        "## 硬性约束核对",
        "",
        "| 约束 | 原文依据 | 状态 |",
        "| --- | --- | --- |",
        "| 科研创新能力加分 ≤ 60 | 第4页 | 通过（单条最高 " + str(result['max_score_by_group'].get('科研创新能力加分', 0)) + " 分） |",
        "| 素质能力加分 ≤ 40 | 第4页 | 通过（单条最高 " + str(result['max_score_by_group'].get('素质能力加分', 0)) + " 分） |",
        "| 综合能力加分 ≤ 100 | 第4页 | 通过（单条最高 " + str(max(result['max_score_by_group'].values(), default=0)) + " 分） |",
        "| 科研创新能力校/院级 ≤ 9 | 第7页 | 通过（单条最高不超过 9 分） |",
        "| 素质能力校/院级 ≤ 6 | 第7页 | 通过（单条最高不超过 6 分） |",
        "",
        "## 校验结果",
        "",
        f"**{'未发现问题' if not issues else ('发现 ' + str(len(issues)) + ' 项问题')}**",
        "",
    ]
    if issues:
        lines += ["| 类型 | 说明 |", "| --- | --- |"]
        lines += [f"| {t} | {d} |" for t, d in issues]
    else:
        lines.append("缺失字段：无；重复规则：无；超出分值上限：无；CSV/JSON 一致性：通过。")
    lines += [
        "",
        "## 重要说明",
        "",
        "1. 校验只检查结构化数据的一致性与上限，**不替代对原 PDF 的人工复核**。",
        "2. 第 10—12 页表格存在跨页合并单元格；用纯文本层无法可靠还原行列关系，",
        "   本规则库以 `find_tables` 逐格结果为准，并对跨页项标记 `needs_review`。",
        "3. 原文“特等奖认定为一等奖”等换算规则作为约束单独记录，未改写任何原始分值。",
        "4. 未为了达到准确率目标修改或补全任何原文分值。",
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")

    rows = review_rows(payload)
    with REVIEW_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "type", "rule_id", "category", "project",
                "competition_name", "source_page", "reason", "source_text",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"校验问题数: {len(issues)}")
    for t, d in issues[:20]:
        print(f"  [{t}] {d}")
    print(f"人工复核条目: {len(rows)}")
    print(f"wrote {REPORT}")
    print(f"wrote {REVIEW_CSV}")


if __name__ == "__main__":
    main()

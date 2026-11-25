# -*- coding: utf-8 -*-
"""数据完整性测试：PDF 提取是否完整、规则库是否有重复或错分。

这些检查不看代码实现，只对"原料"负责：
如果 PDF 少了一页、规则少了一条或同一项目录了两遍，后面所有页面都会跟着错。
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PDF = ROOT / "会计学院推荐免试研究生工作实施细则修订草案(2025级)(3).pdf"
EXTRACTED = ROOT / "data" / "processed" / "extracted_text.txt"
RULES_CSV = ROOT / "data" / "processed" / "rules.csv"
RULES_JSON = ROOT / "data" / "processed" / "rules.json"


def _norm(text: str) -> str:
    """NFKC + 去空白 + 去开头编号，仅用于查重。"""
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = re.sub(r"^\s*\d+\s*[.．、)）]\s*", "", text.strip())
    return re.sub(r"\s+", "", text)


def _extracted_blocks() -> list[str]:
    raw = EXTRACTED.read_text(encoding="utf-8")
    return re.split(r"===== 第 \d+ 页 =====", raw)[1:]


# ---------------------------------------------------------------- PDF
def test_pdf_pages_are_all_extracted():
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open(PDF)
    blocks = _extracted_blocks()

    assert doc.page_count == 12, "细则应为 12 页"
    assert len(blocks) == doc.page_count, "提取文本的页数与 PDF 不一致"

    for page_no, (page, block) in enumerate(zip(doc, blocks), start=1):
        direct = re.sub(r"\s+", "", page.get_text())
        extracted = re.sub(r"\s+", "", block)
        assert direct, f"第 {page_no} 页没有取到文字（疑似扫描件）"

        missing = sorted(set(direct) - set(extracted))
        assert not missing, f"第 {page_no} 页缺失字符：{missing[:10]}"
        # 覆盖率：PDF 里出现的每个字符都应能在提取结果中找到
        coverage = len(set(direct) & set(extracted)) / len(set(direct))
        assert coverage == 1.0, f"第 {page_no} 页字符覆盖率仅 {coverage:.2%}"


def test_key_clauses_exist_in_extracted_text():
    raw = EXTRACTED.read_text(encoding="utf-8")
    for clause in (
        "推免生基本条件", "1.学分条件", "2. 成绩条件", "3. 外语条件",
        "综合测评成绩=学业成绩×70%+综合能力加分", "校级和院级奖励加分",
        "特等奖认定为一等奖", "西南财经大学会计学院推免研究生综合能力加分表",
    ):
        assert clause in raw, f"提取文本缺少关键条款：{clause}"


# ---------------------------------------------------------------- rules.csv
@pytest.fixture(scope="module")
def rules() -> pd.DataFrame:
    return pd.read_csv(RULES_CSV, encoding="utf-8-sig")


def test_rule_ids_are_unique_and_complete(rules):
    assert len(rules) == 112, "规则库应为 112 条"
    assert rules["rule_id"].is_unique
    assert rules["rule_id"].notna().all()
    assert rules["category"].notna().all()
    assert rules["score"].notna().sum() == 111, "只有兵役一条没有具体分值"
    assert rules.loc[rules["score"].isna(), "rule_id"].tolist() == ["R091"]


def test_no_duplicate_rules(rules):
    # 规则库用"竞赛名称"区分同一分值行下的多个比赛（如会计专业类 6 项），
    # 没有竞赛名称的（期刊档次、荣誉称号等）用 project 区分。
    def item_key(row) -> str:
        name = row["competition_name"]
        return _norm(name) if pd.notna(name) and str(name).strip() else _norm(row["project"])

    keyed = rules.assign(_item=[item_key(r) for _, r in rules.iterrows()])
    keys = ["category", "_item", "competition_level", "award_level"]
    dup = keyed[keyed.duplicated(keys, keep=False)]
    assert dup.empty, f"发现重复规则：\n{dup[['rule_id', '_item']]}"

    # 同一竞赛的同一档次也不允许出现两次
    named = rules[rules["competition_name"].notna()]
    dup2 = named[named.duplicated(["competition_name", "competition_level",
                                   "award_level"], keep=False)]
    assert dup2.empty, f"同一竞赛同一档次重复：\n{dup2[['rule_id', 'competition_name']]}"


def test_known_scores_match_annex(rules):
    """抽查附件关键分值：防止整体错行/错列却"看起来都合法"。"""
    expected = {
        "R001": 4, "R004": 20,          # C 刊 / A+ 刊
        "R005": 8, "R008": 2,           # 会计专业类 全国赛 / 省赛
        "R033": 15, "R036": 6,          # 外语类 国家级 / 省部级
        "R053": 2,                      # 数学荣誉证书（校级）
        "R090": 3, "R112": 1,           # 校级荣誉 / 寝室之星
        "R107": 6,                      # 劳动教育 国家级二等奖
    }
    actual = dict(zip(rules["rule_id"], rules["score"]))
    for rule_id, score in expected.items():
        assert actual[rule_id] == score, f"{rule_id} 分值错误"


def test_rule_scores_match_source_text(rules):
    missing = []
    for _, row in rules.iterrows():
        if pd.isna(row["score"]):
            continue
        score = int(row["score"])
        if f"{score}分" not in str(row["source_text"]).replace(" ", ""):
            missing.append((row["rule_id"], score, row["source_text"]))
    assert not missing, f"以下规则的分值在原文中找不到：{missing[:5]}"


def test_rule_pages_are_valid(rules):
    pages = set()
    for value in rules["source_page"].astype(str):
        for part in re.split(r"[,，;；]", value):
            for num in re.findall(r"\d+", part):
                pages.add(int(num))
    assert pages and min(pages) >= 1 and max(pages) <= 12, f"页码越界：{sorted(pages)}"


def test_csv_and_json_agree(rules):
    payload = json.loads(RULES_JSON.read_text(encoding="utf-8"))
    json_rules = {str(r["rule_id"]): r for r in payload["rules"]}
    assert set(json_rules) == set(rules["rule_id"])

    for _, row in rules.iterrows():
        item = json_rules[row["rule_id"]]
        if pd.isna(row["score"]):
            assert item["score"] is None
        else:
            assert float(item["score"]) == float(row["score"]), row["rule_id"]
        assert str(item["source_page"]) == str(row["source_page"]), row["rule_id"]


def test_constraints_are_complete():
    payload = json.loads(RULES_JSON.read_text(encoding="utf-8"))
    constraints = payload["constraints"]
    assert len(constraints) == 12
    ids = [c["id"] for c in constraints]
    assert len(ids) == len(set(ids))
    assert all(c.get("text") and c.get("source_text") for c in constraints)
    assert all(str(c.get("source_page", "")).strip() for c in constraints)


def test_needs_review_rows_are_flagged_not_scored_silently(rules):
    flagged = rules[rules["needs_review"].astype(str).str.lower().isin(["true", "1", "是"])]
    # 跨页合并单元格 + 兵役（无分值）目前共 7 条，均须给出复核原因
    assert len(flagged) == 7
    assert flagged["review_reason"].notna().all()
    assert all(str(x).strip() for x in flagged["review_reason"])

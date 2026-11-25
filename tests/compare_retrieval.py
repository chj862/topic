# -*- coding: utf-8 -*-
"""三种检索方法对比脚本：BM25 / BGE 向量 / RRF 混合。

运行：

    python tests/compare_retrieval.py

输出：

    data/processed/retrieval_comparison.md

只在检索阶段返回规则，不生成答案；对比指标仅用于评估检索质量。
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.retrieval import (  # noqa: E402
    bm25_search,
    get_index,
    hybrid_search,
    vector_search,
)

REPORT = PROJECT_ROOT / "data" / "processed" / "retrieval_comparison.md"
TOP_K = 5

# gold_rule_id 取自 data/processed/rules.json，是人工核对过的预期命中规则
QUERIES = [
    {
        "question": "德勤税务精英挑战赛全国赛特等奖加几分？",
        "gold": "R005",
        "hint": "专名 + 级别 + 特等奖，应命中全国赛特/一等奖8分",
    },
    {
        "question": "校级三好学生荣誉称号可以加几分？",
        "gold": "R090",
        "hint": "个人荣誉称号，校级3分",
    },
    {
        "question": "四川省大学生智慧财经云管理创新大赛省赛一等奖多少分？",
        "gold": "R029",
        "hint": "会计专业类中单项赛事，省赛一等奖4分",
    },
    {
        "question": "在A+级期刊公开发表专业学术论文加分",
        "gold": "R004",
        "hint": "科研成果第四档，20分",
    },
    {
        "question": "校级和院级奖励加分上限是多少？",
        "gold": "C007",
        "hint": "约束条款：科研不超过9分、素质不超过6分",
    },
    {
        "question": "参加国际组织实习加多少分？",
        "gold": "R092",
        "hint": "国际组织实习，实质性实习3个月及以上加15分",
    },
    {
        "question": "寝室之星一等奖加分",
        "gold": "R112",
        "hint": "劳动教育类校级一等奖1分",
    },
]

METHODS = [
    ("BM25", bm25_search),
    ("BGE向量", vector_search),
    ("混合RRF", hybrid_search),
]


def reciprocal_rank(ranked: list[str], gold: str) -> float:
    return 1.0 / (ranked.index(gold) + 1) if gold in ranked else 0.0


def main() -> None:
    index = get_index()
    print(f"语料：{len(index.documents)} 条；向量后端：{index.model_name}")

    lines = [
        "# 检索方法对比报告",
        "",
        f"- 语料：`data/processed/rules.json` 规则 + 约束，共 {len(index.documents)} 条",
        "- 向量模型：`" + index.model_name + "`（BGE 中文）",
        f"- Top K：{TOP_K}",
        "",
        "> 本报告只展示检索到的规则原文，不生成答案。",
        "",
        "## 一、指标对比",
        "",
        "| 方法 | Hit@1 | Hit@5 | MRR@5 |",
        "| --- | --- | --- | --- |",
    ]

    stats: dict[str, dict[str, float]] = {}
    for method_name, fn in METHODS:
        hits1 = hits5 = 0
        mrr = 0.0
        for q in QUERIES:
            ranked = [r.rule_id for r in fn(q["question"], TOP_K, index)]
            hits1 += int(bool(ranked) and ranked[0] == q["gold"])
            hits5 += int(q["gold"] in ranked)
            mrr += reciprocal_rank(ranked, q["gold"])
        n = len(QUERIES)
        stats[method_name] = {
            "Hit@1": hits1 / n,
            "Hit@5": hits5 / n,
            "MRR@5": mrr / n,
        }
        s = stats[method_name]
        lines.append(f"| {method_name} | {s['Hit@1']:.3f} | {s['Hit@5']:.3f} | {s['MRR@5']:.3f} |")

    lines += ["", "## 二、逐条查询结果（Top 5）", ""]
    for q in QUERIES:
        lines.append(f"### {q['question']}")
        lines.append("")
        lines.append(f"- 预期命中：`{q['gold']}`（{q['hint']}）")
        lines.append("")
        for method_name, fn in METHODS:
            results = fn(q["question"], TOP_K, index)
            ids = ", ".join(f"{r.rule_id}({r.score:.3f})" for r in results) or "无结果"
            lines.append(f"- **{method_name}**：{ids}")
        lines.append("")
        # 混合检索的完整原文（只摘录，不归纳）
        lines.append("混合检索原文：")
        lines.append("")
        for r in hybrid_search(q["question"], TOP_K, index):
            lines.append(
                f"  {r.rank}. `{r.rule_id}`｜第{r.source_page}页｜{r.content}"
            )
        lines.append("")

    lines += [
        "## 三、说明",
        "",
        "1. BM25 对竞赛专名、级别、期刊等级等词面匹配更准。",
        "2. BGE 向量对换一种说法的语义查询更稳，但可能把同页相似规则排在一起。",
        "3. RRF 融合两路名次，不依赖两种分数的量纲，通常召回更稳。",
        "4. 检索结果保留 `rule_id`、`content`（原文内容）、`source_page`（来源页码）；",
        "   本阶段不做资格认定，也不生成回答。",
        "",
    ]

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {REPORT}")
    for name, s in stats.items():
        print(f"  {name}: Hit@1={s['Hit@1']:.3f} Hit@5={s['Hit@5']:.3f} MRR@5={s['MRR@5']:.3f}")


if __name__ == "__main__":
    main()

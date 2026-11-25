# -*- coding: utf-8 -*-
"""src/retrieval.py 单元测试：语料、BM25、BGE 向量、RRF 融合与结果字段。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.retrieval import (  # noqa: E402
    RetrievalResult,
    bm25_search,
    build_corpus,
    get_index,
    hybrid_search,
    load_policy_pages,
    rrf_fuse,
    tokenize,
    vector_search,
)


@pytest.fixture(scope="module")
def index():
    return get_index()


def assert_result_fields(results: list[RetrievalResult], method: str) -> None:
    assert 0 < len(results) <= 5
    for rank, item in enumerate(results, start=1):
        assert item.rule_id, "rule_id 不能为空"
        assert item.content, "原文内容不能为空"
        assert item.source_page, "来源页码不能为空"
        assert item.method == method
        assert item.rank == rank
        assert item.doc_type in {"rule", "constraint"}
        assert "answer" not in item.to_dict(), "检索阶段不得生成答案"


# ---------------------------------------------------------------- 语料
def test_corpus_has_rules_and_constraints() -> None:
    docs = build_corpus()
    assert len(docs) == 124  # 112 条规则 + 12 条约束
    assert sum(d.doc_type == "rule" for d in docs) == 112
    assert sum(d.doc_type == "constraint" for d in docs) == 12
    ids = [d.rule_id for d in docs]
    assert len(ids) == len(set(ids)), "rule_id 必须唯一"
    assert all(d.content and d.source_page for d in docs)


def test_policy_pages_are_separated() -> None:
    pages = load_policy_pages()
    assert len(pages) == 12
    assert set(pages) == set(range(1, 13))
    assert "第一章" in pages[1]
    assert "第一章" not in pages[10], "不同页文字不能混在一起"
    assert all("字符数:" not in text for text in pages.values()), "元数据行应被剔除"


def test_tokenize_keeps_domain_words_and_expands_synonyms() -> None:
    tokens = tokenize("德勤税务精英挑战赛特等奖")
    assert "德勤税务精英挑战赛" in tokens
    assert "特等奖" in tokens
    assert "一等奖" in tokens, "特等奖按细则对应一等奖，应做受控同义扩展"
    assert "的" not in tokenize("西南财经大学的加分规则")


# ---------------------------------------------------------------- BM25
def test_bm25_search_returns_top5_with_required_fields(index) -> None:
    results = bm25_search("德勤税务精英挑战赛全国赛特等奖加几分？", 5, index)
    assert_result_fields(results, "bm25")
    assert "R005" in [r.rule_id for r in results], "专名+特等奖应召回全国赛特/一等奖"
    r005 = next(r for r in results if r.rule_id == "R005")
    assert r005.source_page == "10", "规则应保留 PDF 第10页来源"
    assert "德勤税务精英挑战赛" in r005.content, "结果必须保留原文内容"


def test_bm25_exact_name_ranks_first(index) -> None:
    results = bm25_search("四川省大学生智慧财经云管理创新大赛省赛一等奖多少分？", 5, index)
    assert results[0].rule_id == "R029"


def test_bm25_constraint_query(index) -> None:
    results = bm25_search("校级和院级奖励加分上限是多少？", 5, index)
    assert "C007" in [r.rule_id for r in results]


# ---------------------------------------------------------------- BGE
def test_vector_search_returns_top5_with_required_fields(index) -> None:
    results = vector_search("发表高水平论文可以获得加分吗？", 5, index)
    assert_result_fields(results, "vector")
    assert "bge" in results[0].backend.lower()
    assert all(r.backend == index.model_name for r in results)


def test_vector_search_semantic_match(index) -> None:
    results = vector_search("参加国际组织实习有加分吗？", 5, index)
    assert "R092" in [r.rule_id for r in results]


# ---------------------------------------------------------------- RRF
def test_rrf_fusion_formula() -> None:
    a = RetrievalResult("R1", "原文1", "1", 10.0, 1, "bm25", "rule")
    b = RetrievalResult("R2", "原文2", "2", 9.0, 2, "bm25", "rule")
    c = RetrievalResult("R1", "原文1", "1", 0.9, 1, "vector", "rule")
    d = RetrievalResult("R3", "原文3", "3", 0.8, 2, "vector", "rule")

    fused = rrf_fuse([[a, b], [c, d]], rrf_k=60)
    assert [x.rule_id for x in fused] == ["R1", "R2", "R3"]
    # R1 同时在两路第1名：1/(60+1) + 1/(60+1)
    assert fused[0].score == pytest.approx(2 / 61)
    # R2 只在 BM25 第2名；R3 只在向量第2名
    assert fused[1].score == pytest.approx(1 / 62)
    assert fused[2].score == pytest.approx(1 / 62)
    assert all(x.method == "hybrid" for x in fused)


def test_hybrid_search_returns_top5_with_required_fields(index) -> None:
    results = hybrid_search("四川省大学生智慧财经云管理创新大赛省赛一等奖多少分？", 5, index)
    assert_result_fields(results, "hybrid")
    assert results[0].rule_id == "R029"


def test_hybrid_beats_single_methods_on_known_queries(index) -> None:
    """对比脚本中的7条查询，混合方法应达到 Hit@5 全覆盖。"""
    cases = {
        "德勤税务精英挑战赛全国赛特等奖加几分？": "R005",
        "校级三好学生荣誉称号可以加几分？": "R090",
        "四川省大学生智慧财经云管理创新大赛省赛一等奖多少分？": "R029",
        "在A+级期刊公开发表专业学术论文加分": "R004",
        "校级和院级奖励加分上限是多少？": "C007",
        "参加国际组织实习加多少分？": "R092",
        "寝室之星一等奖加分": "R112",
    }
    for query, gold in cases.items():
        ids = [r.rule_id for r in hybrid_search(query, 5, index)]
        assert gold in ids, f"混合检索未命中 {gold}：{query} → {ids}"


def test_each_method_returns_at_most_five(index) -> None:
    query = "加分规则"
    for fn in (bm25_search, vector_search, hybrid_search):
        assert len(fn(query, 5, index)) <= 5


# =========================================================================== #
# RAG 检索评测系统：20 条人工标注问题 + 三方法对比 + CSV / 柱状图
# =========================================================================== #
import csv  # noqa: E402
import time  # noqa: E402

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

EVAL_CSV = PROJECT_ROOT / "data" / "processed" / "retrieval_evaluation.csv"
EVAL_PNG = PROJECT_ROOT / "data" / "processed" / "retrieval_evaluation.png"
TOP_K = 5

# 人工标注：逐条对照 data/processed/rules.json 的 rule_id / source_page
# 标注依据：原 PDF 第 10—12 页表格已逐格核对，页码取自规则库 source_page 字段。
ANNOTATED_QUERIES: list[dict[str, str]] = [
    {"question": "德勤税务精英挑战赛全国赛特等奖加几分？", "rule_id": "R005", "source_page": "10"},
    {"question": "四川省大学生智慧财经云管理创新大赛省赛一等奖多少分？", "rule_id": "R029", "source_page": "10"},
    {"question": "天健杯西南财经大学会计知识地图大赛院赛一等奖加分", "rule_id": "R032", "source_page": "10"},
    {"question": "在核心期刊发表高水平论文最多能加多少分？", "rule_id": "R004", "source_page": "4-5,10"},
    {"question": "C级期刊上公开发表专业学术论文加几分", "rule_id": "R001", "source_page": "4-5,10"},
    {"question": "外研社杯全国大学生英语辩论赛国家级特等奖加分", "rule_id": "R033", "source_page": "10"},
    {"question": "CCTV杯全国英语演讲大赛省部级最高奖项加分", "rule_id": "R040", "source_page": "10"},
    {"question": "全国大学生数学建模竞赛国家级一等奖加几分", "rule_id": "R046", "source_page": "10"},
    {"question": "全国大学生数学竞赛省部级最高奖项加分", "rule_id": "R052", "source_page": "10"},
    {"question": "西南财经大学数学荣誉证书II类课程加分", "rule_id": "R053", "source_page": "10"},
    {"question": "挑战杯全国大学生课外学术科技作品竞赛国家级特等奖加分", "rule_id": "R054", "source_page": "10"},
    {"question": "创青春全国大学生创业大赛省部级二等奖加几分", "rule_id": "R070", "source_page": "10"},
    {"question": "中国国际大学生创新大赛国家级一等奖加分", "rule_id": "R073", "source_page": "10-11"},
    {"question": "西南财经大学光华创业大赛校级一等奖加分", "rule_id": "R078", "source_page": "11"},
    {"question": "全国大学生职业规划大赛省部级二等奖加分", "rule_id": "R084", "source_page": "11"},
    {"question": "被评为省级三好学生可以加多少分？", "rule_id": "R088", "source_page": "6,11"},
    {"question": "受邀参加国际组织会议并做主题发言能加分吗？", "rule_id": "R093", "source_page": "6,11"},
    {"question": "光华杯系列比赛拿到校级冠军加几分", "rule_id": "R094", "source_page": "11-12"},
    {"question": "全国大学生艺术展演国家级一等奖加分", "rule_id": "R099", "source_page": "12"},
    {"question": "劳动技能方面国家级二等奖奖励加分", "rule_id": "R107", "source_page": "12"},
]

EVAL_METHODS = [
    ("BM25", bm25_search),
    ("BGE向量", vector_search),
    ("混合RRF", hybrid_search),
]


def evaluate_retrieval(index=None, top_k: int = TOP_K) -> tuple[list[dict], list[dict]]:
    """运行 20 条标注问题 × 3 种方法，返回逐条明细与方法汇总。"""
    idx = index or get_index()
    # 预热：排除模型加载与语料编码的一次性开销，只统计查询耗时
    for _, fn in EVAL_METHODS:
        fn("加分规则", top_k, idx)

    details: list[dict] = []
    for qid, case in enumerate(ANNOTATED_QUERIES, start=1):
        for method_name, fn in EVAL_METHODS:
            start = time.perf_counter()
            results = fn(case["question"], top_k, idx)
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            retrieved = [r.rule_id for r in results]
            hit = case["rule_id"] in retrieved
            details.append({
                "row_type": "detail",
                "query_id": qid,
                "question": case["question"],
                "gold_rule_id": case["rule_id"],
                "gold_page": case["source_page"],
                "method": method_name,
                "hit_at_5": int(hit),
                # 每题只有 1 条 gold，Recall@5 = 命中 gold 数 / 1
                "recall_at_5": float(hit),
                "latency_ms": round(elapsed_ms, 3),
                "top5_rule_ids": ",".join(retrieved),
                "top5_pages": ",".join(r.source_page for r in results),
            })

    summary: list[dict] = []
    for method_name, _ in EVAL_METHODS:
        rows = [d for d in details if d["method"] == method_name]
        summary.append({
            "row_type": "summary",
            "query_id": "",
            "question": "20条标注问题汇总",
            "gold_rule_id": "",
            "gold_page": "",
            "method": method_name,
            "hit_at_5": sum(d["hit_at_5"] for d in rows) / len(rows),
            "recall_at_5": sum(d["recall_at_5"] for d in rows) / len(rows),
            "latency_ms": sum(d["latency_ms"] for d in rows) / len(rows),
            "top5_rule_ids": "",
            "top5_pages": "",
        })
    return details, summary


def honest_conclusion(summary: list[dict]) -> str:
    """如实判断 RRF 是否优于单一方法；排序变化不计入准确率。"""
    by_name = {s["method"]: s for s in summary}
    rrf = by_name["混合RRF"]
    singles = [by_name["BM25"], by_name["BGE向量"]]
    best = max(singles, key=lambda s: (s["recall_at_5"], -s["latency_ms"]))
    if rrf["recall_at_5"] > best["recall_at_5"]:
        verdict = f"RRF 混合检索 Recall@5 高于最佳单一方法（{best['method']}）。"
    elif rrf["recall_at_5"] == best["recall_at_5"]:
        verdict = f"RRF 混合检索 Recall@5 与最佳单一方法（{best['method']}）持平，未超过。"
    else:
        verdict = f"RRF 混合检索 Recall@5 低于最佳单一方法（{best['method']}），未超过。"
    return (
        verdict + " 准确率只按 gold rule_id 是否进入 Top5 计算；"
        "检索结果的排序变化不计入准确率提升。"
    )


CSV_FIELDS = [
    "row_type", "query_id", "question", "gold_rule_id", "gold_page", "method",
    "hit_at_5", "recall_at_5", "latency_ms", "top5_rule_ids", "top5_pages", "notes",
]


def write_evaluation_csv(details: list[dict], summary: list[dict], conclusion: str) -> Path:
    EVAL_CSV.parent.mkdir(parents=True, exist_ok=True)
    with EVAL_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in details + summary:
            writer.writerow({k: row.get(k, "") for k in CSV_FIELDS})
        writer.writerow({
            "row_type": "conclusion", "query_id": "", "question": "",
            "gold_rule_id": "", "gold_page": "", "method": "",
            "hit_at_5": "", "recall_at_5": "", "latency_ms": "",
            "top5_rule_ids": "", "top5_pages": "", "notes": conclusion,
        })
    return EVAL_CSV


def write_evaluation_chart(summary: list[dict]) -> Path:
    # 用英文标签，避免不同机器中文字体缺失导致方块
    labels = {"BM25": "BM25", "BGE向量": "BGE Vector", "混合RRF": "RRF Hybrid"}
    names = [labels[s["method"]] for s in summary]
    recall = [s["recall_at_5"] for s in summary]
    hit = [s["hit_at_5"] for s in summary]
    latency = [s["latency_ms"] for s in summary]

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    x = range(len(names))
    w = 0.35
    axes[0].bar([i - w / 2 for i in x], recall, w, label="Recall@5", color="#4C78A8")
    axes[0].bar([i + w / 2 for i in x], hit, w, label="Hit Rate@5", color="#F58518", alpha=0.85)
    axes[0].set_xticks(list(x))
    axes[0].set_xticklabels(names)
    axes[0].set_ylim(0, 1.05)
    axes[0].set_ylabel("Rate")
    axes[0].set_title("Recall@5 / Hit Rate@5\n(one gold rule per query: rates are equal)")
    axes[0].legend(loc="lower right")
    for i, v in enumerate(recall):
        axes[0].text(i - w / 2, v + 0.02, f"{v:.2f}", ha="center", fontsize=9)

    bars = axes[1].bar(names, latency, color=["#54A24B", "#E45756", "#72B7B2"])
    axes[1].set_ylabel("Average latency (ms)")
    axes[1].set_title("Average query latency (warm cache)")
    for bar, v in zip(bars, latency):
        axes[1].text(bar.get_x() + bar.get_width() / 2, v, f"{v:.2f}",
                     ha="center", va="bottom", fontsize=9)

    fig.suptitle("Retrieval Evaluation - Top5, 20 manually annotated queries")
    fig.tight_layout()
    EVAL_PNG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(EVAL_PNG, dpi=150)
    plt.close(fig)
    return EVAL_PNG


# ---------------------------------------------------------------- 评测测试
@pytest.fixture(scope="module")
def eval_result(index):
    details, summary = evaluate_retrieval(index)
    conclusion = honest_conclusion(summary)
    write_evaluation_csv(details, summary, conclusion)
    write_evaluation_chart(summary)
    return details, summary, conclusion


def test_annotations_are_valid() -> None:
    docs = {d.rule_id: d for d in build_corpus()}
    assert len(ANNOTATED_QUERIES) == 20
    assert len({q["question"] for q in ANNOTATED_QUERIES}) == 20, "问题不得重复"
    for q in ANNOTATED_QUERIES:
        assert q["rule_id"] in docs, f"gold rule_id 不存在：{q['rule_id']}"
        assert docs[q["rule_id"]].source_page == q["source_page"], (
            f"标注页码与规则库不一致：{q['rule_id']}"
        )


def test_evaluation_outputs_exist(eval_result) -> None:
    assert EVAL_CSV.is_file() and EVAL_PNG.is_file()
    assert EVAL_PNG.stat().st_size > 1000, "柱状图不应为空"
    with EVAL_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    details = [r for r in rows if r["row_type"] == "detail"]
    summary = [r for r in rows if r["row_type"] == "summary"]
    assert len(details) == 60  # 20 题 × 3 方法
    assert len(summary) == 3


def test_metrics_match_raw_results(eval_result) -> None:
    """汇总指标必须由逐条结果重算得到，不允许写死或伪造。"""
    details, summary, _ = eval_result
    by_name = {s["method"]: s for s in summary}
    for method_name, _ in EVAL_METHODS:
        rows = [d for d in details if d["method"] == method_name]
        assert by_name[method_name]["recall_at_5"] == pytest.approx(
            sum(d["recall_at_5"] for d in rows) / len(rows)
        )
        assert by_name[method_name]["hit_at_5"] == pytest.approx(
            sum(d["hit_at_5"] for d in rows) / len(rows)
        )
        assert by_name[method_name]["latency_ms"] == pytest.approx(
            sum(d["latency_ms"] for d in rows) / len(rows)
        )
        assert all(0 <= d["latency_ms"] < 10000 for d in rows)


def test_hit_and_recall_are_not_confused_with_ranking(eval_result) -> None:
    """命中只判断 gold 是否进入 Top5；排名第一不等于命中，排名靠后也不算未命中。"""
    details, _, _ = eval_result
    for d in details:
        ids = d["top5_rule_ids"].split(",")
        expected = int(d["gold_rule_id"] in ids)
        assert d["hit_at_5"] == expected
        assert d["recall_at_5"] == float(expected)


def test_conclusion_is_honest(eval_result) -> None:
    _, summary, conclusion = eval_result
    by_name = {s["method"]: s for s in summary}
    best_single = max(
        [by_name["BM25"], by_name["BGE向量"]],
        key=lambda s: (s["recall_at_5"], -s["latency_ms"]),
    )
    rrf = by_name["混合RRF"]
    if rrf["recall_at_5"] > best_single["recall_at_5"]:
        assert "高于" in conclusion
    elif rrf["recall_at_5"] == best_single["recall_at_5"]:
        assert "持平" in conclusion and "未超过" in conclusion
    else:
        assert "低于" in conclusion and "未超过" in conclusion
    assert "排序变化不计入准确率" in conclusion

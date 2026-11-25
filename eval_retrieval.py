# -*- coding: utf-8 -*-
"""检索方案评测：BM25 / 向量 / 混合 RRF 的命中率对比。

产出：
  output/retrieval_metrics.csv     三种方案 × (Hit@1, Hit@3, MRR)
  output/retrieval_by_type.csv     按题型（规则 / 政策）拆开
  output/retrieval_compare.png     对比柱状图（产品里的"评测图"）
  output/retrieval_errors.csv      三路都答错的题，作为下一轮补语料/改切分的线索

口径说明：
  · 29 条测试问题，标准答案是"应命中的规则/政策条目"（人工标注，见 data/qa_eval.csv）
  · 命中 = 标准条目出现在 top-k 检索结果里
  · 样本量小，只作为方案选择的初步证据，不是统计显著性结论
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import pandas as pd

from retrieval import METHODS, Retriever, hit_rate_by_type
from rules_engine import load_csv

BASE = Path(__file__).resolve().parent
OUT = BASE / "output"
K = 3

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def setup_font() -> None:
    candidates = [
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
    ]
    for path in candidates:
        if path.exists():
            try:
                fm.fontManager.addfont(str(path))
                plt.rcParams["font.family"] = [fm.FontProperties(fname=str(path)).get_name(),
                                               "DejaVu Sans"]
                return
            except Exception:
                continue


def plot(metrics: pd.DataFrame) -> Path:
    setup_font()
    fig, ax = plt.subplots(figsize=(8, 4.2))
    cols = ["Hit@1", f"Hit@{K}", "MRR"]
    x = range(len(metrics))
    width = 0.26
    colors = ["#94a3b8", "#3b82f6", "#f59e0b"]
    for i, col in enumerate(cols):
        bars = ax.bar([v + (i - 1) * width for v in x], metrics[col], width,
                      label=col, color=colors[i], alpha=0.9)
        for bar, val in zip(bars, metrics[col]):
            ax.text(bar.get_x() + bar.get_width() / 2, val + 0.015,
                    f"{val:.2f}", ha="center", va="bottom", fontsize=9)
    ax.set_xticks(list(x))
    ax.set_xticklabels(metrics["方法"])
    ax.set_ylim(0, 1.14)
    ax.set_ylabel("命中率")
    ax.set_title(f"检索方案对比（{len(load_csv('qa_eval.csv'))} 条测试问题，top-{K}）")
    ax.legend(ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.12),
              frameon=False, fontsize=9)
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    out = OUT / "retrieval_compare.png"
    fig.savefig(out, dpi=160)
    plt.close(fig)
    return out


def main() -> int:
    OUT.mkdir(exist_ok=True)
    qa = load_csv("qa_eval.csv")
    retriever = Retriever()
    print(f"语料 {len(retriever.corpus)} 条，向量通道：{retriever.embedder_name}")
    print(f"测试问题 {len(qa)} 条（规则 {sum(qa['type'] == '规则')} / 政策 {sum(qa['type'] == '政策')}）\n")

    metrics = retriever.evaluate(qa, k=K)
    metrics.to_csv(OUT / "retrieval_metrics.csv", index=False, encoding="utf-8-sig")
    print(metrics.round(3).to_string(index=False))

    by_type = hit_rate_by_type(qa, retriever, k=K)
    by_type.to_csv(OUT / "retrieval_by_type.csv", index=False, encoding="utf-8-sig")
    print("\n按题型（top-%d 命中率）：" % K)
    print(by_type.round(3).to_string(index=False))

    # 三路全错的题：下一轮该补的语料
    errors = []
    for _, q in qa.iterrows():
        missed = []
        for method in METHODS:
            ranked = [d for d, _ in retriever.search(q["question"], method, K)]
            if q["gold_doc_id"] not in ranked:
                missed.append(METHODS[method])
        if len(missed) == len(METHODS):
            errors.append({"question": q["question"], "gold_doc_id": q["gold_doc_id"],
                           "type": q["type"]})
    pd.DataFrame(errors, columns=["question", "gold_doc_id", "type"]).to_csv(
        OUT / "retrieval_errors.csv", index=False, encoding="utf-8-sig")

    out = plot(metrics)
    print(f"\n三路全错的题：{len(errors)} 条")
    print(f"→ {OUT / 'retrieval_metrics.csv'}")
    print(f"→ {OUT / 'retrieval_by_type.csv'}")
    print(f"→ {out}")

    best_rank = metrics.sort_values([f"Hit@{K}", "MRR"], ascending=False)
    top = best_rank[best_rank[f"Hit@{K}"] == best_rank[f"Hit@{K}"].max()]["方法"].tolist()
    best_mrr = metrics.sort_values("MRR", ascending=False).iloc[0]["方法"]
    print(f"\ntop-{K} 命中率并列最高：{'、'.join(top)}")
    print(f"MRR 最高：{best_mrr}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""生成静态看板图（放进汇报文档 / 截图用），逻辑与 app.py 完全一致。

产出：
  output/dashboard_gap.png       分项缺口
  output/dashboard_target.png    我 vs 目标线
  output/dashboard_timeline.png  活动时间轴
  output/dashboard_summary.md    这一档示例档案的计分结论
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from charts import fig_category_gap, fig_timeline, fig_vs_target
from rules_engine import (L1_CAP, activity_status, bonus_needed, category_gap,
                          comprehensive, load_activities, load_rules, score)

BASE = Path(__file__).resolve().parent
OUT = BASE / "output"
TODAY = date.today()
ACADEMIC = 88.0
TARGET = 72.0


def md_table(df: pd.DataFrame) -> str:
    """极简 markdown 表格，避免为一行导出再装 tabulate。"""
    cols = list(df.columns)
    lines = ["| " + " | ".join(map(str, cols)) + " |",
             "| " + " | ".join("---" for _ in cols) + " |"]
    for _, row in df.iterrows():
        lines.append("| " + " | ".join(
            "" if pd.isna(v) else f"{v:g}" if isinstance(v, float) else str(v)
            for v in row) + " |")
    return "\n".join(lines)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    rules = load_rules()
    acts = activity_status(load_activities(), TODAY)
    profile = pd.read_csv(BASE / "data" / "profile_demo.csv", encoding="utf-8-sig")
    done = profile.loc[profile["status"] == "已完成", "rule_id"].tolist()

    res = score(done, rules)
    total = comprehensive(ACADEMIC, res.bonus_total)
    need = bonus_needed(ACADEMIC, TARGET)
    gap = category_gap(res, rules)

    fig_category_gap(gap, L1_CAP).savefig(OUT / "dashboard_gap.png", dpi=160,
                                          bbox_inches="tight")
    fig_vs_target(ACADEMIC, res.bonus_total, total, TARGET).savefig(
        OUT / "dashboard_target.png", dpi=160, bbox_inches="tight")
    fig_timeline(acts, TODAY).savefig(OUT / "dashboard_timeline.png", dpi=160,
                                      bbox_inches="tight")

    lines = [
        "# 示例档案的计分结论（自动生成）", "",
        f"- 学业成绩：{ACADEMIC:.1f}；目标综合测评：{TARGET:.1f}",
        f"- 综合能力加分：{res.bonus_total:.0f} / 100"
        f"（科研 {res.l1_total.get('科研创新', 0):.0f}/60，"
        f"素质 {res.l1_total.get('素质能力', 0):.0f}/40）",
        f"- 综合测评成绩：**{total:.2f}**（学业贡献 {ACADEMIC * 0.7:.2f} + "
        f"加分贡献 {res.bonus_total * 0.3:.2f}）",
        f"- 距目标线：{total - TARGET:+.2f}；还需加分 {max(0.0, need - res.bonus_total):.1f}",
        "", "## 计分明细", "",
        md_table(res.selected[["rule_id", "cat_l2", "level", "award",
                               "points", "applied"]]),
        "", "## 规则提示", "",
    ]
    lines += [f"- {w}" for w in res.warnings] or ["- 无（所有勾选项都在额度内）"]
    lines += ["", "## 分项缺口", "",
              md_table(gap[["cat_l1", "cat_l2", "earned", "ceiling", "gap"]])]
    (OUT / "dashboard_summary.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"综合能力加分 {res.bonus_total:.0f}，综合测评 {total:.2f}，"
          f"距目标 {total - TARGET:+.2f}")
    for name in ["gap", "target", "timeline"]:
        print(f"→ {OUT / f'dashboard_{name}.png'}")
    print(f"→ {OUT / 'dashboard_summary.md'}")


if __name__ == "__main__":
    main()


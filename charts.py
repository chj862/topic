# -*- coding: utf-8 -*-
"""看板用到的三张图，抽出来给 app.py 和 make_report.py 共用。

统一在这里设置中文字体，避免"网页上看得到、导出图里是方框"。
"""

from __future__ import annotations

from pathlib import Path

import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent

# 中文字体：优先仓库自带 Noto（Linux / 云端），退到 Windows 系统字体
_BUNDLED = BASE / "fonts" / "NotoSansCJKsc-Regular.otf"
if _BUNDLED.exists():
    try:
        fm.fontManager.addfont(str(_BUNDLED))
        plt.rcParams["font.family"] = ["Noto Sans CJK SC", "DejaVu Sans"]
    except Exception:
        plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
else:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

STATUS_COLOR = {"已过期": "#cbd5e1", "即将截止": "#ef4444", "可报名": "#3b82f6"}


def fig_category_gap(gap: pd.DataFrame, l1_cap: dict) -> plt.Figure:
    """分项缺口：每个加分小类的已得 / 未拿到空间。"""
    order = gap.sort_values(["cat_l1", "ceiling"], ascending=[True, False])
    y = np.arange(len(order))
    fig, ax = plt.subplots(figsize=(6.4, 4.6))
    ax.barh(y, order["earned"], color="#3b82f6", alpha=0.9, label="已得")
    ax.barh(y, order["gap"], left=order["earned"], color="#e2e8f0",
            label="未拿到的空间（按每类最高一项）")
    for i, (e, c) in enumerate(zip(order["earned"], order["ceiling"])):
        ax.text(c + 0.4, i, f"{e:.0f}/{c:.0f}", va="center", fontsize=8, color="#475569")
    ax.set_yticks(y)
    ax.set_yticklabels([f"{r.cat_l1[:2]}｜{r.cat_l2}" for r in order.itertuples()], fontsize=9)
    ax.invert_yaxis()
    ax.set_xlabel("分值（灰 = 该类别理论最高）")
    ax.set_title("每个加分小类：已得 vs 可争取上限", fontsize=11)
    ax.legend(fontsize=8, loc="lower right")
    ax.grid(True, axis="x", alpha=0.25)
    fig.tight_layout()
    return fig


def fig_vs_target(academic: float, bonus: float, total: float, target: float) -> plt.Figure:
    """我 vs 目标线：一条进度轨道，学业贡献 + 加分贡献，虚线为目标。"""
    fixed = academic * 0.70
    bonus_part = bonus * 0.30
    fig, ax = plt.subplots(figsize=(6.4, 2.3))
    ax.barh(0, 100, height=0.34, color="#f1f5f9", zorder=1)
    ax.barh(0, fixed, height=0.34, color="#94a3b8", zorder=2,
            label="学业贡献（学业×70%）")
    ax.barh(0, bonus_part, left=fixed, height=0.34, color="#f59e0b", zorder=2,
            label="加分贡献（加分×30%）")
    ax.axvline(total, color="#111827", linewidth=1, zorder=3)
    ax.axvline(target, color="#ef4444", linestyle="--", linewidth=1.2, zorder=3)

    ax.text(fixed / 2, 0.28, f"学业贡献 {fixed:.1f}", ha="center",
            fontsize=8.5, color="#334155")
    ax.text(fixed + bonus_part / 2, -0.30, f"加分 {bonus_part:.1f}", ha="center",
            fontsize=8.5, color="#b45309")
    ax.text(total, 0.55, f"当前 {total:.2f}", ha="center", fontsize=8.5, color="#111827")
    ax.text(target, -0.30, f" 目标 {target:.1f}", ha="left", fontsize=8.5, color="#ef4444")

    if target > total:
        ax.annotate("", xy=(target, 0.85), xytext=(total, 0.85),
                    arrowprops=dict(arrowstyle="<->", color="#ef4444", lw=1))
        ax.text((total + target) / 2, 1.00, f"还差 {target - total:.2f}",
                ha="center", fontsize=8.5, color="#ef4444")

    ax.set_yticks([])
    ax.set_ylim(-0.75, 1.3)
    ax.set_xlim(0, 100)
    ax.set_xlabel("综合测评成绩（满分 100）")
    ax.grid(True, axis="x", alpha=0.25)
    ax.set_title(f"当前 {total:.2f} 分，目标 {target:.1f} 分", fontsize=11)
    fig.tight_layout()
    return fig


def fig_timeline(acts: pd.DataFrame, today) -> plt.Figure:
    """活动时间轴：横轴截止日，纵轴类别，颜色表示状态。

    同一类别同月有多个活动时做纵向抖动，只给"即将截止"的事件加标签——
    完整清单在页面表格里，图上不需要塞满字。
    """
    cats = acts["cat_l2"].unique().tolist()
    fig, ax = plt.subplots(figsize=(10, 4.4))
    for cat in cats:
        sub = acts[acts["cat_l2"] == cat].sort_values("deadline").reset_index(drop=True)
        offsets = (np.linspace(-0.2, 0.2, len(sub)) if len(sub) > 1 else np.array([0.0]))
        urgent = 0
        for off, (_, a) in zip(offsets, sub.iterrows()):
            y = cats.index(cat) + off
            ax.scatter(a["deadline"], y, s=46, color=STATUS_COLOR[a["status"]],
                       edgecolor="white", linewidth=0.8, zorder=3)
            if a["status"] == "即将截止":
                # 同类多个临期活动时上下错开，避免红字叠在一起
                ax.annotate(f"{a['name'][:10]}（{int(a['days_left'])}天）",
                            (a["deadline"], y), textcoords="offset points",
                            xytext=(0, 9 + 11 * urgent), fontsize=7.5,
                            ha="center", color="#b91c1c",
                            arrowprops=dict(arrowstyle="-", color="#fca5a5", lw=0.6)
                            if urgent else None)
                urgent += 1
    ax.axvline(pd.Timestamp(today), color="#ef4444", linestyle="--", linewidth=1.1)
    ax.text(pd.Timestamp(today), -0.85, "今天", color="#ef4444", fontsize=8.5, ha="center")
    ax.set_yticks(range(len(cats)))
    ax.set_yticklabels(cats, fontsize=9)
    ax.set_ylim(-1.05, len(cats) - 0.45)
    ax.set_xlabel("报名截止日")
    ax.grid(True, axis="x", alpha=0.25)
    handles = [plt.Line2D([0], [0], marker="o", linestyle="", color=c, label=s)
               for s, c in STATUS_COLOR.items()]
    ax.legend(handles=handles, fontsize=8, loc="upper center",
              bbox_to_anchor=(0.5, -0.2), ncol=3, frameon=False)
    ax.set_title("活动截止时间轴（按细则类别分组，红字 = 30 天内截止）", fontsize=11, pad=10)
    fig.autofmt_xdate()
    fig.tight_layout()
    return fig

# -*- coding: utf-8 -*-
"""加分计分引擎：把"我勾了哪些项"换算成综合测评成绩。

细则里真正容易算错的不是加法，而是三条约束：
  1. 每一小类只能申请一项  → 组内取最高分（rules.csv 的 group 列）
  2. 科研创新 ≤ 60 分、素质能力 ≤ 40 分
  3. 校级/院级奖励：科研 ≤ 9 分、素质 ≤ 6 分
  4. 综合测评成绩 = 学业成绩 × 70% + 综合能力加分 × 30%

这里只做确定性计算，不调用任何模型——分数必须可复现、可解释。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data"

L1_CAP = {"科研创新": 60, "素质能力": 40}
SCHOOL_CAP = {"科研创新": 9, "素质能力": 6}      # 校级/院级奖励上限
SCHOOL_LEVELS = {"校级", "院赛"}                  # 判定"校级/院级"的级别取值
TOTAL_CAP = 100

WEIGHT_ACADEMIC = 0.70
WEIGHT_BONUS = 0.30


def load_csv(name: str) -> pd.DataFrame:
    return pd.read_csv(DATA_DIR / name, encoding="utf-8-sig")


def load_rules() -> pd.DataFrame:
    return load_csv("rules.csv")


def load_activities() -> pd.DataFrame:
    return load_csv("activities.csv")


@dataclass
class ScoreResult:
    """一次计分的完整过程，便于在界面上逐条解释。"""

    selected: pd.DataFrame          # 组内胜出的加分项（含 applied 分值）
    group_max: pd.DataFrame         # 每个"只能申请一项"的组取到的最高分
    l1_raw: dict = field(default_factory=dict)
    school_raw: dict = field(default_factory=dict)
    l1_total: dict = field(default_factory=dict)
    bonus_total: float = 0.0
    warnings: list[str] = field(default_factory=list)


def rule_label(row: pd.Series) -> str:
    item = row["item"]
    if len(item) > 28:
        item = item[:28] + "…"
    level = "" if row["level"] in ("—", "") else f"｜{row['level']}"
    award = "" if row["award"] in ("—", "") else f"｜{row['award']}"
    pts = "待认定" if pd.isna(row["points"]) else f"{int(row['points'])} 分"
    return f"{row['rule_id']} {item}{level}{award}｜{pts}"


def score(achieved_ids, rules: pd.DataFrame, include_in_progress: bool = False) -> ScoreResult:
    """按细则算综合能力加分。

    参数
    ----
    achieved_ids : 已勾选（已完成）的 rule_id 集合
    include_in_progress : 演示用——把"进行中"也按已得算，观察上限如何生效
    """
    warnings: list[str] = []
    df = rules.dropna(subset=["points"]).copy()
    sel = df[df["rule_id"].isin(list(achieved_ids))].copy()

    if sel.empty:
        empty = sel.assign(applied=pd.Series(dtype=float)).reindex(
            columns=["rule_id", "cat_l1", "cat_l2", "item", "level", "award",
                     "points", "group", "applied"])
        return ScoreResult(selected=empty, group_max=empty,
                           l1_raw={}, school_raw={}, l1_total={}, bonus_total=0.0)

    # ① 每条规则在所属组内的排名：同组只取最高一项
    sel = sel.sort_values(["group", "points"], ascending=[True, False])
    sel["rank_in_group"] = sel.groupby("group").cumcount() + 1
    winners = sel[sel["rank_in_group"] == 1].copy()

    duplicates = sel[sel["rank_in_group"] > 1]
    for _, row in duplicates.iterrows():
        warnings.append(
            f"「{row['group']}」只能申请一项：{row['rule_id']}（{int(row['points'])} 分）"
            f"被同组更高分项目取代，不计入。"
        )

    # ② 校级/院级额度：超出部分不计入
    winners["is_school"] = winners["level"].isin(SCHOOL_LEVELS)
    winners["applied"] = winners["points"].astype(float)

    for l1 in L1_CAP:
        sub = winners[winners["cat_l1"] == l1]
        school = sub[sub["is_school"]]
        cap = SCHOOL_CAP[l1]
        if school["points"].sum() > cap:
            # 按分值从高到低保留，超出额度的项目不计入
            kept, used = [], 0.0
            for idx, row in school.sort_values("points", ascending=False).iterrows():
                if used + row["points"] <= cap:
                    kept.append(idx)
                    used += row["points"]
                else:
                    warnings.append(
                        f"校级/院级奖励在{l1}中最多计 {cap} 分："
                        f"{row['rule_id']}（{int(row['points'])} 分）超出额度，不计入。"
                    )
            for idx in school.index:
                if idx not in kept:
                    winners.loc[idx, "applied"] = 0.0

    # ③ 一级类别封顶
    l1_raw, school_raw, l1_total = {}, {}, {}
    for l1, cap in L1_CAP.items():
        sub = winners[winners["cat_l1"] == l1]
        raw = float(sub["points"].sum())
        applied = float(sub["applied"].sum())
        l1_raw[l1] = raw
        school_raw[l1] = float(sub[sub["is_school"]]["applied"].sum())
        if applied > cap:
            warnings.append(f"{l1}加分上限 {cap} 分，本次合计 {applied:.0f} 分，按上限计。")
            applied = float(cap)
        l1_total[l1] = applied

    bonus = min(sum(l1_total.values()), TOTAL_CAP)
    if sum(l1_total.values()) > TOTAL_CAP:
        warnings.append(f"综合能力加分上限 {TOTAL_CAP} 分。")

    return ScoreResult(
        selected=winners.sort_values(["cat_l1", "cat_l2", "applied"],
                                     ascending=[True, True, False]),
        group_max=winners[["rule_id", "group", "cat_l1", "cat_l2", "item",
                           "level", "award", "points", "applied"]],
        l1_raw=l1_raw,
        school_raw=school_raw,
        l1_total=l1_total,
        bonus_total=bonus,
        warnings=warnings,
    )


def comprehensive(academic_score: float, bonus_total: float) -> float:
    """综合测评成绩 = 学业成绩 × 70% + 综合能力加分 × 30%。"""
    return academic_score * WEIGHT_ACADEMIC + bonus_total * WEIGHT_BONUS


def bonus_needed(academic_score: float, target: float) -> float:
    """达到目标综合测评成绩所需的综合能力加分（可能为 0 或超过 100）。"""
    need = (target - academic_score * WEIGHT_ACADEMIC) / WEIGHT_BONUS
    return max(0.0, need)


def category_gap(result: ScoreResult, rules: pd.DataFrame) -> pd.DataFrame:
    """分项缺口：每个二级类别已得多少、还能争取多少（按组内最高一项计）。"""
    pts = rules.dropna(subset=["points"])
    ceiling = (pts.groupby(["cat_l1", "cat_l2", "group"])["points"].max()
                  .groupby(level=[0, 1]).sum().rename("ceiling").reset_index())

    earned = (result.group_max.groupby(["cat_l1", "cat_l2"])["applied"].sum()
              .rename("earned").reset_index())

    out = ceiling.merge(earned, on=["cat_l1", "cat_l2"], how="left").fillna({"earned": 0.0})
    out["gap"] = out["ceiling"] - out["earned"]
    out["fill_rate"] = out.apply(
        lambda r: 0.0 if r["ceiling"] == 0 else r["earned"] / r["ceiling"], axis=1)
    return out.sort_values(["cat_l1", "ceiling"], ascending=[True, False]).reset_index(drop=True)


def activity_status(activities: pd.DataFrame, today) -> pd.DataFrame:
    """按截止日给活动打状态：已过期 / 即将截止（30 天内）/ 可报名。"""
    df = activities.copy()
    df["deadline"] = pd.to_datetime(df["deadline"])
    today = pd.Timestamp(today).normalize()
    days = (df["deadline"] - today).dt.days
    df["days_left"] = days
    df["status"] = "可报名"
    df.loc[days < 0, "status"] = "已过期"
    df.loc[(days >= 0) & (days <= 30), "status"] = "即将截止"
    return df.sort_values("deadline").reset_index(drop=True)

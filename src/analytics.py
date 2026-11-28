"""Read-only adapters for the audited research outputs shown in the dashboard."""
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1] / "research" / "outputs"
SAMPLE_N = 25
AGGREGATE = "survey_analysis/survey_structured_long.csv"
MICRO = "microdata_analysis/descriptive_margins_q1_q8.csv"
GROWTH = "phase13/growth_q19_q23_aggregate.csv"
POLICY = "phase13/policy_score_by_category_new.csv"
QUESTION_TITLES = {
    3: "获取综测规则的信息渠道", 4: "为加分主动参项的频率", 7: "项目开展期间每周投入",
    8: "单个项目从准备到结束的时长", 9: "额外费用类型", 10: "加分与投入相比是否划算",
    12: "获取优质项目机会的难度", 13: "参加优质项目所需资源", 14: "因资源短缺而放弃机会",
    15: "缺少的资源", 16: "项目机会差异感知", 17: "可能影响项目机会的因素",
    25: "评价项目价值时看重的成长维度", 26: "高加分但能力提升有限时的参与意愿",
    27: "参加项目的主要目的", 28: "重加分轻学习的看法", 29: "无加分但有成长空间时的参与意愿",
    30: "过度追求加分倾向", 31: "重结果、轻过程感知", 32: "评价机制可能产生的问题",
    33: "加分规则透明度感知", 34: "加强核验的必要性", 35: "改革诉求",
}
MICRO_QUESTIONS = {3, 4, 7, 8}
GROWTH_NAMES = {19: "实践 · 解决实际问题", 20: "团队 · 沟通协作", 21: "自我管理 · 持续投入",
                22: "成果 · 就业或升学", 23: "总体长期成长价值"}
GROWTH_VALUE_OPTIONS = ("专业知识提升", "实践能力提升", "沟通协作能力", "创新思维与科研能力")
FOOTNOTES = {
    3: "保留已审计的一份互斥逻辑冲突。选择率用于描述这批答卷。",
    9: "记录费用类型。具体金额缺失，无法核算每百元收益。",
    14: "Q14 和 Q15 仅有汇总。缺少逐份答卷，无法核对放弃经历与所缺资源的对应关系。",
    15: "沿用报告的全题有效分母，不能解释为曾因缺少资源而放弃者的比例。",
    25: "只显示四个与五维主题相关的选项。科研和创新为同一选项，选择率表示价值偏好。",
    27: "保留原报告记录。部分题的报告选项选择数超出题面上限，结果按实际勾选描述。",
    35: "保留原报告记录。部分题的报告选项选择数超出题面上限，结果按实际勾选描述。",
}


@dataclass(frozen=True)
class ChartData:
    title: str
    frame: pd.DataFrame
    source: str
    method: str
    unit: str = "%"


def _read(path: str) -> pd.DataFrame:
    return pd.read_csv(ROOT / path, encoding="utf-8-sig")


def _rates(frame: pd.DataFrame, *, exclusive: bool = False) -> pd.DataFrame:
    numbers = frame[["count", "n", "value"]]
    if (frame.empty or numbers.isna().any().any() or not frame["label"].fillna("").str.strip().all()
            or not frame["n"].between(1, SAMPLE_N).all()
            or not (frame["count"].between(0, frame["n"])).all()
            or not (frame["count"] % 1 == 0).all() or not (frame["n"] % 1 == 0).all()
            or not (frame["value"].sub(100 * frame["count"] / frame["n"]).abs() <= 0.011).all()):
        raise ValueError("研究产物缺项或比例与人数不一致。")
    if exclusive and (frame["n"].nunique() != 1 or frame["count"].sum() != frame["n"].iloc[0]):
        raise ValueError("单选人数总和与有效分母不一致。")
    return frame


def question_chart(number: int) -> ChartData:
    path = MICRO if number in MICRO_QUESTIONS else AGGREGATE
    raw = _read(path)
    rows = raw.loc[raw["q_no"] == number]
    if number in MICRO_QUESTIONS:
        frame = rows[["option", "n", "denominator", "pct"]].set_axis(["label", "count", "n", "value"], axis=1)
        multi = number == 3
        source = f"真实调查 · 第十二阶段逐份答卷的现成边缘统计 · Q{number}"
    else:
        frame = rows[["option", "count", "n_valid", "pct_recomputed"]].set_axis(
            ["label", "count", "n", "value"], axis=1)
        multi = not rows.empty and rows["q_type"].eq("多选题").all()
        source = f"真实调查 · 第十一阶段问卷星默认报告汇总 · Q{number}"
    _rates(frame, exclusive=not multi)
    if number == 25:
        frame = frame.set_index("label").reindex(GROWTH_VALUE_OPTIONS).reset_index()
        _rates(frame)
    n = int(frame["n"].iloc[0])
    if frame["n"].nunique() != 1:
        raise ValueError("同题选项使用了不同的有效分母。")
    method = ("多选选择率为每项人数除以该题有效人数，合计可超过 100%。" if multi
              else "单选比例为每项人数除以该题有效人数。")
    note = FOOTNOTES.get(number, "")
    return ChartData(QUESTION_TITLES[number], frame, source,
                     f"样本 N={SAMPLE_N}，本题有效 n={n}，缺失 {SAMPLE_N - n}。{method} {note}".strip())


def growth_chart() -> ChartData:
    rows = _read(GROWTH)
    if len(rows) != len(GROWTH_NAMES) or set(rows["q_no"]) != set(GROWTH_NAMES):
        raise ValueError("成长汇总缺少已核验题目。")
    frame = rows.assign(label=rows["q_no"].map(GROWTH_NAMES))[["label", "agree_count", "n_valid", "agree_pct"]]
    frame = _rates(frame.set_axis(["label", "count", "n", "value"], axis=1))
    return ChartData("成长经历自评", frame, "真实调查 · 第十三阶段复用问卷星汇总 · Q19–Q23",
                     "样本 N=25。每题有效分母见图；同意率为同意与非常同意人数之和除以该题有效人数。横断面自评。")


def policy_chart() -> ChartData:
    rows = _read(POLICY)
    if (rows["count"].isna().any() or (rows["count"] < 0).any()
            or (rows["count"] % 1 != 0).any() or rows.loc[rows["count"] > 0, "max"].isna().any()):
        raise ValueError("政策统计缺少有效规则条数或列示分值。")
    frame = rows.loc[rows["count"] > 0, ["category", "count", "max"]].set_axis(
        ["label", "n", "value"], axis=1)
    if frame.empty:
        raise ValueError("没有可展示的政策数值。")
    total = int(frame["n"].sum())
    empty = "、".join(rows.loc[rows["count"] == 0, "category"])
    note = f"缺失数值类别：{empty}。" if empty else ""
    return ChartData("各类别最高列示分值", frame, "政策数据 · 第十三阶段新版规则汇总 · 会计学院 2025 级修订草案",
                     f"按现有汇总的数值条目统计，共 {total} 条；各类别条数见图。取各类列示分值最大值，含原汇总中有数值的待复核条目。{note}"
                     "列示分值不等同于学生活动实际获分，也不能解释为投入效率。", "分")

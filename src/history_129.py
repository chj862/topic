"""Aggregate-only December survey snapshot. No connection to the live store."""

import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from src.analytics import ChartData

SOURCE = "问卷星逐份答卷汇总 · 2026-12-22 · 按题统计"
EXTRA = {
    "hours": (
        "每周投入与划算感",
        "Q7 × Q10 · 各组认为比较或非常划算的比例。排除5份不清楚加分情况的回答。各组比例没有随投入时长单调变化。",
    ),
    "res": (
        "资源障碍热力图",
        "Q12 × Q14 × Q15 · 仅统计115份曾受阻答卷。按机会获取难度分组，颜色表示组内提及率，可多选。较困难两组仅7份和10份。",
    ),
    "G": (
        "加分回报与成长四象限",
        "Q10 × Q23 · 排除5份不清楚加分情况的回答。28份认可成长但未明确认为划算，23份认为划算却未明确认可成长。",
    ),
    "W": (
        "两种项目的参与意愿",
        "Q26 × Q29 · 74份对两种项目都表示愿意。两道题独立作答，不能据此推断二选一的偏好。",
    ),
    "mot": (
        "升学动机与高加分项目意愿",
        "Q27 × Q26 · 按是否勾选增加保研或升学竞争力分组。面对高加分、能力提升有限的项目，两组愿意参与的比例相差约2.8个百分点。",
    ),
    "grade": (
        "各年级对重加分轻成长的感知",
        "Q1 × Q30 · 各组认为这一倾向比较明显或非常明显的比例。其他组仅9份。",
    ),
    "growth": (
        "成长经历自评",
        "Q18–Q23 · 选择同意或非常同意的比例。Q18正向回答为零，需复核原始编码。",
    ),
}


def load():
    return json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf8"))


def chart(d, key):
    if isinstance(key, int):
        title, n, counts, multi = d["T"][key - 1]
        rows = [(label, count, n) for label, count in counts]
        method = f"分母 {n} 份。" + (
            "多选题，合计可超过100%。" if multi else "单选题。"
        )
        if key in (3, 5, 9, 32):
            method += f"本题排除{129-n}份互斥选项冲突答卷。"
        method += {
            9: "冲突过半，不宜推断费用负担。",
            15: "排除Q14回答从未的14份。",
            18: "正向回答为零，待复核。",
        }.get(key, "")
    else:
        title, method = EXTRA[key]
        rows = d[key]
    frame = pd.DataFrame(rows, columns=["label", "count", "n"])
    frame["value"] = (100 * frame["count"] / frame["n"]).round(1)
    return ChartData(title, frame, SOURCE, method)


def matrix(d, key):
    if key == "res":
        x = ["教师指导", "团队", "经费", "时间", "技能", "信息"]
        y = [f"{k}（{n}份）" for k, n, *_ in d[key]]
        cells = [[(c, n) for c in counts] for _, n, *counts in d[key]]
    else:
        x, y = (
            (["认可成长", "未明确认可成长"], ["认为划算", "未明确认为划算"])
            if key == "G"
            else (
                ["愿选无加分成长项目", "未明确愿选该项目"],
                ["愿选高加分低成长项目", "未明确愿选该项目"],
            )
        )
        values = d[key]
        cells = [[(c, sum(values)) for c in values[i : i + 2]] for i in (0, 2)]
    fig = go.Figure(
        go.Heatmap(
            x=x,
            y=y,
            z=[[100 * c / n for c, n in row] for row in cells],
            text=[[f"{c}/{n}<br>{100*c/n:.1f}%" for c, n in row] for row in cells],
            texttemplate="%{text}",
            hovertemplate="%{y} · %{x}<br>%{text}<extra></extra>",
            colorscale=["#F1F8F7", "#12695E"],
            showscale=False,
            zmin=0,
            zmax=100,
            xgap=3,
            ygap=3,
        )
    )
    fig.update_yaxes(autorange="reversed", automargin=True)
    fig.update_xaxes(automargin=True)
    fig.update_layout(
        height=380 if key == "res" else 285, margin=dict(l=4, r=4, t=8, b=5)
    )
    return fig

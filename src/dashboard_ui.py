"""Presentation overview and compact record details for the Streamlit dashboard."""
from __future__ import annotations

import streamlit as st

from src import analytics

HOME = "首页"
MODULES = (
    ("① 个人推免进度", "核对资格条件、当前加分和综合测评。"),
    ("② 加分项目管理", "登记成果、跟进审核、查看计分说明。"),
    ("③ 活动时间轴", "管理报名状态和截止日期。"),
    ("④ AI 智能助手", "查询细则，查阅引用的文件和页码。"),
    ("⑤ 政策与规则中心", "按年级查政策，核对版本、原文和待复核条目。"),
    ("⑥ 数据分析中心", "按四个维度查看 25 份问卷的既有统计。"),
)
NAV_KEY = "dashboard_page"


def open_page(label: str) -> None:
    st.session_state[NAV_KEY] = label


def _findings():
    roi = analytics.question_chart(10)
    channels = analytics.question_chart(3)
    growth = analytics.growth_chart()
    incentives = analytics.question_chart(30)

    def finding(dimension, chart, labels, statement):
        rows = chart.frame.set_index("label").loc[list(labels)]
        count = int(rows["count"].sum())
        n = int(rows["n"].iloc[0])
        return dimension, statement, count, n, chart.source

    return (
        finding("项目投入产出", roi, ("非常划算", "比较划算"), "认为加分与投入相比非常或比较划算"),
        finding("资源与机会公平", channels, ("同学、社团或学生组织",), "选择同学、社团或学生组织作为信息渠道"),
        finding("长期成长价值", growth, ("实践 · 解决实际问题",), "同意或非常同意项目提升了解决实际问题的能力"),
        finding("制度激励与行为异化", incentives, ("比较明显", "非常明显"), "感知过度追求加分的倾向比较或非常明显"),
    )


def render() -> None:
    st.header("项目总览")
    st.write("面向会计学院 2025 级推免场景的课程看板，汇集个人进度、政策查阅和问卷研究。")

    st.subheader("功能入口")
    for offset in range(0, len(MODULES), 3):
        for column, (label, description) in zip(st.columns(3), MODULES[offset:offset + 3]):
            with column:
                st.button(label[2:], key=f"open_module_{label[0]}", on_click=open_page,
                          args=(label,), width="stretch", help=description)

    st.subheader("四维研究发现")
    st.caption("25 份真实问卷的描述性结果，仅反映本次样本。调查比例不参与个人计分。")
    try:
        findings = _findings()
    except (OSError, KeyError, ValueError):
        st.info("部分研究汇总暂不可用，可在数据分析中心查看仍可读取的指标。")
        return
    for offset in range(0, len(findings), 2):
        for column, (dimension, statement, count, n, source) in zip(st.columns(2), findings[offset:offset + 2]):
            with column, st.container(border=True):
                st.metric(dimension, f"{100 * count / n:g}%")
                st.write(statement)
                st.caption(f"{source} · 有效 n={n} · {count}/{n} 人")
    st.caption("Q18 同意档缺失，未纳入成长自评摘要。缺少实际获分与精确投入，无法计算投入效率。")
    st.button("查看四维分析", key="home_analytics", on_click=open_page, args=(MODULES[-1][0],))


def record_details(rows: list[dict], title_column: str, key: str) -> None:
    """Give narrow screens an alternative to horizontally scrolling a grid."""
    with st.expander("逐条查看"):
        index = st.selectbox("选择记录", list(range(len(rows))), key=key,
                             format_func=lambda i: f"{i + 1}. {rows[i][title_column]}")
        for field, value in rows[index].items():
            st.text(f"{field}：{value}")


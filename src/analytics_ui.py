"""Four-dimension research views in the existing Streamlit dashboard."""
from html import escape
from textwrap import wrap

import plotly.graph_objects as go
import streamlit as st

from src import analytics as data

DIMENSIONS = {
    "项目投入产出": [7, 8, 9, 10, "policy"],
    "资源与机会公平": [3, 12, 13, 14, 15, 16, 17],
    "长期成长价值": ["growth", 25],
    "制度激励与行为异化": [4, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 16],
}
LIMITS = {
    "项目投入产出": "投入效率不可计算。逐份数据缺少实际获分、精确工时与费用，划算感仅来自 Q10 的自评。",
    "资源与机会公平": "导师、团队、经费和信息均为自报。缺少客观资源可及性及 Q9–Q35 的逐份数据，不能推断因素造成机会差异。",
    "长期成长价值": "实践与协作有自评数据。专业知识题 Q18 原报告缺少同意档，原因未核实；科研和创新仅有合并的价值偏好项。缺少五维前后测量。",
    "制度激励与行为异化": "参与动机和公平感知均为自报；没有纵向行为观察。第十三阶段的探索性检验未发现经 Holm 校正后显著的关系。",
}


def figure(chart: data.ChartData) -> go.Figure:
    rows = chart.frame
    rates = chart.unit == "%"
    labels = ["<br>".join(escape(line) for line in wrap(label, width=16)) for label in rows["label"]]
    counts = (list(zip(rows["label"], rows["count"], rows["n"])) if rates
              else list(zip(rows["label"], rows["n"])))
    suffix = "%" if rates else " 分"
    hover = ("%{customdata[0]}<br>%{customdata[1]}/%{customdata[2]} 人 · %{x:g}%"
             if rates else "%{customdata[0]}<br>数值条目 %{customdata[1]} 条 · %{x:g} 分")
    fig = go.Figure(go.Bar(x=rows["value"], y=labels, orientation="h", customdata=counts,
                           text=[f"{value:g}{suffix}" for value in rows["value"]],
                           textposition="auto", marker_color="#167D72" if rates else "#53659E",
                           hovertemplate=hover + "<extra></extra>"))
    fig.update_xaxes(title="比例（%）" if rates else "列示分值（分）",
                     range=[0, 105] if rates else None, rangemode="tozero", fixedrange=True)
    fig.update_yaxes(autorange="reversed", automargin=True, fixedrange=True)
    fig.update_layout(height=max(280, 52 * len(rows) + 82), margin=dict(l=6, r=12, t=10, b=45),
                      font=dict(size=12), showlegend=False)
    return fig


def render() -> None:
    st.subheader("数据分析中心")
    st.caption("真实调查共 25 份。逐份答卷覆盖 Q1–Q8，默认报告覆盖 Q1–Q35。页面不展示模拟数据。")
    dimension = st.radio("研究维度", list(DIMENSIONS), key="analytics_dimension")
    st.info(LIMITS[dimension])
    names = {**data.QUESTION_TITLES, "growth": "成长经历自评", "policy": "各类别最高列示分值（政策）"}
    selected = st.selectbox("查看指标", DIMENSIONS[dimension], format_func=names.__getitem__,
                            key=f"analytics_chart_{list(DIMENSIONS).index(dimension)}")
    try:
        if selected == "growth":
            chart = data.growth_chart()
        elif selected == "policy":
            chart = data.policy_chart()
        else:
            chart = data.question_chart(selected)
        st.markdown(f"#### {chart.title}")
        st.caption(chart.source)
        st.caption(chart.method)
        st.plotly_chart(figure(chart), width="stretch", config={"displayModeBar": False})
        with st.expander("查看图表数值"):
            for row in chart.frame.itertuples(index=False):
                denominator = f"{row.count}/{row.n} 人" if chart.unit == "%" else f"{row.n} 条规则"
                st.text(f"{row.label}：{row.value:g}{chart.unit} · {denominator}")
    except (OSError, KeyError, ValueError):
        st.warning("当前指标缺少完整且可核对的研究产物，暂无法展示。")


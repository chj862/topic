"""Four-dimension research views in the existing Streamlit dashboard."""
from html import escape
from textwrap import wrap

import plotly.graph_objects as go
import streamlit as st

from src import analytics as data
from src import history_129 as history
from src import research_store as store

APP_METRICS = {
    "项目投入产出": ("有效成果记录数", "项目类型 · 登记人数", "项目平均投入 · 小时",
                   "每项目平均实际认定分 · 学生自报", "至少完成一项自报活动"),
    "资源与机会公平": (store.RULE_CHANNEL_METRIC, "至少一个项目获得资源支持"),
    "长期成长价值": (store.GROWTH_NOTE_METRIC, store.GROWTH_THEME_METRIC,
                  *(f"{label}自评 · 1–5 分" for label in store.GROWTH_KEYWORDS)),
    "制度激励与行为异化": ("至少一个项目受加分激励",),
}

APP_METHODS = {
    "有效成果记录数": "分母是至少登记一项有效成果的参与者；图中为成果条数。",
    "项目类型 · 登记人数": "分母是登记活动的参与者；按类别去重，多类别可重复计入。",
    store.RULE_CHANNEL_METRIC: "分母是填写过渠道的参与者；同一渠道按人去重，可多选。",
    store.GROWTH_NOTE_METRIC: "分母是登记有效成果的参与者；图中为共享成长反馈人数。",
    store.GROWTH_THEME_METRIC: "分母是有主题编码反馈的参与者；按关键词归类，按人去重，可匹配多个主题。页面仅展示分类汇总。",
}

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
    hover = ("%{customdata[0]}<br>%{customdata[1]}/%{customdata[2]} 份 · %{x:g}%"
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


APP_STATUS_MESSAGES = {
    "no_sample": "尚无有效动态研究样本。",
    "no_answers": "当前指标暂无有效填写数据。",
    "insufficient": "有效样本不足，暂不支持统计。",
    "privacy_protected": "已触发小样本隐私保护。为避免识别个人，隐藏人数、分组和图表。",
    "error": "数据处理或汇总异常，请稍后刷新。",
}


def render_app_metric(dimension, title):
    try:
        state, snapshot = store.refresh_snapshot()
    except Exception:
        st.warning(APP_STATUS_MESSAGES["error"])
        return
    if snapshot is None:
        message = {
            "disabled": "App 研究采集当前关闭。个人成果答案仍按个人业务记录保存。",
            "unavailable": APP_STATUS_MESSAGES["error"],
            "privacy_hold": "已触发小样本隐私保护。本次更新尚未达到隐私发布门槛。",
        }
        st.info(message.get(state, APP_STATUS_MESSAGES["error"]))
        return
    refreshed, summary = snapshot
    st.caption(f"来源为 App 授权研究记录 · 经核实的会计学院 2025 级本科生 · 更新于 {refreshed}（UTC）")
    coverage = summary.get("coverage")
    if not coverage:
        st.warning(APP_STATUS_MESSAGES["error"])
        return
    if coverage["n"] is not None:
        st.caption(f"经核实且有效授权的核心样本：{coverage['n']} 人。")
    if coverage["status"] != "ready":
        st.info(APP_STATUS_MESSAGES.get(coverage["status"], APP_STATUS_MESSAGES["error"]))
        return
    metrics = summary["metrics"]
    if title in (store.RULE_CHANNEL_METRIC, store.GROWTH_NOTE_METRIC):
        slices = {axis: {label: items for label, items in groups.items() if title in items}
                  for axis, groups in summary.get("achievement_breakdowns", {}).items()}
        axes = [axis for axis, groups in slices.items() if groups]
        if axes:
            axis = st.selectbox("统计口径", ["全部", *axes], key=f"app_axis_{dimension}")
            if axis != "全部":
                group = st.selectbox(axis, list(slices[axis]), key=f"app_slice_{dimension}_{axis}")
                metrics = slices[axis][group]
    item = metrics.get(title)
    if not item:
        status = summary.get("metric_status", {}).get(title, "error")
        if status == "no_answers":
            st.caption("该指标有效填写人数：0 人。")
        st.info(APP_STATUS_MESSAGES.get(status, APP_STATUS_MESSAGES["error"]))
        return
    st.caption(f"有效样本 n={item['n']} 人。{APP_METHODS.get(title, '分母是有对应有效自报的参与者。')}")
    values = item["values"]
    fig = go.Figure(go.Bar(x=list(values.values()), y=list(values), orientation="h", marker_color="#167D72"))
    fig.update_xaxes(title="成果条数" if title == "有效成果记录数" else "人数", rangemode="tozero", dtick=1)
    fig.update_yaxes(autorange="reversed", automargin=True)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def render() -> None:
    st.subheader("数据分析中心")
    dimension = st.radio("研究维度", list(DIMENSIONS), key="analytics_dimension")
    names = {**data.QUESTION_TITLES, "growth": "成长经历自评", "policy": "各类别最高列示分值（政策）"}
    source = st.radio("数据来源", ["历史问卷与政策", "App 授权研究记录"], horizontal=True)
    if source == "App 授权研究记录":
        st.info(LIMITS[dimension])
        title = st.selectbox("查看指标", APP_METRICS[dimension], key=f"app_metric_{dimension}")
        render_app_metric(dimension, title)
        return
    st.caption("历史问卷共回收129份（11月26日25份、12月22日104份），按题处理冲突。仅描述样本自评，不代表全校或实际长期变化。")
    extras = {
        "项目投入产出": ["hours", 6, 11],
        "资源与机会公平": ["res", 1, 2, 5],
        "长期成长价值": ["G", *range(18, 25)],
        "制度激励与行为异化": ["W", "mot", "grade"],
    }
    try:
        snapshot = history.load()
        st.info({
            "项目投入产出": "未采集项目实际得分和精确工时，不能据此计算每小时得分。",
            "资源与机会公平": "资源短缺为自报经历，无法推断获得机会的实际概率。",
            "长期成长价值": "成长为主观自评。专业知识题Q18正向回答为零，编码待复核。",
            "制度激励与行为异化": "参与意愿和制度感知不能用于认定个人行为。",
        }[dimension])
        with st.expander("统计口径与答卷复核"):
            st.write("Q3、Q5、Q9、Q32分别排除8、7、77、7份互斥选项冲突回答，仅影响对应题。Q15只计曾受阻者。")
            st.write("四格图以正向两档为肯定，其余含中立和视情况而定。两组整卷答案相同，未据此认定重复提交。每组仅留一份时，两种项目均愿参加的比例从74/129降至72/127。")
        names.update({i: row[0] for i, row in enumerate(snapshot["T"], 1)})
        names.update({k: v[0] for k, v in history.EXTRA.items()})
        selected = st.selectbox("查看指标", extras[dimension] + DIMENSIONS[dimension],
                                format_func=names.__getitem__,
                                key=f"analytics_chart_{list(DIMENSIONS).index(dimension)}")
        if selected in ("res", "G", "W"):
            title, method = history.EXTRA[selected]
            st.markdown(f"#### {title}")
            st.caption(history.SOURCE)
            st.caption(method)
            st.plotly_chart(history.matrix(snapshot, selected), width="stretch", config={"displayModeBar": False})
            return
        chart = data.policy_chart() if selected == "policy" else history.chart(snapshot, selected)
        st.markdown(f"#### {chart.title}")
        st.caption(chart.source)
        st.caption(chart.method)
        st.plotly_chart(figure(chart), width="stretch", config={"displayModeBar": False})
        with st.expander("查看图表数值"):
            for row in chart.frame.itertuples(index=False):
                denominator = f"{row.count}/{row.n} 份" if chart.unit == "%" else f"{row.n} 条规则"
                st.text(f"{row.label}：{row.value:g}{chart.unit} · {denominator}")
    except (OSError, KeyError, ValueError):
        st.warning("当前指标缺少完整且可核对的研究产物，暂无法展示。")


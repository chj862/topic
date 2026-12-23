"""Read-only visualization of the audited Phase 15 aggregate artifacts."""
from pathlib import Path
import json
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1] / "research" / "phase15_competition_analysis"
SECTIONS = {
    "1 综合概览": [],
    "2 竞赛参与与价值评价": ["推免意愿", "参与意愿交叉", "综合价值", "推荐意愿", "无加分意愿", "参赛清单", "最近完成竞赛"],
    "3 时间投入与经济成本": ["Q5_short", "Q5_long", "每周时间", "累计工时", "经济成本"],
    "4 实际加分与投入产出": ["综测分档自报", "推免分档自报", "加分划算感", "主观加分与价值"],
    "5 能力成长与长期价值": ["七项能力成长", "综合价值"],
    "6 资源获取与机会公平": ["资源难度与需求", "资源难度", "所需资源", "获得资源"],
    "7 八类竞赛综合评价": [],
}
GROWTH = ["专业知识", "科研创新", "实践解题", "数据与技术", "协作表达", "时间管理", "就业升学"]
LEVELS = ["没有提升", "提升较小", "一般", "提升较大", "提升非常大"]
COLORS = ["#D4E5E2", "#ACCDC7", "#79AFA7", "#398E84", "#087F76"]
LABELS = {"Q5_short": "Q5_short · 短周期独立题", "Q5_long": "Q5_long · 长周期独立题",
          "综测分档自报": "综测加分档位（自报）", "推免分档自报": "推免加分档位（自报）"}

def load():
    names = {"desc": "专项问卷描述性统计.csv", "valid": "变量级有效样本量.csv",
             "cross": "专项问卷交叉分析.csv", "resources": "资源热力图单元.csv",
             "growth": "能力指标.csv"}
    data = {key: pd.read_csv(ROOT / name) for key, name in names.items()}
    data["summary"] = json.loads((ROOT / "public_summary.json").read_text(encoding="utf8"))
    return data

def metrics(d):
    return d["summary"]

def positive(d, field, choices, denominator_choices=None):
    rows = d["desc"].loc[d["desc"]["变量"] == field]
    n = int(rows["有效分母"].iloc[0]) if denominator_choices is None else int(rows.loc[~rows["选项"].isin(denominator_choices), "人数"].sum())
    count = int(rows.loc[rows["选项"].isin(choices), "人数"].sum())
    return count, n

def heatmap(table, x, y, value, denominator, title):
    z = table.pivot(index=y, columns=x, values=value)
    n = table.pivot(index=y, columns=x, values=denominator).reindex_like(z)
    fig = go.Figure(go.Heatmap(x=z.columns, y=z.index, z=z.values, customdata=n.values,
                              text=z.values, texttemplate="%{text}", colorscale=COLORS,
                              hovertemplate="%{y} · %{x}<br>%{z} 人 / 行分母 %{customdata}<extra></extra>"))
    fig.update_layout(title=title, height=max(340, 45 * len(z.index) + 150))
    return fig

def chart(d, key):
    desc = d["desc"]
    if key == "七项能力成长":
        fig = go.Figure()
        for level, color in zip(LEVELS, COLORS):
            rows = desc.loc[(desc["变量"].isin(GROWTH)) & (desc["选项"] == level)].set_index("变量")
            counts = rows["人数"].reindex(GROWTH, fill_value=0)
            denom = d["growth"].set_index("能力")["有效n"].reindex(GROWTH)
            fig.add_bar(name=level, y=GROWTH, x=counts, orientation="h", marker_color=color,
                        customdata=denom, hovertemplate="%{y} · %{fullData.name}<br>%{x}/%{customdata} 人<extra></extra>")
        fig.update_layout(barmode="stack", height=390, legend=dict(orientation="h", y=-.2))
        caption = "七项自评分别统计 · 每项有效 n=" + "、".join(map(str, d["growth"]["有效n"]))
    elif key in ("参与意愿交叉", "主观加分与价值"):
        a, b = ("推免意愿", "无加分意愿") if key == "参与意愿交叉" else ("加分划算感", "综合价值")
        table = d["cross"].loc[(d["cross"]["行变量"] == a) & (d["cross"]["列变量"] == b)]
        n = int(table["配对分母"].iloc[0])
        fig = heatmap(table, "列选项", "行选项", "单元人数", "行分母", "")
        caption = f"配对有效 n={n} · 色块人数，悬浮显示行分母。含条件性及未知回答类别。"
    elif key == "资源难度与需求":
        table = d["resources"]
        n = int(table.groupby("难度")["分母"].first().sum())
        fig = heatmap(table, "资源需求", "难度", "人数", "分母", "")
        caption = f"有效 n={n} · 多选需求，色块人数，悬浮显示难度组分母。"
    else:
        table = desc.loc[desc["变量"] == key].copy()
        n = int(table["有效分母"].iloc[0])
        fig = go.Figure(go.Bar(x=table["人数"], y=table["选项"], orientation="h",
                               text=table["比例"].map(lambda v: f"{v:.0%}"), textposition="auto",
                               marker_color="#087F76", customdata=table[["有效分母", "比例"]].values,
                               hovertemplate="%{y}<br>%{x}/%{customdata[0]} 人 · %{customdata[1]:.1%}<extra></extra>"))
        fig.update_layout(height=max(220, 40 * len(table) + 80))
        fig.update_yaxes(autorange="reversed", automargin=True)
        caption = f"有效填写 n={n} · " + ("多选，每项占本题答卷人数，合计可超过100%。" if table["类型"].iloc[0] == "多选" else "单选，按原始选项计数。")
    fig.update_layout(template="plotly_white", font=dict(color="#333333", size=12),
                      margin=dict(l=8, r=16, t=10, b=45), colorway=COLORS)
    fig.update_xaxes(automargin=True)
    return fig, caption

def detail(section, d):
    m = metrics(d)
    if section.startswith("2"):
        for name, label, opts, excluded in [
            ("综合价值", "认为值得参赛", ["非常值得", "比较值得"], ["暂时无法判断"]),
            ("无加分意愿", "无加分仍愿参赛", ["非常愿意", "比较愿意"], None),
            ("推荐意愿", "愿意推荐", ["非常推荐", "比较推荐"], None)]:
            a, b = positive(d, name, opts, excluded)
            st.metric(label, f"{a}/{b}", help=f"{a/b:.1%} · 有效判断分母")
        st.caption(f"Q2、Q3分别描述；{m['total']-m['consistent']}份不一致不参与竞赛归属比较。")
    elif section.startswith("3"):
        st.write("Q5误拆成两道必答题。短周期和长周期分别统计有效 n=50。C档成为题干，完整周期无法推断。")
        st.caption("每周投入中位数所在档为5至不足10小时；累计工时及经济成本保留原始区间与未知值。")
    elif section.startswith("4"):
        st.metric("Q16/Q17冲突答卷", m["conflict"])
        st.metric("综测区间估算候选", m["general"])
        st.metric("推免区间估算候选", m["recommendation"])
        st.caption("Q16和Q17独立自报；36份C级不得用于实际加分关联分析。候选未经学院核实，精确效率有效 n=0。")
    elif section.startswith("5"):
        growth=d["growth"].set_index("能力")
        practical=growth.loc["实践解题"]
        st.write(f"七项能力中位数等级：{'、'.join(str(int(n)) for n in growth['中位数等级'])}。实践解题正向自评 {int(practical['正向人数'])}/{int(practical['有效n'])}。")
        st.caption("仅反映自评体验。非C级的一侧正值与成长配对仅13份和8份；分档样本1–4人，不作关联图排名。")
    elif section.startswith("6"):
        for opt in ["经费支持", "专业培训或辅导", "数据及资料获取渠道"]:
            a, b = positive(d, "所需资源", [opt])
            st.metric(opt, f"{a}/{b}")
        st.caption("资源需求与获得分别自报；比例不能作为资源满足率或客观机会概率。")

def render():
    st.caption("专项竞赛问卷 · 问卷星 406123882 · 数据版本 2026年12月23日 · 第十五阶段统计")
    try:
        d = load()
    except (OSError, ValueError, KeyError):
        st.warning("专项统计产物不可用，请核对第十五阶段文件。")
        return
    m = metrics(d)
    section = st.radio("专项研究分区", list(SECTIONS), horizontal=True, key="phase16_section")
    if section.startswith("7"):
        render_evaluation()
    elif section.startswith("1"):
        cols = st.columns(3)
        for col, label, number in zip(cols, ["回收及保留答卷", "竞赛归属一致", "加分关联冲突"], [m["total"], m["consistent"], m["conflict"]]):
            with col, st.container(border=True):
                st.metric(label, number)
        with st.container(border=True):
            st.subheader("研究口径")
            st.write(f"{m['total']}份专项答卷独立于历史129份。每题按适用范围确定分母，Q5两道独立题分别描述。")
            st.caption(f"{m['consistent']}份竞赛归属一致仅表示回答一致。{m['conflict']}份加分冲突排除关联分析。无学院审核凭证，精确效率 n=0。")
        with st.expander("查看全部变量有效样本量"):
            st.dataframe(d["valid"], hide_index=True, width="stretch")
    else:
        choices = SECTIONS[section]
        selected = st.selectbox("查看指标", choices, format_func=lambda k: LABELS.get(k, k), key="phase16_metric_" + section)
        left, right = st.columns([2, 1])
        with left, st.container(border=True):
            st.subheader(LABELS.get(selected, selected))
            fig, caption = chart(d, selected)
            st.caption(caption)
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        with right, st.container(border=True):
            st.subheader("数据解读")
            detail(section, d)
    with st.expander("数据来源与统计限制"):
        st.write("来源为第十五阶段最终脱敏汇总CSV；图表使用对应汇总数据实时重绘。专项与历史调查独立，缺失及冲突按变量处理。多选按有效答卷人数计算比例。")
        st.write("未采集精确工时、实际认定分和客观能力前后测。无统一竞赛归属证据；不将相关关系解释为因果。")


def render_evaluation():
    """Visual presentation of WorkBuddy's approved aggregate results."""
    folder = ROOT.parent / "competition_deep_analysis" / "phase17_public"
    try:
        model = pd.read_csv(folder / "q3_evaluation.csv")
        provenance = json.loads((folder / "source.json").read_text(encoding="utf8"))
    except (OSError, ValueError):
        st.warning("综合评价结果暂不可用。")
        return
    st.caption("WorkBuddy 第十七阶段综合评价 · Q3自报最近一次完成竞赛口径 · 50份")
    st.metric("S3 全样本主模型均分", f"{provenance['full_sample_s3']:.2f}")
    st.caption("模型评价分（0–100），非综测或推免实际加分。S3剔除直接收益，时间成本、经济成本、成长收益和综合价值各25%。")
    chosen = st.selectbox("选择竞赛画像", model["竞赛类别"].tolist(), key="phase18_profile")
    row = model.loc[model["竞赛类别"] == chosen].iloc[0]
    dims = ["D1时间成本均分", "D2经济成本均分", "D4成长收益均分", "D5综合价值均分"]
    labels = ["时间成本", "经济成本", "成长收益", "综合价值"]
    ns = [int(row[f"D{i}有效n"]) for i in (1,2,4,5)]
    score_col = next(c for c in model if c.startswith("S3综合均分"))
    left, right = st.columns([2,1])
    with left, st.container(border=True):
        st.subheader("四维画像")
        st.caption(f"Q3自报样本 n={int(row['实际有效样本量n'])}；各维度有效人数分别为 {'、'.join(map(str,ns))}。")
        vals = [float(row[c]) for c in dims]
        fig = go.Figure(go.Bar(x=vals, y=labels, orientation="h", marker_color="#087F76",
            customdata=ns, text=[f"{v:.2f}" for v in vals], textposition="auto",
            hovertemplate="%{y}<br>模型分 %{x:.2f} · 有效n=%{customdata}<extra></extra>"))
        fig.update_layout(template="plotly_white",height=300,font_color="#333333",margin=dict(l=8,r=12,t=8,b=24))
        fig.update_xaxes(range=[0,100])
        st.plotly_chart(fig,width="stretch",config={"displayModeBar":False})
    with right, st.container(border=True):
        st.subheader("证据与边界")
        st.metric("S3模型均分", f"{float(row[score_col]):.2f}")
        st.write(row["证据等级"])
        st.caption(f"原始竞赛归属一致 {int(row['Q2/Q3答案一致份数'])} 份；加分C级排除 {int(row['Q16/Q17 C级排除份数'])} 份。")
        st.caption("时间、经济成本含区间估计；成长和价值来自自报。Q3归属未外部核实；不作竞赛排名。")
    with st.expander("权重敏感性分析（原审核结果）"):
        score_cols=[c for c in model if c.startswith(tuple(f"S{i}综合均分" for i in range(6)))]
        for c in score_cols:
            st.write(f"{c}：{row[c]}")
        st.caption("S0、S1、S2、S4、S5仅作模型假设敏感性检验；包含未核实自报直接收益信号的模型不代表实际收益。")

"""Competition profiles populated only by reviewed aggregate files."""
from pathlib import Path
import re
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1] / "research" / "competition_deep_analysis" / "phase17_public"
NAMES = {
    1: "中国国际大学生创新大赛",
    2: "「挑战杯」全国大学生课外学术科技作品竞赛（不含专项赛）",
    3: "全国大学生职业规划大赛",
    4: "ERP沙盘模拟经营比赛",
    5: "全国大学生数学建模竞赛",
    6: "全国大学生数学竞赛",
    7: "「外研社杯」全国大学生英语辩论赛",
    8: "「CCTV杯」全国英语演讲大赛",
}
MODELS = {1:"D1时间成本均分",2:"D2经济成本均分",4:"D4成长收益均分",5:"D5综合价值均分"}

def load():
    model=pd.read_csv(ROOT/"q3_evaluation.csv")
    coverage=pd.read_csv(ROOT/"q2_coverage.csv")
    desc=pd.read_csv(ROOT/"q3_descriptive.csv",dtype=str,keep_default_na=False)
    return model,coverage,desc

def profile(data, number):
    model,coverage,desc=data
    row=model.loc[model["类别编号"].eq(number)].iloc[0]
    q2=coverage.loc[coverage["类别编号"].eq(number)].iloc[0]
    table=desc[desc["竞赛类别"].str.startswith(f"{number}.")].set_index("指标")
    return row,q2,table

def distribution(record):
    """Parse the reviewed display string into its supplied category counts."""
    pairs=[]
    for part in record["统计值"].split("；"):
        m=re.fullmatch(r"(.+?)\s+(\d+)份",part.strip())
        if m:pairs.append((m[1],int(m[2])))
    return pairs

def bar(labels,values,denom,limit=None):
    fig=go.Figure(go.Bar(y=labels,x=values,orientation="h",marker_color="#087F76",
                         text=values,textposition="auto",customdata=denom,
                         hovertemplate="%{y}<br>%{x} · 有效 n=%{customdata}<extra></extra>"))
    fig.update_layout(template="plotly_white",font=dict(color="#333333",size=12),
                      height=max(180,len(labels)*36+60),margin=dict(l=6,r=12,t=6,b=30))
    fig.update_yaxes(autorange="reversed",automargin=True)
    fig.update_xaxes(rangemode="tozero",automargin=True)
    if limit:fig.update_xaxes(range=[0,limit])
    return fig

def show_value(t,key,label):
    if key not in t.index:
        st.caption(f"{label}：暂无审核汇总。")
        return
    r=t.loc[key]
    st.markdown(f"**{label}**")
    st.write(f"{r['统计值']} · {r['单位/取值说明']} · 有效 n={r['有效样本量n']}/{r['口径样本量N']}")

def show_dist(t,key,label):
    if key not in t.index:
        st.caption(f"{label}：暂无审核汇总。")
        return
    r=t.loc[key];pairs=distribution(r)
    st.markdown(f"**{label}**")
    st.caption(f"有效 n={r['有效样本量n']}/{r['口径样本量N']}")
    if pairs:
        st.plotly_chart(bar([p[0] for p in pairs],[p[1] for p in pairs],[r["有效样本量n"]]*len(pairs)),
                        width="stretch",config={"displayModeBar":False},key=f"p20_{key}")
    else:st.write(r["统计值"])

def render():
    try:data=load()
    except (OSError,ValueError,KeyError):
        st.warning("专项竞赛汇总暂不可用。")
        return
    left,right=st.columns([1,2.8],gap="medium")
    with left,st.container(border=True):
        st.subheader("竞赛选择")
        selected=st.radio("竞赛类别",list(NAMES),format_func=lambda k:NAMES[k],
                          key="phase20_competition",label_visibility="collapsed")
    row,q2,t=profile(data,selected)
    with right:
        st.header(NAMES[selected])
        st.caption(f"Q3最近完成竞赛自报 n={int(row['实际有效样本量n'])}；Q2多选参与覆盖独立统计。竞赛归属未经外部核实。")
        with st.container(border=True):
            st.subheader("1 竞赛参与情况")
            a,b=st.columns(2)
            a.metric("Q2参与覆盖人数",int(q2["实际有效样本量n"]))
            b.metric("Q3最近完成竞赛人数",int(row["实际有效样本量n"]))
            show_dist(t,"Q14奖项级别分布","获奖级别（自报）")
        with st.container(border=True):
            st.subheader("2 时间投入与周期")
            show_value(t,"Q7累计有效工时-有限档中点均值","累计工时估计")
            a,b=st.columns(2)
            with a:show_dist(t,"Q6平均每周投入-档位分布","每周投入")
            with b:show_dist(t,"Q7累计有效工时-档位分布","累计有效工时")
            a,b=st.columns(2)
            with a:show_dist(t,"Q5_short独立周期-档位分布","短周期独立题")
            with b:show_dist(t,"Q5_long独立周期-档位分布","长周期独立题")
            st.caption("原周期题误拆为两道必答题，分别统计；无法恢复完整周期。")
        with st.container(border=True):
            st.subheader("3 经济成本")
            show_value(t,"Q8自担费用-有限档中点均值","个人自担费用估计")
            show_dist(t,"Q8自担费用-档位分布","费用档位")
        with st.container(border=True):
            st.subheader("4 实际综测与推免加分")
            st.caption("真实审核认定凭证缺失；以下仅为第五轮审计排除C级后的自报档位，待审、未知及不适用保留原类别。")
            a,b=st.columns(2)
            with a:show_dist(t,"A级内Q17综测档位分布","综测自报档位")
            with b:show_dist(t,"A级内Q17推免档位分布","推免自报档位")
            show_value(t,"A级内Q16状态分布","自报获分状态")
        with st.container(border=True):
            st.subheader("5 七项能力成长评价")
            keys=["专业知识","科研创新","实践解决","数据分析","沟通协作","时间管理","就业升学"]
            g=t.loc[[f"Q19_{k}均值" for k in keys]]
            st.caption("1–5级学生自评；悬浮可查看逐项有效人数。")
            st.plotly_chart(bar(keys,g["统计值"].astype(float).tolist(),g["有效样本量n"].tolist(),5),
                            width="stretch",config={"displayModeBar":False},key="p20_growth")
        with st.container(border=True):
            st.subheader("6 综合投入产出评价")
            for key,label in [("Q21综合值得率(前两档/可判断)","认为值得参加"),("Q20主观加分划算率(前两档/可判断)","主观加分划算感"),("Q22无加分仍愿意率(前两档)","无加分仍愿意参加"),("Q23推荐率(前两档)","推荐意愿")]:
                show_value(t,key,label)
            show_dist(t,"Q18其他实际收益-分布","其他收益（自报、多选）")
            show_value(t,"Q11/Q12资源满足率-个人比例均值","资源满足率（自报）")
        with st.container(border=True):
            st.subheader("7 S3模型及四维得分")
            col=next(c for c in row.index if c.startswith("S3综合均分"))
            st.metric("S3模型均分",f"{float(row[col]):.2f}")
            st.caption("0–100模型评价分；四维各25%，剔除直接加分收益。"+str(row["证据等级"]))
            labels=["时间成本","经济成本","成长收益","综合价值"]
            values=[float(row[c]) for c in MODELS.values()]
            ns=[int(row[f"D{i}有效n"]) for i in MODELS]
            st.plotly_chart(bar(labels,values,ns,100),width="stretch",config={"displayModeBar":False},key="p20_s3")
            st.caption("维度有效人数："+ "、".join(f"{k} n={n}" for k,n in zip(labels,ns)))

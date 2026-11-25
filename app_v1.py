# -*- coding: utf-8 -*-
"""西财综测 / 保研加分看板（初步成果 / MVP）。

一句话：把会计学院推免细则拆成可勾选的加分项，算出我的综合测评成绩、
一眼看到分项缺口和截止日，再用 RAG 回答"XX 加几分 / 我还缺哪项"。

运行：streamlit run app.py
数据：data/rules.csv（60 条规则）、data/activities.csv（25 条活动）、
      data/policy.csv（13 条政策）、data/profile_demo.csv（示例档案）
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from charts import fig_category_gap, fig_timeline, fig_vs_target
from retrieval import METHODS, Retriever
from rules_engine import (L1_CAP, SCHOOL_CAP, activity_status, bonus_needed,
                          category_gap, comprehensive, load_activities,
                          load_rules, rule_label, score)

BASE = Path(__file__).resolve().parent
OUT_DIR = BASE / "output"
TODAY = date.today()

st.set_page_config(page_title="综测/保研加分看板", page_icon="📊", layout="wide")


@st.cache_data
def get_data():
    rules = load_rules()
    acts = load_activities()
    profile = pd.read_csv(BASE / "data" / "profile_demo.csv", encoding="utf-8-sig")
    qa = pd.read_csv(BASE / "data" / "qa_eval.csv", encoding="utf-8-sig")
    return rules, acts, profile, qa


@st.cache_resource(show_spinner="构建检索索引…")
def get_retriever() -> Retriever:
    return Retriever()


rules, activities, profile, qa = get_data()
acts = activity_status(activities, TODAY)
labels = {r["rule_id"]: rule_label(r) for _, r in rules.iterrows()}
rule_by_id = rules.set_index("rule_id")

# ── 侧栏：个人参数 ──
with st.sidebar:
    st.header("我的参数")
    academic = st.number_input(
        "学业成绩（前三年加权平均分，0–100）", min_value=0.0, max_value=100.0,
        value=88.0, step=0.1,
        help="细则：思政必修/通识/学科基础/大类平台/专业核心/实验实践课的加权平均分，"
             "重修按第一次成绩计。",
    )
    target = st.slider("目标综合测评成绩（对标线）", 60.0, 95.0, 72.0, 0.5,
                       help="学院不公布统一分数线，这里按专业竞争情况自行设定，用来做缺口倒推。")
    st.divider()
    st.caption("数据：《会计学院推免细则（2025 级修订草案）》+ 赛事时间表")
    st.caption(f"计分口径：综合测评 = 学业×70% + 加分×30%；"
               f"科研 ≤{L1_CAP['科研创新']}、素质 ≤{L1_CAP['素质能力']}；"
               f"校级/院级科研 ≤{SCHOOL_CAP['科研创新']}、素质 ≤{SCHOOL_CAP['素质能力']}")

st.title("📊 西财综测 / 保研加分看板")
st.caption("会计学院 2025 级细则 · 初步成果（MVP）｜数据全部来自本院细则与赛事通知，"
           "「XX 比赛加几分」这类问题不再去问通用聊天机器人。")

tab_dash, tab_rag, tab_eval, tab_data = st.tabs(
    ["① 我的加分进度", "② 问细则（RAG）", "③ 检索评测", "④ 规则与活动数据"])

# ══════════════════════════════════════════════════════════════
# ① 看板
# ══════════════════════════════════════════════════════════════
with tab_dash:
    done_default = profile.loc[profile["status"] == "已完成", "rule_id"].tolist()
    picked = st.multiselect(
        "勾选我已经拿到的加分项（可多选，故意选多了也能看到“同类只取最高”的规则生效）",
        options=rules["rule_id"].tolist(),
        default=[r for r in done_default if r in labels],
        format_func=lambda x: labels.get(x, x),
        help="默认值来自 data/profile_demo.csv 的示例档案，换成自己的即可。",
    )
    res = score(picked, rules)
    total = comprehensive(academic, res.bonus_total)
    need = bonus_needed(academic, target)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("综合能力加分", f"{res.bonus_total:.0f} / 100",
              help="科研创新 + 素质能力，已按三条上限裁剪")
    c2.metric("综合测评成绩", f"{total:.2f}", f"学业 {academic:.1f} × 70% + 加分 × 30%")
    c3.metric("距目标线", f"{total - target:+.2f}",
              delta_color="normal" if total >= target else "inverse")
    c4.metric("还需加分", f"{max(0.0, need - res.bonus_total):.1f}",
              help="(目标 − 学业×70%) ÷ 30% − 当前加分")

    left, right = st.columns([1.05, 1])
    with left:
        st.subheader("分项缺口：钱花在哪最值")
        gap = category_gap(res, rules)
        st.pyplot(fig_category_gap(gap, L1_CAP))
        st.caption(
            f"科研 6 小类理论上限合计 {gap.query('cat_l1 == \"科研创新\"')['ceiling'].sum():.0f} 分、"
            f"素质 {gap.query('cat_l1 == \"素质能力\"')['ceiling'].sum():.0f} 分，"
            f"但实际分别只能计 {L1_CAP['科研创新']} / {L1_CAP['素质能力']} 分——"
            "所以“每类都去凑”并不划算，分数会溢出上限。"
        )

    with right:
        st.subheader("我 vs 目标线")
        st.pyplot(fig_vs_target(academic, res.bonus_total, total, target))
        st.caption(
            "学业成绩占 70%，是真正的底盘；加分占 30%，"
            f"每多 1 分加分只拉动综合测评 0.3 分——所以要挑“投入产出比”高的项目。"
        )

    st.subheader("追赶路径：接下来半年最值得报的活动")
    upcoming = acts[acts["status"] != "已过期"].copy()
    current = res.group_max.set_index("group")["applied"].to_dict() if not res.group_max.empty else {}
    rows = []
    for _, a in upcoming.iterrows():
        rule = rule_by_id.loc[a["rule_id"]]
        if pd.isna(rule["points"]):
            continue
        grp = rule["group"]
        gained = max(0.0, float(rule["points"]) - float(current.get(grp, 0.0)))
        rows.append({
            "活动": a["name"], "对应加分项": f"{a['rule_id']}（{rule['level']}·{rule['award']}）",
            "潜在加分": f"{float(rule['points']):.0f}", "边际收益": f"{gained:+.1f}",
            "截止日": a["deadline"].date(), "剩余天数": int(a["days_left"]),
            "状态": a["status"], "提示": a["availability_note"],
        })
    plan = pd.DataFrame(rows).sort_values(["剩余天数"]).head(10)
    st.dataframe(plan, width="stretch", hide_index=True)
    st.caption(
        "「边际收益」= 该项目分值 − 同类已拿到的最高分：同组只能报一项，"
        "已经拿到同组更高分时再报同类项目不涨分。"
    )

    with st.expander("🧮 计分明细与规则提示（为什么不是简单相加）"):
        if res.selected.empty:
            st.info("还没有勾选任何加分项。")
        else:
            show = res.selected[["rule_id", "cat_l1", "cat_l2", "group", "level",
                                 "award", "points", "applied"]].copy()
            st.dataframe(show, width="stretch", hide_index=True)
            st.write(
                f"原始合计 {sum(res.l1_raw.values()):.0f} 分 → "
                f"经“同类取最高 + 校级额度 + 类别封顶”后计入 "
                f"{res.bonus_total:.0f} 分（科研 {res.l1_total.get('科研创新', 0):.0f}/"
                f"{L1_CAP['科研创新']}，素质 {res.l1_total.get('素质能力', 0):.0f}/"
                f"{L1_CAP['素质能力']}）；"
                f"校级/院级已用：科研 {res.school_raw.get('科研创新', 0):.0f}/"
                f"{SCHOOL_CAP['科研创新']}、素质 {res.school_raw.get('素质能力', 0):.0f}/"
                f"{SCHOOL_CAP['素质能力']}。"
            )
        for w in res.warnings[:3]:
            st.warning(w)
        if len(res.warnings) > 3:
            with st.expander(f"还有 {len(res.warnings) - 3} 条同类提示（多选时会出现）"):
                for w in res.warnings[3:]:
                    st.write("- " + w)
        st.markdown(
            "细则里的三条硬约束（`rules_engine.score()` 已实现）：\n"
            "1. 科研成果、学科竞赛五类、荣誉称号等**每类只能申请一项** → 组内取最高；\n"
            f"2. 科研创新 ≤ {L1_CAP['科研创新']} 分、素质能力 ≤ {L1_CAP['素质能力']} 分；\n"
            f"3. 校级/院级奖励另设额度：科研 ≤ {SCHOOL_CAP['科研创新']} 分、"
            f"素质 ≤ {SCHOOL_CAP['素质能力']} 分。"
        )

    st.subheader("活动时间轴：什么时候该动手")
    st.pyplot(fig_timeline(acts, TODAY))
    st.caption(
        "红点 = 30 天内截止。时间表取自《可视化数据2》的赛事日历；"
        "截止日用原文月份推算到本学年，报名前务必再到学院通知核对。"
    )

# ══════════════════════════════════════════════════════════════
# ② RAG
# ══════════════════════════════════════════════════════════════
with tab_rag:
    st.subheader("问细则：它只能依据本院的规则条目回答")
    st.caption(f"语料：{len(rules)} 条加分规则 + "
               f"{len(pd.read_csv(BASE / 'data' / 'policy.csv', encoding='utf-8-sig'))} 条政策条款；"
               "答不出会直接说“细则里没有”，不编。")

    examples = [
        "德勤税务精英挑战赛国赛特等奖加几分？",
        "我还差国际组织实习，加多少分？",
        "校级和院级奖励加分总共不能超过多少？",
        "论文第二作者能加分吗？",
    ]
    if "question" not in st.session_state:
        st.session_state["question"] = examples[0]
    cols = st.columns(len(examples))
    for col, ex in zip(cols, examples):
        if col.button(ex, width="stretch"):
            st.session_state["question"] = ex

    q = st.text_input("你的问题", key="question")
    c1, c2 = st.columns([1, 1])
    method_label = c1.selectbox("检索方式", list(METHODS.values()), index=0,
                                help="当前评测（29 条问题）里纯 BM25 的 MRR 最高；"
                                     "混合 RRF 在 Hit@3 与它并列，可切换对比。")
    method = {v: k for k, v in METHODS.items()}[method_label]
    top_k = c2.slider("交给模型的证据条数 top-k", 1, 8, 3)

    if q.strip():
        r = get_retriever()
        out = r.answer(q, method=method, k=top_k)
        st.markdown(out["answer"])
        st.caption(f"作答方式：{out['mode']}｜检索：{method_label}")

        with st.expander("🔍 检索依据（可核对原文，避免模型自由发挥）"):
            hits = pd.DataFrame([
                {"排名": i, "条目": d, "得分": round(s, 4),
                 "标题": r.corpus.set_index("doc_id").loc[d, "title"]}
                for i, (d, s) in enumerate(out["hits"], start=1)
            ])
            st.dataframe(hits, width="stretch", hide_index=True)
            st.code(out["context"], language="text")

    st.info(
        "想让它接大模型：在环境变量里配置 `DEEPSEEK_API_KEY`（和可选的 "
        "`DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL`）。未配置时使用模板答案，"
        "直接摘录检索到的细则原文——**同样可用，且不会编造**。"
    )

# ══════════════════════════════════════════════════════════════
# ③ 评测
# ══════════════════════════════════════════════════════════════
with tab_eval:
    st.subheader("检索方案对比：纯 BM25 / 纯向量 / 混合 RRF")
    metrics_path = OUT_DIR / "retrieval_metrics.csv"
    if metrics_path.exists():
        metrics = pd.read_csv(metrics_path, encoding="utf-8-sig")
        st.dataframe(metrics.style.format({"Hit@1": "{:.3f}", "Hit@3": "{:.3f}",
                                           "MRR": "{:.3f}"}),
                     width="stretch", hide_index=True)
        img = OUT_DIR / "retrieval_compare.png"
        if img.exists():
            st.image(str(img), caption=f"{len(qa)} 条测试问题的命中率对比")
        by_type = OUT_DIR / "retrieval_by_type.csv"
        if by_type.exists():
            st.dataframe(pd.read_csv(by_type, encoding="utf-8-sig"),
                         width="stretch", hide_index=True)
    else:
        st.warning("还没有评测结果，先运行 `python eval_retrieval.py`。")

    r = get_retriever()
    st.caption(
        f"向量通道当前用 {r.embedder_name}（离线可跑）。"
        "把 `RETRIEVAL_EMBED_MODEL` 设为本地 bge 模型路径即可换成真 embedding，接口不变。"
    )
    st.markdown(
        "**怎么读这张表**：RAG 会把 top-3 条一起交给模型，所以 `Hit@3` 是关键指标；"
        "`Hit@1` 衡量“第一条就对”的比例，`MRR` 衡量正确条目排得靠不靠前。"
        "样本只有 29 条，只作为方案选择的初步证据，不下统计显著性结论。"
    )
    st.warning(
        "初步结果：BM25（含级别对齐）与混合 RRF 在 Hit@1 0.90 / Hit@3 1.00 / MRR 0.95 "
        "上完全持平，**混合没有带来增益**；纯向量（TF-IDF+SVD 替身）最弱。"
        "原因是语料小且干净、测试问题偏关键词式，词法通道已接近天花板。"
        "下一步：把问题换成同学的口语问法、换 bge 向量、扩到 100+ 条语料，"
        "再判断混合是否值得（调权重必须在独立问题集上验证）。"
    )

# ══════════════════════════════════════════════════════════════
# ④ 数据
# ══════════════════════════════════════════════════════════════
with tab_data:
    st.subheader("加分规则表（细则附件逐条拆解）")
    f1, f2 = st.columns([1, 1])
    cat1 = f1.multiselect("一级类别", rules["cat_l1"].unique().tolist(),
                          default=rules["cat_l1"].unique().tolist())
    cat2 = f2.multiselect("二级类别", rules["cat_l2"].unique().tolist(),
                          default=rules["cat_l2"].unique().tolist())
    view = rules[rules["cat_l1"].isin(cat1) & rules["cat_l2"].isin(cat2)]
    st.dataframe(view[["rule_id", "cat_l1", "cat_l2", "item", "level", "award",
                       "points", "group", "note"]],
                 width="stretch", hide_index=True, height=380)
    st.caption(
        f"{len(view)} / {len(rules)} 条。`group` 是“每类只能申请一项”的分组键；"
        "`points` 为空表示细则未列分值（服兵役按《暂行办法》执行）。"
        "全部 60 条分值都已与 PDF 附件原文做过交叉校验（`build_rules.py`）。"
    )

    st.subheader("活动清单（赛事日历 + 推免可用性提示）")
    st.dataframe(acts[["act_id", "name", "cat_l2", "signup_window", "contest_window",
                       "deadline", "status", "days_left", "availability_note"]],
                 width="stretch", hide_index=True, height=320)
    st.caption("「推免可用性提示」来自《可视化数据2》，直接回答“这个奖来不来得及用”。")

    st.subheader("这套东西怎么复现")
    st.code(
        "python build_rules.py      # 细则 → rules.csv / policy.csv / qa_eval.csv（含校验）\n"
        "python eval_retrieval.py   # 三种检索方案评测 → output/\n"
        "streamlit run app.py       # 打开本看板",
        language="bash",
    )
    st.caption(
        "局限：只覆盖会计学院 2025 级这一份细则；活动日期按原文月份推算，需以学院通知为准；"
        "进度默认只存在本地（不做登录、不上传证明材料）。"
    )



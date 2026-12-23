# -*- coding: utf-8 -*-
"""西财推免加分追踪看板（Streamlit）。

四个模块：
  ① 个人推免进度：综合能力加分 / 科研创新 / 素质能力 / 综合测评 / 资格条件检查
  ② 加分项目管理：新增、修改、删除个人成果，标记已获得 / 进行中 / 待审核
  ③ 活动时间轴：手动维护活动、报名状态与截止时间
  ④ AI 智能助手：调用 src/rag.py，回答细则问题并展示原文依据与页码

复用模块（不重复计算）：
  · src/calculator.py —— 计分、同类取最高、上限、资格检查
  · src/progress.py    —— 数据库记录 → calculator 的映射与汇总
  · src/db.py          —— SQLite / PostgreSQL（按学号隔离）
  · src/rag.py         —— 混合检索 + 大模型

运行：streamlit run app.py
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from sqlite3 import Error as SQLiteError
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from psycopg import Error as PostgresError

import config
from src import analytics_ui, auth_runtime, dashboard_ui, db, policy_center, policy_center_ui, research_runtime, research_status_runtime, research_store, research_ui, teacher_demo
from src import progress as progress_mod
from src import rag
from src.calculator import (
    CURRENT_QUALIFICATION_POLICY,
    GROUP_QUALITY,
    GROUP_RESEARCH,
    load_rules,
)

# 启动时加载 .env / Streamlit Secrets（不覆盖已有环境变量）
config.load()
sandbox = st.session_state.get("_teacher_demo")
db.use_demo_database(sandbox.path if sandbox else None)
DATABASE_LABEL = ("当前会话的演示沙盒" if sandbox else
                  "PostgreSQL" if os.getenv("DATABASE_URL", "").strip() else "本地 SQLite")

PRODUCT = "西财推免加分追踪看板"
TODAY = date.today()

ACH_STATUS = ("已获得", "进行中", "待审核")
ACT_COLORS = {"可报名": "#3b82f6", "即将截止": "#ef4444",
              "已报名": "#10b981", "已截止": "#94a3b8"}

st.set_page_config(page_title=PRODUCT, layout="wide")
research_runtime.ensure_research_interfaces()
research_status_runtime.ensure_status_modules()
st.markdown(
    """
    <style>
      .block-container {padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1180px;}
      [data-testid="stMetricValue"] {font-size: 1.55rem;}
      [data-testid="stMetricLabel"] {font-size: 0.82rem;}
      .small-muted {color: #555555; font-size: 0.82rem;}
      [data-testid="stText"], [data-testid="stText"] pre {white-space: pre-wrap; overflow-wrap: anywhere;}
      .stApp {font-family: system-ui, "Microsoft YaHei", sans-serif; color: #333333;}
      .stApp h1 {font-size: 28px;}
      .stApp h2 {font-size: 21px;}
      .stApp h3, .stApp h4 {font-size: 18px;}
      .stApp :is(h1,h2,h3,h4) {color: #333333; line-height: 1.4; border-bottom: 0;}
      .stApp p, .stApp li {font-size: 15px; line-height: 1.6;}
      .stApp [data-testid="stWidgetLabel"] p {font-size: 15px; font-weight: 600;}
      .stApp [data-testid="stCaptionContainer"] p, .small-muted {font-size: 13px; color: #555555;}
      .stApp [data-testid="stAlert"] p {color: #333333;}
      .stApp [data-testid="stForm"], .stApp [data-testid="stExpander"] details,
      .stApp [data-testid="stVerticalBlockBorderWrapper"] > div:first-child {
        border-color: #E5E7EB; border-radius: 8px; background-color: #FFFFFF; box-shadow: none;
      }
      /* Keep the grid resize handle inside its containing box. */
      [data-testid="stDataFrame"] {max-width: 100%; min-width: 0; box-sizing: border-box;}
      [data-testid="stDataFrame"] [data-testid="stDataFrameResizable"] {max-width: 100%; min-width: 0;}
      [data-testid="stDataFrame"] div[style*="cursor: se-resize"] {right: 0 !important; bottom: 0 !important;}
      [data-testid="stPlotlyChart"] {max-width: 100%; min-width: 0;}
      @media (max-width: 640px) {
        .stApp h1 {font-size: 25px;}
        .stApp h2 {font-size: 20px;}
        .stApp h3, .stApp h4 {font-size: 17px;}
        .block-container {padding: 1rem 0.85rem 2rem;}
        [data-testid="stTabs"] [role="tablist"] {overflow-x: auto; scrollbar-width: thin;}
        [data-testid="stTabs"] [role="tab"] {flex: 0 0 auto; min-height: 44px;}
        [data-testid="stMetricLabel"] p {white-space: normal;}
      }
    </style>
    """,
    unsafe_allow_html=True,
)


# ══════════════════════════════════════════════════════════════
# 基础工具
# ══════════════════════════════════════════════════════════════
@st.cache_data(show_spinner=False)
def get_rules():
    """规则库只读一次；返回 dataclass 列表供 calculator 使用。"""
    return load_rules()


RULES = get_rules()
RULE_MAP = {r.rule_id: r for r in RULES}


def short(text: str, limit: int = 30) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + "…"


def rule_option_label(rule) -> str:
    score = "待认定" if rule.score is None else f"{rule.score} 分"
    level = "/".join(x for x in (rule.competition_level, rule.award_level)
                     if x and x not in {"—", "-"})
    suffix = f"（{level}）" if level else ""
    return f"{rule.rule_id} · {short(rule.project)} {suffix}｜{score}"


RULE_LABELS = {rid: rule_option_label(rule) for rid, rule in RULE_MAP.items()}
CATEGORY_NAMES = sorted({r.category for r in RULES if r.category})
CATEGORY_OPTIONS = CATEGORY_NAMES + ["其他"]


def flash(message: str, kind: str = "success") -> None:
    """rerun 之后仍然能显示提示。"""
    st.session_state["_flash"] = (kind, message)


def show_flash() -> None:
    item = st.session_state.pop("_flash", None)
    if item:
        kind, message = item
        getattr(st, kind)(message)


def tri_select(label: str, value: Any, key: str, help_text: str = "") -> bool | None:
    """三态输入：未填写 → None（资格显示"待审核"）。"""
    options = ["未填写", "符合", "不符合"]
    index = 0 if value is None else (1 if value else 2)
    choice = st.selectbox(label, options, index=index, key=key, help=help_text)
    return None if choice == "未填写" else choice == "符合"


def as_int(value: bool | None) -> int | None:
    return None if value is None else int(value)


def activity_status(row: dict, today: date = TODAY) -> str:
    is_tianjian_2026 = (row.get("name") == "天健杯会计知识地图大赛（院赛）"
                        and row.get("deadline") == "2026-10-17")
    if not is_tianjian_2026 and row.get("signup_status") == "已报名":
        return "已报名"
    try:
        deadline = date.fromisoformat(str(row.get("deadline", "")))
    except ValueError:
        return "已截止"
    days = (deadline - today).days
    if days < 0:
        return "已截止"
    if row.get("signup_status") == "已报名":
        return "已报名"
    if days <= 14:
        return "即将截止"
    return "可报名"


# ══════════════════════════════════════════════════════════════
# 图表
# ══════════════════════════════════════════════════════════════
def gauge_figure(value: int, cap: int, title: str, color: str) -> go.Figure:
    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=float(value),
        number={"font": {"size": 30}},
        title={"text": f"{title}<br><span style='font-size:12px;color:#555555'>"
                       f"上限 {cap} 分</span>", "font": {"size": 14}},
        gauge={
            "axis": {"range": [0, cap], "tickwidth": 0, "tickcolor": "#94a3b8"},
            "bar": {"color": color, "thickness": 0.55},
            "bgcolor": "#f1f5f9",
            "borderwidth": 0,
            "steps": [{"range": [0, cap * 0.6], "color": "#e2e8f0"},
                      {"range": [cap * 0.6, cap], "color": "#f8fafc"}],
        },
    ))
    fig.update_layout(height=190, margin=dict(l=18, r=18, t=48, b=8))
    return fig


def category_figure(bonus) -> go.Figure:
    records = []
    for item in bonus.items:
        rule = item.outcome.rule
        if rule is None:
            continue
        records.append({
            "类别": rule.category,
            "组别": "科研创新" if rule.group == GROUP_RESEARCH else "素质能力",
            "分值": item.applied_score,
        })
    if not records:
        fig = go.Figure()
        fig.add_annotation(text="还没有计分的成果", showarrow=False,
                           font=dict(size=14, color="#555555"))
        fig.update_layout(height=240, margin=dict(l=10, r=10, t=30, b=10),
                          xaxis_visible=False, yaxis_visible=False)
        return fig

    frame = (pd.DataFrame(records).groupby(["类别", "组别"], as_index=False)["分值"].sum()
             .sort_values("分值"))
    fig = px.bar(frame, x="分值", y="类别", color="组别", orientation="h",
                 text="分值", color_discrete_map={"科研创新": "#2563eb", "素质能力": "#14b8a6"})
    fig.update_traces(textposition="outside", cliponaxis=False)
    fig.update_layout(height=380, margin=dict(l=10, r=30, t=30, b=10),
                      xaxis_title="计入分值", yaxis_title="",
                      legend_title_text="", legend=dict(orientation="h", y=1.08),
                      plot_bgcolor="white")
    fig.update_xaxes(gridcolor="#eef2f7")
    return fig


def timeline_figure(activities: list[dict]) -> go.Figure:
    if not activities:
        fig = go.Figure()
        fig.add_annotation(text="还没有活动，先在下方添加", showarrow=False,
                           font=dict(size=14, color="#555555"))
        fig.update_layout(height=320, margin=dict(l=10, r=10, t=30, b=10),
                          xaxis_visible=False, yaxis_visible=False)
        return fig

    rows = []
    for item in activities:
        deadline = date.fromisoformat(item["deadline"])
        rows.append({
            "活动": item["name"],
            "类别": item.get("category") or "其他",
            "截止日": deadline,
            "状态": activity_status(item),
            "剩余天数": (deadline - TODAY).days,
            "备注": item.get("note") or "",
        })
    frame = pd.DataFrame(rows)
    cats = sorted(frame["类别"].unique())
    y_pos = {cat: i for i, cat in enumerate(cats)}

    fig = go.Figure()
    for status, color in ACT_COLORS.items():
        sub = frame[frame["状态"] == status].reset_index(drop=True)
        if sub.empty:
            continue
        offsets, seen = [], {}
        for cat in sub["类别"]:
            total = int((sub["类别"] == cat).sum())
            k = seen.get(cat, 0)
            seen[cat] = k + 1
            offsets.append(y_pos[cat] + (k - (total - 1) / 2) * 0.16)
        fig.add_trace(go.Scatter(
            x=sub["截止日"],
            y=offsets,
            mode="markers",
            name=status,
            marker=dict(size=12, color=color, line=dict(color="white", width=1.2)),
            text=sub["活动"],
            customdata=list(zip(sub["剩余天数"], sub["备注"])),
            hovertemplate=("<b>%{text}</b><br>截止：%{x|%Y-%m-%d}<br>"
                           "剩余：%{customdata[0]} 天<br>%{customdata[1]}<extra></extra>"),
        ))
    fig.add_vline(x=pd.Timestamp(TODAY), line_dash="dash", line_color="#ef4444",
                  annotation_text="今天", annotation_position="top")
    fig.update_layout(
        height=max(300, 90 + 52 * len(cats)),
        margin=dict(l=10, r=20, t=30, b=10),
        yaxis=dict(tickmode="array", tickvals=list(y_pos.values()), ticktext=cats,
                   showgrid=False),
        xaxis_title="报名截止日",
        legend=dict(orientation="h", y=1.1),
        plot_bgcolor="white",
    )
    fig.update_xaxes(gridcolor="#eef2f7")
    return fig


# ══════════════════════════════════════════════════════════════
# 登录（按学号隔离）
# ══════════════════════════════════════════════════════════════
def login_screen() -> None:
    st.title(PRODUCT)
    st.caption("把推免细则变成可勾选的进度条：看加分、管成果、盯截止日、问细则。")

    left, right = st.columns([1.15, 1])
    with left:
        st.markdown(
            """
**它能帮你做什么**

- 一眼看到综合能力加分、科研/素质分项和综合测评成绩
- 个人成果分「已获得 / 进行中 / 待审核」，**进行中不计分**
- 活动截止时间轴，避免错过报名
- 问「XX 比赛加几分」，答案带细则原文与页码
            """
        )
        st.info(f"数据保存在 {DATABASE_LABEL}，按学号隔离。证明材料仅记录说明。")
    with right:
        mode = st.radio("账号操作", ["登录", "注册"], horizontal=True, key="auth_mode")
        registering = mode == "注册"
        with st.form("register_form" if registering else "login_form"):
            st.subheader("创建账号" if registering else "登录看板")
            student_id = st.text_input("学号", max_chars=20, placeholder="如 DEMO-001")
            name = st.text_input("昵称", max_chars=20, placeholder="仅用于页面显示") if registering else ""
            password = st.text_input("访问密码（至少 4 位）", type="password", max_chars=64)
            submitted = st.form_submit_button("注册并进入" if registering else "登录", width="stretch")
        if submitted:
            try:
                auth_runtime.ensure_auth_interfaces()
                user = (db.register_user(student_id, name, password) if registering
                        else db.login_user(student_id, password))
                db.ensure_profile(user["student_id"])
                db.seed_activities(user["student_id"])
            except ValueError as exc:
                st.error(str(exc))
            except RuntimeError:
                st.error("数据库暂时不可用，请稍后重试。")
            else:
                st.session_state["student_id"] = user["student_id"]
                st.session_state["display_name"] = user["display_name"]
                st.rerun()
        st.caption("换人使用时，请在侧栏选择「退出登录」。"
                   "口令仅用于本应用的账号隔离，请勿使用常用密码。")


    with st.container(border=True):
        st.subheader("教师体验入口｜课程演示版")
        st.write("无需注册，无需真实学生账号，点击即可体验系统全部核心功能。")
        if st.button("进入课程演示", type="primary", width="stretch"):
            try:
                st.session_state["_teacher_demo"] = teacher_demo.create()
            except (SQLiteError, OSError):
                st.error("暂时无法创建演示沙盒，请稍后重试。")
            else:
                st.rerun()


def leave_session():
    if sandbox:
        sandbox.close()
    st.session_state.clear()
    st.rerun()


if not sandbox and "student_id" not in st.session_state:
    login_screen()
    st.stop()

STUDENT_ID = teacher_demo.ACCOUNT if sandbox else st.session_state["student_id"]
DISPLAY_NAME = teacher_demo.NAME if sandbox else st.session_state.get("display_name", "")
if sandbox:
    st.warning("当前为教师体验模式，所有个人成果及活动记录均为虚构演示数据，不代表真实学生档案。")
    if st.button("退出演示", key="teacher_demo_exit"):
        leave_session()
try:
    db.ensure_profile(STUDENT_ID)
    progress = progress_mod.compute_progress(STUDENT_ID, RULES)
    activities = db.list_activities(STUDENT_ID)
    archived_count = db.archived_achievement_count(STUDENT_ID)
except (SQLiteError, PostgresError, RuntimeError):
    st.error("暂时无法读取个人数据。请重试，或退出后重新登录。")
    st.button("重新读取")
    if not sandbox and st.button("退出登录"):
        leave_session()
    st.stop()

with st.sidebar:
    st.markdown(f"### {PRODUCT}")
    st.caption(f"当前用户：**{DISPLAY_NAME}**（{STUDENT_ID}）")
    if not sandbox and st.button("退出登录", width="stretch"):
        leave_session()
    with st.expander("示例数据", expanded=False):
        st.caption("只在你的账号下写入，可随时删除。")
        if st.button("载入示例成果", width="stretch"):
            added = db.seed_demo_achievements(STUDENT_ID)
            flash(f"已载入 {added} 条示例成果" if added else "已有成果，未重复载入")
            st.rerun()
    pending_archive = st.session_state.get("pending_achievement_archive")
    with st.expander("成果清空与恢复", expanded=pending_archive is not None):
        if pending_archive is None and st.button("清空我的成果", width="stretch"):
            achievement_ids = [row["id"] for row in db.list_achievements(STUDENT_ID)]
            if achievement_ids:
                st.session_state["pending_achievement_archive"] = achievement_ids
                st.rerun()
            st.info("当前没有成果可以清空。")
        if pending_archive is not None:
            st.warning(f"确认归档这 {len(pending_archive)} 条成果？归档后暂不计分，可在此恢复。")
            confirm, cancel = st.columns(2)
            if confirm.button("确认归档", type="primary"):
                count = db.archive_achievements(STUDENT_ID, pending_archive)
                del st.session_state["pending_achievement_archive"]
                flash(f"已归档 {count} 条成果，可在「成果清空与恢复」中恢复。")
                research_store.refresh_after_event()
                st.rerun()
            if cancel.button("取消"):
                del st.session_state["pending_achievement_archive"]
                st.rerun()
        elif archived_count > 0:
            if st.button(f"恢复全部已归档成果（{archived_count} 条）", width="stretch"):
                count = db.restore_archived_achievements(STUDENT_ID)
                flash(f"已恢复 {count} 条成果。")
                research_store.refresh_after_event()
                st.rerun()
    st.caption(
        f"{CURRENT_QUALIFICATION_POLICY.cohort}："
        f"{CURRENT_QUALIFICATION_POLICY.grade_requirement}。"
        f"来源：{CURRENT_QUALIFICATION_POLICY.source}。"
        "加分依据与学院最终审核结果请分别核对。"
    )

show_flash()
st.title(PRODUCT)
st.caption(f"{DISPLAY_NAME} · {STUDENT_ID}　｜　存储：{DATABASE_LABEL}，按学号隔离")

bonus = progress["bonus"]
eligibility = progress["eligibility"]
comprehensive = progress["comprehensive"]

home, tab_progress, tab_achievements, tab_activities, tab_ai, tab_policy, tab_analytics = st.tabs(
    [dashboard_ui.HOME, *(label for label, _ in dashboard_ui.MODULES)],
    key=dashboard_ui.NAV_KEY,
    on_change="rerun",
)
with home:
    dashboard_ui.render()

# ══════════════════════════════════════════════════════════════
# ① 个人推免进度
# ══════════════════════════════════════════════════════════════
with tab_progress:
    st.subheader("个人推免进度")
    st.caption("按个人档案及当前有效成果计算。资格条件、综合测评与问卷研究分别展示。")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("综合能力加分", f"{bonus.bonus_total} / 100")
    c2.metric("科研创新能力", f"{progress['research_total']} / 60")
    c3.metric("素质能力", f"{progress['quality_total']} / 40")
    c4.metric("综合测评成绩",
              "待填学业成绩" if comprehensive is None else f"{comprehensive:.2f}",
              help="综合测评 = 学业成绩 × 70% + 综合能力加分 × 30%")

    if comprehensive is None:
        st.info("在下方「资格条件与学业成绩」里填写学业成绩后，即可计算综合测评成绩。")

    g1, g2, g3 = st.columns(3)
    st.caption("仪表盘来源为本人计入成果。满量程依次为综合 100 分、科研 60 分、素质 40 分。")
    with g1:
        st.plotly_chart(gauge_figure(bonus.bonus_total, 100, "综合能力加分", "#2563eb"),
                        width="stretch", key="gauge_total")
    with g2:
        st.plotly_chart(gauge_figure(progress["research_total"], 60, "科研创新能力", "#0ea5e9"),
                        width="stretch", key="gauge_research")
    with g3:
        st.plotly_chart(gauge_figure(progress["quality_total"], 40, "素质能力", "#14b8a6"),
                        width="stretch", key="gauge_quality")

    left, right = st.columns([1.15, 1])
    with left:
        st.subheader("分项加分")
        st.plotly_chart(category_figure(bonus), width="stretch", key="category_chart")
        st.caption("只展示已经计分的成果；同类只取最高一项，校/院级与分项上限已自动扣减。")
    with right:
        st.subheader("资格条件检查")
        status = eligibility.status
        st.markdown(f"### {status}")
        passed = sum(1 for c in eligibility.checks if c.passed is True)
        failed = sum(1 for c in eligibility.checks if c.passed is False)
        unknown = sum(1 for c in eligibility.checks if c.passed is None)
        st.caption(f"符合 {passed} 项 · 不符合 {failed} 项 · 待审核 {unknown} 项")
        check_rows = [{
            "条件": c.name,
            "结论": "符合" if c.passed is True else ("不符合" if c.passed is False else "待审核"),
            "依据页码": f"第{c.source_page}页",
        } for c in eligibility.checks]
        st.dataframe(pd.DataFrame(check_rows), width="stretch", hide_index=True,
                     height=250)
        if failed:
            st.warning("存在不符合项，请先处理；加分再高也不能替代基本资格。")
        st.caption("综合测评成绩只用于排序，不等同于推免资格；最终以学院审核为准。")

    pending = bonus.pending
    title_by_id = {str(r["id"]): r["title"] for r in progress["rows"]}
    if pending:
        with st.expander(f"待审核 / 不计分成果（{len(pending)} 条）"):
            st.dataframe(pd.DataFrame([{
                "成果": short(title_by_id.get(
                    o.achievement.achievement_id, o.achievement.achievement_id), 26),
                "规则": o.rule.rule_id if o.rule else "未匹配",
                "原因": o.reason,
            } for o in pending]), width="stretch", hide_index=True)
    if bonus.conflicts:
        with st.expander(f"同类冲突（{len(bonus.conflicts)} 类，暂按最高分）"):
            st.dataframe(pd.DataFrame([{
                "类别": c.category,
                "暂定采用": c.selected_rule_id,
                "分值": c.selected_score,
                "说明": c.reason,
            } for c in bonus.conflicts]), width="stretch", hide_index=True)
    if bonus.notes:
        with st.expander("上限扣减说明"):
            for note in bonus.notes:
                st.write("- " + note)

    with st.expander("资格条件与学业成绩（填写后自动重算）", expanded=comprehensive is None):
        profile = progress["profile"]
        with st.form("profile_form"):
            c1, c2, c3 = st.columns(3)
            academic = c1.number_input(
                "学业成绩（前三年加权平均）", min_value=0.0, max_value=100.0,
                value=float(profile.weighted_average_first_attempt)
                if profile.weighted_average_first_attempt is not None else None,
                step=0.1, help=CURRENT_QUALIFICATION_POLICY.grade_requirement)
            is_foreign = tri_select("是否涉外专业", profile.is_foreign_related_major,
                                    "p_foreign")
            is_current = tri_select("应届本科毕业生", profile.is_current_undergraduate_graduate,
                                    "p_current")
            is_second = tri_select("第二学士学位", profile.is_second_bachelor, "p_second")

            c4, c5, c6 = st.columns(3)
            credits = tri_select("前三年学分修完", profile.credits_complete, "p_credits")
            deferred = tri_select("缓考课程推免前取得学分",
                                  profile.deferred_credits_available_before_recommendation,
                                  "p_deferred")
            exchange = tri_select("交流学分已认定转换", profile.exchange_credits_converted,
                                  "p_exchange")

            st.markdown("**外语成绩**（满足其一即可；外部考试成绩需在有效期内）")
            c7, c8, c9 = st.columns(3)
            cet4 = c7.number_input("四级", min_value=0, max_value=710, value=
                                   int(profile.cet4) if profile.cet4 is not None else None,
                                   step=1)
            cet6 = c8.number_input("六级", min_value=0, max_value=710, value=
                                   int(profile.cet6) if profile.cet6 is not None else None,
                                   step=1)
            ielts = c9.number_input("雅思", min_value=0.0, max_value=9.0, value=
                                    profile.ielts, step=0.5)
            c10, c11, c12 = st.columns(3)
            toefl = c10.number_input("托福（满分百分比）", min_value=0.0, max_value=100.0,
                                     value=profile.toefl_pct, step=1.0)
            gmat = c11.number_input("GMAT（满分百分比）", min_value=0.0, max_value=100.0,
                                    value=profile.gmat_pct, step=1.0)
            gre = c12.number_input("GRE（满分百分比）", min_value=0.0, max_value=100.0,
                                   value=profile.gre_pct, step=1.0)
            foreign_valid = tri_select("雅思/托福/GMAT/GRE 在有效期内",
                                       profile.foreign_test_scores_valid,
                                       "p_foreign_valid")

            st.markdown("**纪律与政审**")
            c13, c14, c15 = st.columns(3)
            no_exam = tri_select("无考试作弊", profile.no_exam_misconduct, "p_exam")
            no_academic = tri_select("无学术不端", profile.no_academic_misconduct,
                                     "p_academic")
            no_discipline = tri_select("无未解除处分", profile.no_unresolved_discipline,
                                       "p_discipline")
            c16, c17, _ = st.columns(3)
            political = tri_select("政审合格", profile.political_review_passed, "p_political")
            ideological = tri_select("思想品德考核合格", profile.ideological_moral_passed,
                                     "p_ideological")

            if st.form_submit_button("保存并重算", width="stretch"):
                db.save_profile(STUDENT_ID, {
                    "academic_score": academic, "weighted_average": academic,
                    "is_foreign": as_int(is_foreign), "is_current": as_int(is_current),
                    "is_second": as_int(is_second), "credits_complete": as_int(credits),
                    "deferred_ok": as_int(deferred), "exchange_done": as_int(exchange),
                    "cet4": cet4, "cet6": cet6, "ielts": ielts,
                    "toefl_pct": toefl, "gmat_pct": gmat, "gre_pct": gre,
                    "foreign_valid": as_int(foreign_valid),
                    "no_exam": as_int(no_exam), "no_academic": as_int(no_academic),
                    "no_discipline": as_int(no_discipline),
                    "political": as_int(political), "ideological": as_int(ideological),
                })
                flash("已保存，正在重新计算")
                st.rerun()

    st.caption("说明：计分与资格检查全部由 src/calculator.py 完成；"
               "本页只负责展示和录入，不重复实现规则。")

# ══════════════════════════════════════════════════════════════
# ② 加分项目管理
# ══════════════════════════════════════════════════════════════
with tab_achievements:
    st.subheader("加分项目管理")
    st.caption("登记成果、查看审核与计分说明。归档和恢复在侧栏操作。")
    rows = progress["rows"]
    feedback = progress["feedback"]
    status_counts = {s: sum(1 for r in rows if r["status"] == s) for s in ACH_STATUS}
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("已获得", status_counts["已获得"])
    c2.metric("进行中", status_counts["进行中"], help="进行中不计分")
    c3.metric("待审核", status_counts["待审核"])
    c4.metric("当前计入成果", len(bonus.items))

    if rows:
        table = []
        for row in rows:
            fb = feedback.get(str(row["id"]))
            if row["status"] == "进行中":
                counted, reason = "不计入", "进行中，不计分"
            elif fb and fb["counted"]:
                counted, reason = f"{fb['applied']} 分", fb["reason"]
            elif fb:
                counted, reason = "0 分", fb["reason"]
            else:
                counted, reason = "0 分", "未参与计分"
            table.append({
                "ID": row["id"],
                "成果": row["title"],
                "对应规则": row["rule_id"],
                "状态": row["status"],
                "学院审核": "是" if row["college_verified"] else "否",
                "计分": counted,
                "说明": reason,
                "材料": "已登记（仅本人可见）" if row["materials"] else "—",
            })
        st.dataframe(pd.DataFrame(table), width="stretch", hide_index=True, height=300)
        dashboard_ui.record_details(table, "成果", "achievement_detail")
        st.caption("材料说明仅本人可见，不会出现在任何公开页面或 AI 问答中。")
    else:
        st.info("还没有成果。先新增一条，或在侧栏「示例数据」里载入示例。")

    with st.expander("新增成果", expanded=not rows):
        with st.form("add_achievement", clear_on_submit=True):
            c1, c2 = st.columns([2, 1])
            rule_id = c1.selectbox("对应加分项（来自细则）", list(RULE_LABELS),
                                   format_func=lambda x: RULE_LABELS[x])
            status = c2.selectbox("状态", ACH_STATUS)
            title = st.text_input("成果名称（可改，便于自己识别）",
                                  placeholder="如：德勤税务挑战赛 全国赛一等奖")
            c3, c4 = st.columns([1, 2])
            verified = c3.checkbox("学院审核 / 答辩已通过", help="未通过则不计分")
            materials = c4.text_input("材料说明（仅本人可见）",
                                      placeholder="如：获奖证书.pdf（不上传文件）")
            note = st.text_input("备注（可选）")
            business_answers, research_answers = research_ui.achievement_questions(STUDENT_ID)
            rule = RULE_MAP[rule_id]
            st.caption(f"规则：{rule.category}｜{rule.competition_level}｜"
                       f"{rule.award_level}｜{'待认定' if rule.score is None else str(rule.score) + ' 分'}"
                       f"｜第{rule.source_page}页")
            if st.form_submit_button("保存成果", width="stretch"):
                research_ui.validate_achievement_questions(business_answers)
                db.add_achievement(
                    STUDENT_ID,
                    title=title.strip() or short(rule.project, 40),
                    rule_id=rule_id,
                    status=status,
                    college_verified=verified,
                    materials=materials,
                    note=note,
                    business_answers=business_answers,
                    research_answers=research_answers,
                )
                flash("已新增成果")
                research_store.refresh_after_event()
                st.rerun()

    if rows:
        with st.expander("修改 / 删除成果"):
            ids = [r["id"] for r in rows]
            selected_id = st.selectbox(
                "选择成果", ids,
                format_func=lambda i: f"#{i} " + short(
                    next(r["title"] for r in rows if r["id"] == i), 30),
                key="edit_ach_id")
            current = next(r for r in rows if r["id"] == selected_id)

            with st.form("edit_achievement"):
                c1, c2 = st.columns([2, 1])
                rule_id = c1.selectbox(
                    "对应加分项", list(RULE_LABELS),
                    index=list(RULE_LABELS).index(current["rule_id"])
                    if current["rule_id"] in RULE_LABELS else 0,
                    format_func=lambda x: RULE_LABELS[x], key="edit_rule")
                status = c2.selectbox(
                    "状态", ACH_STATUS,
                    index=ACH_STATUS.index(current["status"]), key="edit_status")
                title = st.text_input("成果名称", value=current["title"], key="edit_title")
                c3, c4 = st.columns([1, 2])
                verified = c3.checkbox("学院审核 / 答辩已通过",
                                       value=bool(current["college_verified"]),
                                       key="edit_verified")
                materials = c4.text_input("材料说明（仅本人可见）",
                                          value=current["materials"], key="edit_materials")
                note = st.text_input("备注", value=current["note"], key="edit_note")
                business_answers, research_answers = research_ui.achievement_questions(STUDENT_ID, selected_id)
                if st.form_submit_button("保存修改", width="stretch"):
                    research_ui.validate_achievement_questions(business_answers)
                    db.update_achievement(
                        STUDENT_ID, selected_id, title=title.strip() or current["title"],
                        rule_id=rule_id, status=status, college_verified=verified,
                        materials=materials, note=note, business_answers=business_answers,
                        research_answers=research_answers)
                    flash("已更新成果")
                    research_store.refresh_after_event()
                    st.rerun()

            confirm = st.checkbox("我确认删除该成果（不可恢复）", key="confirm_delete")
            if st.button("删除该成果", disabled=not confirm, type="secondary"):
                db.delete_achievement(STUDENT_ID, selected_id)
                flash("已删除成果", "warning")
                research_store.refresh_after_event()
                st.rerun()

    st.caption("规则：进行中的成果不进入计分；已获得但未经学院审核或未登记材料的，"
               "同样按待审核处理、暂不计分。")

# ══════════════════════════════════════════════════════════════
# ③ 活动时间轴
# ══════════════════════════════════════════════════════════════
with tab_activities:
    st.subheader("活动时间轴")
    st.caption("数据来自本人活动清单及可导入的活动示例。日期以主办方通知为准。")
    statuses = [activity_status(a) for a in activities]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("可报名", statuses.count("可报名"))
    c2.metric("即将截止", statuses.count("即将截止"), help="14 天内截止")
    c3.metric("已报名", statuses.count("已报名"))
    c4.metric("已截止", statuses.count("已截止"))

    st.plotly_chart(timeline_figure(activities), width="stretch", key="timeline")

    if activities:
        table = []
        for item in activities:
            deadline = date.fromisoformat(item["deadline"])
            table.append({
                "活动": item["name"],
                "类别": item.get("category") or "其他",
                "截止日": f"{deadline.year}年{deadline.month}月{deadline.day}日",
                "剩余天数": (deadline - TODAY).days,
                "状态": activity_status(item),
                "报名状态": item["signup_status"],
                "备注": item.get("note") or "",
            })
        st.dataframe(pd.DataFrame(table), width="stretch", hide_index=True, height=280)
        dashboard_ui.record_details(table, "活动", "activity_detail")

    with st.expander("添加活动", expanded=not activities):
        with st.form("add_activity", clear_on_submit=True):
            name = st.text_input("活动名称", placeholder="如：德勤数字化创新精英挑战赛")
            c1, c2 = st.columns(2)
            category = c1.selectbox("类别", CATEGORY_OPTIONS + ["未分类"])
            signup = c2.selectbox("报名状态", db.SIGNUP_STATUSES)
            c3, c4 = st.columns(2)
            deadline = c3.date_input("报名截止日", value=TODAY + timedelta(days=30))
            rule_choice = c4.selectbox(
                "关联加分项（可选）", ["不关联"] + list(RULE_LABELS),
                format_func=lambda x: x if x == "不关联" else RULE_LABELS[x])
            note = st.text_input("备注（如：国赛 11 月出奖，赶不上本届推免）")
            if st.form_submit_button("添加活动", width="stretch"):
                db.add_activity(
                    STUDENT_ID, name=name, category=category,
                    rule_id="" if rule_choice == "不关联" else rule_choice,
                    deadline=deadline.isoformat(), signup_status=signup, note=note)
                flash("已添加活动")
                research_store.refresh_after_event()
                st.rerun()

    if activities:
        with st.expander("修改 / 删除活动"):
            ids = [a["id"] for a in activities]
            selected_id = st.selectbox(
                "选择活动", ids,
                format_func=lambda i: f"#{i} " + short(
                    next(a["name"] for a in activities if a["id"] == i), 30),
                key="edit_act_id")
            current = next(a for a in activities if a["id"] == selected_id)

            with st.form("edit_activity"):
                name = st.text_input("活动名称", value=current["name"], key="eact_name")
                c1, c2 = st.columns(2)
                category = c1.selectbox(
                    "类别", CATEGORY_OPTIONS + ["未分类"],
                    index=(CATEGORY_OPTIONS + ["未分类"]).index(current["category"])
                    if current["category"] in CATEGORY_OPTIONS + ["未分类"] else 0,
                    key="eact_cat")
                signup = c2.selectbox(
                    "报名状态", db.SIGNUP_STATUSES,
                    index=db.SIGNUP_STATUSES.index(current["signup_status"])
                    if current["signup_status"] in db.SIGNUP_STATUSES else 0,
                    key="eact_signup")
                c3, c4 = st.columns(2)
                deadline = c3.date_input(
                    "报名截止日", value=date.fromisoformat(current["deadline"]),
                    key="eact_deadline")
                rule_choice = c4.selectbox(
                    "关联加分项（可选）", ["不关联"] + list(RULE_LABELS),
                    index=(0 if not current["rule_id"] or current["rule_id"] not in RULE_LABELS
                           else list(RULE_LABELS).index(current["rule_id"]) + 1),
                    format_func=lambda x: x if x == "不关联" else RULE_LABELS[x],
                    key="eact_rule")
                note = st.text_input("备注", value=current["note"], key="eact_note")
                if st.form_submit_button("保存修改", width="stretch"):
                    db.update_activity(
                        STUDENT_ID, selected_id, name=name, category=category,
                        rule_id="" if rule_choice == "不关联" else rule_choice,
                        deadline=deadline.isoformat(), signup_status=signup, note=note)
                    flash("已更新活动")
                    research_store.refresh_after_event()
                    st.rerun()

            confirm = st.checkbox("我确认删除该活动", key="confirm_delete_act")
            if st.button("删除该活动", disabled=not confirm, type="secondary"):
                db.delete_activity(STUDENT_ID, selected_id)
                flash("已删除活动", "warning")
                research_store.refresh_after_event()
                st.rerun()

    st.caption("活动由你手动维护；截止日请以学院通知为准，页面只做提醒，不代报名。")

# ══════════════════════════════════════════════════════════════
# ④ AI 智能助手
# ══════════════════════════════════════════════════════════════
with tab_ai:
    st.subheader("问细则")
    st.caption("检索会计学院 2025 级修订草案及看板当前成绩口径。历史正式版本请查「政策与规则中心」。")

    examples = [
        "德勤税务精英挑战赛全国赛特等奖加几分？",
        "校级和院级奖励加分总共不能超过多少？",
        "非涉外专业四级要多少分才能推免？",
        "论文第二作者能加分吗？",
    ]
    cols = st.columns(len(examples))
    for col, example in zip(cols, examples):
        col.button(example, width="stretch", key=f"ex_{example[:6]}",
                   on_click=policy_center_ui.prefill_ai, args=(example, False))

    with st.form("ask_form"):
        question = st.text_input("你的问题", key="rag_question",
                                 placeholder="如：省级三好学生加几分？")
        asked = st.form_submit_button("提问", width="stretch")

    if asked:
        st.session_state.pop("rag_answer", None)
        if not question.strip():
            st.warning("请先输入问题")
        else:
            try:
                with st.spinner("正在检索细则并生成答案（首次加载语义模型约需 1 分钟）…"):
                    answer = rag.ask(question, top_k=5)
                st.session_state["rag_answer"] = answer
            except Exception:  # 模型或检索失败时保留输入以便重试
                st.error("这次问答未完成。请重试，或到政策与规则中心直接核对原文。")

    saved = st.session_state.get("rag_answer")
    if saved is not None:
        st.markdown(saved.markdown)
        st.caption(f"作答方式：{saved.mode}")
        if saved.docs:
            with st.expander(f"原文依据与页码（{len(saved.docs)} 条）", expanded=True):
                for evidence in saved.docs:
                    with st.container(border=True):
                        st.write(f"{evidence.doc_id} · {evidence.title}")
                        st.caption(f"{policy_center.policy_source_label(evidence.doc_id)} · {evidence.page_label}")
                        st.text(evidence.content)
        elif saved.mode == "no_evidence":
            st.info("未检索到足以确认的细则条目。")

    if not config.has_llm_key():
        st.info("未配置 DEEPSEEK_API_KEY，当前使用离线拼装模式：直接摘录检索到的细则原文，"
                "同样遵守「不编造、无依据就拒答」。配置后可获得归纳式回答。")
    st.caption("提示：回答不构成官方认定，最终以学院工作小组审核为准。")

with tab_policy:
    try:
        policy_center_ui.render()
    except (OSError, KeyError, ValueError):
        st.warning("政策或规则文件暂时无法读取，请稍后重试。个人进度仍可查看。")

with tab_analytics:
    if sandbox:
        st.caption("本区展示历史问卷汇总（累计回收129份），与当前演示成果、活动及答案独立。")
    if research_store.enabled():
        research_ui.enrollment(STUDENT_ID)
    analytics_ui.render()

st.caption("西财推免加分追踪看板 · 课程项目 ｜ 计分：src/calculator.py ｜ "
           f"检索与问答：src/retrieval.py / src/rag.py ｜ 存储：{DATABASE_LABEL}（按学号隔离）")

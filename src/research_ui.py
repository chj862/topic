"""Optional Streamlit research controls and de-identified aggregate dashboard."""
import pandas as pd
import plotly.express as px
import streamlit as st

from src import research_store as store

NOTICE = (
    "研究参与完全自愿，不影响账号使用、成绩或资格。授权后，仅采集本授权周期内新建的"
    "个人成果与活动的类别和状态，以及您主动提交的研究问项，包括综测规则信息渠道和成长价值。研究数据按随机编号处理。"
    "不采集姓名、学号、密码、IP 或材料原文。可随时撤回；撤回会删除可定位的研究明细、"
    "停止后续采集并重算可更新汇总。已经公开且无法追溯个人的匿名汇总不受影响。"
)

GROWTH = {"professional": "专业知识", "research": "科研能力", "practice": "实践能力",
          "teamwork": "团队协作", "innovation": "创新能力"}


def achievement_questions(account, achievement_id=None):
    from src import db

    saved = db.achievement_answers(account, achievement_id)
    available = saved is not None
    saved = saved or {}
    key = f"achievement_answers_{account}_{achievement_id}"
    channels = st.multiselect("获取综测规则的信息渠道", store.RULE_CHANNELS,
                              default=saved.get("rule_channels", []), key=f"{key}_channels",
                              disabled=not available,
                              help="选填，可多选。「没有了解过任何渠道」须单独选择。")
    growth_note = st.text_area("成长价值", value=saved.get("growth_note", ""), key=f"{key}_growth",
                               disabled=not available, max_chars=store.GROWTH_NOTE_LIMIT,
                               help="选填。请描述项目带来的收获，避免填写姓名、学号或联系方式。")
    if not available:
        st.caption("答案存储暂未启用，可继续保存其他成果信息。")
        return None, None
    st.caption("两题均为选填，答案随个人成果保存。")
    can_share = False
    if store.enabled():
        try:
            with store.connect_app() as conn:
                ready = store.capture_ready(conn)
            if ready:
                can_share = (store.status(account)[0] if achievement_id is None
                             else store.achievement_answers(account, achievement_id) is not None)
        except Exception:
            st.caption("研究共享暂不可用，仍可保存个人答案。")
    share = can_share and st.checkbox("将本次答案用于已授权的研究", key=f"{key}_share")
    answers = (channels, growth_note)
    return answers, answers if share else None


def validate_achievement_questions(answers):
    if answers is not None:
        try:
            store.normalize_rule_channels(answers[0])
        except ValueError as exc:
            st.error(str(exc))
            st.stop()


def enrollment(account):
    with st.sidebar.expander("研究授权与项目问项"):
        st.caption(NOTICE)
        st.caption("核心群体为西南财经大学会计学院 2025 级本科生。群体资格由经授权的工作人员独立核实。")
        try:
            authorized, cohort = store.status(account)
        except Exception:
            st.warning("研究功能暂不可用，仍可使用正常业务功能。")
            return
        st.text({"core": "核心群体已确认", "other": "非核心群体已确认", "unconfirmed": "群体资格待核实"}[cohort])
        if not authorized:
            agreed = st.checkbox("我已阅读说明，自愿授权研究采集", key="research_agreed")
            if st.button("授权", disabled=not agreed, key="research_grant") and agreed:
                _change(store.grant, account)
            return
        if st.button("撤回研究授权", key="research_withdraw"):
            _change(store.withdraw, account)
        try:
            projects = store.projects(account)
        except Exception:
            st.warning("研究活动暂无法读取。")
            return
        if not projects:
            st.caption("授权后新增的个人活动可填写项目问项。")
            return
        activity = st.selectbox("选取活动", list(projects), format_func=projects.get)
        try:
            saved = store.project_answers(account, activity)
        except Exception:
            st.warning("项目问项暂无法读取。")
            return
        yes_no = (None, True, False)
        with st.form(f"research_project_{activity}"):
            completed = st.selectbox("此活动是否实际完成", yes_no,
                                     index=yes_no.index(saved.get("completed")),
                                     format_func=lambda x: {None: "未填", True: "已完成", False: "未完成"}[x])
            hours = st.number_input("项目累计投入小时（选填）", min_value=0.0, max_value=10000.0,
                                    value=float(saved["hours"]) if saved.get("hours") is not None else None)
            awarded = st.number_input("学院最终认定加分（选填，自报）", min_value=0.0, max_value=100.0,
                                      value=float(saved["awarded"]) if saved.get("awarded") is not None else None,
                                      help="只有确认最终认定结果后填写，可填写 0；未确认时留空。")
            codes = (None, 1, 0)
            support = st.selectbox("是否获得导师、团队或经费支持", codes, index=codes.index(saved.get("resource")),
                                   format_func=lambda x: {None: "未填写", 1: "有", 0: "无"}[x])
            incentive = st.selectbox("加分是否影响参项决定", codes, index=codes.index(saved.get("incentive")),
                                     format_func=lambda x: {None: "未填写", 1: "有", 0: "无"}[x])
            st.caption("成长自评从 1（较低）到 5（较高），可留空。再次提交会更新该项目的研究问项。")
            scale = (None, 1, 2, 3, 4, 5)
            growth = {field: st.selectbox(label, scale, index=scale.index(saved.get(field)),
                                         key=f"research_{activity}_{field}",
                                         format_func=lambda x: "未填写" if x is None else str(x))
                      for field, label in GROWTH.items()}
            submitted = st.form_submit_button("保存研究问项")
        if submitted:
            try:
                store.report_project(account, activity, completed=completed, hours=hours, awarded=awarded,
                                     resource=support, incentive=incentive, **growth)
            except ValueError as exc:
                st.error(str(exc))
            except Exception:
                st.warning("研究问项未保存，请稍后重试。")
            else:
                st.success("研究问项已保存。")


def _change(action, account):
    try:
        action(account)
    except ValueError as exc:
        st.error(str(exc))
    except Exception:
        st.warning("研究授权暂无法更新，请稍后重试。")
    else:
        st.rerun()


def render():
    st.subheader("动态研究数据")
    st.caption("仅分析经核实且已授权的会计学院 2025 级本科生。历史 25 份问卷另列。")
    try:
        snapshot = store.snapshot()
    except Exception:
        st.warning("动态汇总暂不可用。")
        return
    if not snapshot:
        st.info("暂无可发布的动态统计，或本期更新未达到隐私发布门槛。")
        return
    refreshed, data = snapshot
    st.caption(f"最后更新时间（UTC）：{refreshed}。小样本单元格及可反推的汇总已隐藏。")
    labels = {"all": "本批次授权研究人数", "core": "已核实核心样本", "other": "其他已核实用户",
              "unconfirmed": "未确认身份用户"}
    for key, column in zip(labels, st.columns(len(labels))):
        value = data["counts"].get(key)
        column.metric(labels[key], value if value is not None else "不足或未公开")

    dimensions = {
        "项目参与与投入产出": ("有效成果记录数", "项目类型 · 登记人数", "项目平均投入 · 小时",
                          "每项目平均实际认定分 · 学生自报", "至少完成一项自报活动"),
        "资源与机会公平": (store.RULE_CHANNEL_METRIC, "至少一个项目获得资源支持"),
        "长期成长价值": (store.GROWTH_NOTE_METRIC, *(f"{name}自评 · 1–5 分" for name in GROWTH.values())),
        "制度激励与行为异化": ("至少一个项目受加分激励",),
    }
    selected = st.radio("动态研究维度", tuple(dimensions), key="dynamic_research_dimension")
    question_titles = (store.RULE_CHANNEL_METRIC, store.GROWTH_NOTE_METRIC)
    selected_metrics = None
    if any(title in question_titles for title in dimensions[selected]):
        breakdowns = data.get("achievement_breakdowns", {})
        axes = [axis for axis, groups in breakdowns.items() if any(
            title in group for group in groups.values() for title in dimensions[selected] if title in question_titles
        )]
        if axes:
            axis = st.selectbox("研究问项统计维度", ["全部", *axes], key="achievement_research_axis")
            if axis != "全部":
                groups = breakdowns[axis]
                labels = [label for label, group in groups.items() if any(
                    title in group for title in dimensions[selected] if title in question_titles
                )]
                label = st.selectbox(axis, labels, key=f"achievement_research_slice_{axis}")
                selected_metrics = groups[label]
                st.caption("筛选仅应用于成果研究问项。登记季度以对应成果首次登记日期为准。")
    for title in dimensions[selected]:
        metrics = selected_metrics if selected_metrics is not None and title in question_titles else data["metrics"]
        item = metrics.get(title)
        st.markdown(f"**{title}**")
        if not item:
            st.caption("数据不足或受小样本保护。")
            continue
        details = {
            store.RULE_CHANNEL_METRIC: "分母为至少填写一次渠道的核心参与者。同一渠道按人去重，一人可计入多个渠道。",
            store.GROWTH_NOTE_METRIC: "分母为至少登记一项有效成果的核心参与者。仅统计文字填报人数。",
            "项目类型 · 登记人数": "按类别去重，一人可出现在多个类别。",
        }
        st.caption(f"有效参与者 n={item['n']}。{details.get(title, '')}")
        frame = pd.DataFrame(item["values"].items(), columns=["类别", "数量"])
        st.plotly_chart(px.bar(frame, x="数量", y="类别", orientation="h"), width="stretch")
    relevant = {"项目参与与投入产出": "投入与自报认定分 Spearman",
                "长期成长价值": "资源支持组与未支持组成长自评 Mann–Whitney"}
    comparison = relevant.get(selected)
    if comparison and comparison in data["comparisons"]:
        st.caption(f"探索性比较 · {comparison}，仅描述观察样本。")
        st.table(pd.DataFrame([data["comparisons"][comparison]]))
    with st.expander("数据质量"):
        for label, value in data["quality"].items():
            st.text(f"{label}：{value if value is not None else '不足或未公开'}")

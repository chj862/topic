"""Optional Streamlit research controls and de-identified aggregate dashboard."""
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
    previous = None
    if store.enabled():
        try:
            with store.connect_app() as conn:
                ready = store.capture_ready(conn)
            if ready:
                if achievement_id is None:
                    can_share = store.status(account) == (True, "core")
                else:
                    previous = store.achievement_answers(account, achievement_id)
                    can_share = previous is not None and store.status(account) == (True, "core")
        except Exception:
            st.caption("研究共享暂不可用，仍可保存个人答案。")
    previously_shared = bool(previous and (previous.get("rule_channels") or previous.get("growth_note")))
    share = can_share and st.checkbox("将本次答案用于已授权的研究", value=previously_shared, key=f"{key}_share")
    answers = (channels, growth_note)
    return answers, answers if share else ([], "") if previously_shared else None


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
        store.refresh_after_event()
        st.rerun()

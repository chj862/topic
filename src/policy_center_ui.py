"""Streamlit 政策与规则中心。"""
from __future__ import annotations

import re
from math import ceil

import streamlit as st

from src import dashboard_ui, policy_center as catalog


def _policy_label(policy: dict) -> str:
    return f"{policy['policy_version']} · {policy['applicable_cohort']}"


def _source_link(policy: dict, label: str = "打开政策来源") -> None:
    if policy["source_url"]:
        st.link_button(label, policy["source_url"])
    for url in re.findall(r"https?://[^\s|]+", policy["source_file"]):
        st.link_button("查看政策附件", url)


def _policy_search() -> None:
    policies = catalog.find_policies()
    college, cohort, version = st.columns(3)
    school = college.selectbox("学院或发文层级", ["全部", "会计学院", "校级"])
    year = cohort.selectbox("适用入学年级", ["全部", *sorted({year for _, cohorts, _ in catalog.POLICY_SCOPES.values() for year in cohorts})])
    labels = {row["policy_id"]: _policy_label(row) for row in policies}
    selected = version.selectbox("政策版本", ["", *labels], format_func=lambda key: labels.get(key, "全部"))
    query = st.text_input("政策关键词", placeholder="例如：成绩、外语、校级")
    results = catalog.find_policies("" if school == "全部" else school,
                                    "" if year == "全部" else year, selected, query)
    if not results:
        st.info("没有符合筛选条件的政策。")
        return
    for policy in results:
        with st.expander(f"{policy['policy_version']} ｜ {policy['status']}", expanded=len(results) == 1):
            st.write(f"适用范围　{policy['applicable_cohort']}")
            st.write(f"发文机构　{policy['issuing_body'] or '待核实'}")
            st.write(f"发布日期　{policy['publication_date'] or '待核实'}")
            st.write(f"生效日期　{policy['effective_date'] or '待核实'}")
            st.write(policy["eligibility_conditions"])
            if policy["score_threshold"]:
                st.write(f"该记录的成绩门槛　{policy['score_threshold']} 分")
            st.caption(policy["verification_status"])
            st.caption(f"档案来源　{policy['source_file'].split(' | ')[0]}")
            _source_link(policy)


def _rule_card(rule: dict[str, str], edition: str) -> None:
    pending = "不计分" in rule["status"]
    prefix = "⚠️ 待复核 ｜ " if pending else ""
    with st.expander(f"{prefix}{rule['rule_id']} · {rule['name']}"):
        if pending:
            st.warning("待复核／待认定。原表所列分值仅供核对，当前不计分。")
        else:
            st.caption(rule["status"])
        st.write(f"类别　{rule['group']} ／ {rule['category']}")
        st.write(f"级别与奖项　{rule['level'] or '—'} ／ {rule['award'] or '—'}")
        if rule["score"]:
            st.write(f"原表分值　{rule['score']} 分")
        else:
            st.write("原表分值　未列明")
        if rule["score_detail"]:
            st.write(rule["score_detail"])
        st.write(f"分值上限　{rule['cap'] or '该行未单列上限'}")
        if rule["conditions"]:
            st.write(rule["conditions"])
        st.caption(f"原文出处　{catalog.DRAFT_TITLE} · {catalog.DRAFT_FILE} · PDF 页码 {rule['pages'] or '待核实'}")
        if edition == catalog.LEGACY:
            st.caption(f"旧表出处标注　{rule['source']}")
        if rule["excerpt"]:
            st.write(rule["excerpt"])
        if edition == catalog.PROCESSED and not pending:
            question = f"{rule['name']} {rule['level']} {rule['award']} 如何加分？"
            st.button("带入 AI 智能助手", key=f"policy_ask_{rule['rule_id']}",
                      on_click=prefill_ai, args=(question,))


def prefill_ai(question: str, switch_page: bool = True) -> None:
    st.session_state["rag_question"] = question
    st.session_state.pop("rag_answer", None)
    if switch_page:
        dashboard_ui.open_page(dashboard_ui.MODULES[3][0])


def _rules_search() -> None:
    st.caption("两套规则表均源自会计学院 2025 级修订草案。请选择编号体系后检索。")
    edition = st.selectbox("规则表版本", [catalog.PROCESSED, catalog.LEGACY])
    query = st.text_input("搜索规则", placeholder="项目、别名、编号或原文关键词")
    categories = sorted({row["category"] for row in catalog.find_rules(edition)})
    category = st.selectbox("规则类别", ["全部", *categories])
    review = st.checkbox("只看待复核／待认定")
    rows = catalog.find_rules(edition, query, "" if category == "全部" else category, review)
    st.caption(f"找到 {len(rows)} 条")
    if not rows:
        st.info("没有符合条件的规则。")
        return
    per_page = 10
    page = st.selectbox("规则结果页", range(1, ceil(len(rows) / per_page) + 1)) if len(rows) > per_page else 1
    for row in rows[(page - 1) * per_page:page * per_page]:
        _rule_card(row, edition)
    with (catalog.ROOT / catalog.DRAFT_FILE).open("rb") as pdf:
        st.download_button("下载引用的草案 PDF", data=pdf.read(), file_name="会计学院2025级推免细则修订草案.pdf",
                           mime="application/pdf")


def _comparison() -> None:
    policies = {row["policy_id"]: row for row in catalog.find_policies()}
    st.markdown("#### 政策文件差异")
    left, right = st.columns(2)
    ids = list(policies)
    before = left.selectbox("对照版本", ids, index=ids.index("KJ-2024-FINAL"),
                            format_func=lambda key: _policy_label(policies[key]))
    after = right.selectbox("比较版本", ids, index=ids.index("KJ-2025-FINAL"),
                            format_func=lambda key: _policy_label(policies[key]))
    changes = catalog.policy_changes(before, after)
    for policy_id in (before, after):
        policy = policies[policy_id]
        st.caption(f"{policy['policy_version']} · {policy['status']} · {policy['applicable_cohort']}")
    if before == after:
        st.info("请选择两个不同版本。")
    elif not changes:
        st.info("这两个版本暂无逐条核对的差异。可在「政策查询」查看各自的适用范围和原件。")
    else:
        st.caption("下面列出已核对的差异。没有列出的条目仍需逐条核对。")
        kind = st.selectbox("差异类型", ["全部", "新增", "删除", "修改"])
        for change, title, older, newer, older_page, newer_page in changes:
            if kind not in ("全部", change):
                continue
            with st.expander(f"{change} · {title}", expanded=True):
                st.write(f"对照版 · 第 {older_page} 页　{older}")
                st.write(f"比较版 · 第 {newer_page} 页　{newer}")
        _source_link(policies[before], "打开对照版发布页")
        _source_link(policies[after], "打开比较版发布页")

    st.markdown("#### 旧表与新版编码对照")
    st.caption("按 43 个既有项目族查看对应关系。两套编号独立，共用分值行可能关联多个项目族。")
    query = st.text_input("查找项目族", placeholder="项目名、别名或规则编号")
    families = {row["project_id"]: row for row in catalog.find_families(query)}
    if not families:
        st.info("没有符合条件的项目族。")
        return
    family_id = st.selectbox("项目族", list(families),
                             format_func=lambda key: f"{key} · {families[key]['canonical_name']}")
    family = families[family_id]
    st.caption(f"{family['policy_source']} · {family['source_file']} · PDF 页码 {family['source_pages']}")
    st.write(family["review_status"])
    if family["mapping_notes"]:
        st.caption(family["mapping_notes"])
    for edition, rows in zip((catalog.LEGACY, catalog.PROCESSED), catalog.compare_family(family_id)):
        with st.expander(f"{edition} · {len(rows)} 条关联规则", expanded=True):
            for rule in rows:
                score = f"{rule['score']} 分" if rule["score"] else "分值待认定"
                st.write(f"{rule['rule_id']} · {rule['level']} · {rule['award']} · {score} · {rule['status']}")


def render() -> None:
    st.subheader("政策与规则中心")
    section = st.radio("查询内容", ["政策查询", "规则明细", "版本对比"], key="policy_center_section")
    if section == "政策查询":
        _policy_search()
    elif section == "规则明细":
        _rules_search()
    else:
        _comparison()


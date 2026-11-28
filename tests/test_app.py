# -*- coding: utf-8 -*-
"""Streamlit 页面冒烟测试：登录、四个模块、增删改与关键口径。

只验证页面能跑通、按钮接的是正确的模块；计分与检索的细节分别由
test_calculator.py / test_rag.py 覆盖。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    return tmp_path


def login(at: AppTest, sid: str = "DEMO-001", name: str = "测试同学",
          password: str = "1234") -> AppTest:
    at.text_input[0].set_value(sid)
    at.text_input[1].set_value(name)
    at.text_input[2].set_value(password)
    at.button[0].click()
    return at.run()


def metric(at: AppTest, label: str) -> str | None:
    for item in at.metric:
        if item.label == label:
            return item.value
    return None


def test_login_and_four_modules(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    assert "西财推免加分追踪看板" in at.title[0].value

    login(at)
    assert not at.exception, at.exception[0].value if at.exception else ""
    assert len(at.tabs) == 7
    assert [t.label for t in at.tabs] == [
        "首页", "① 个人推免进度", "② 加分项目管理", "③ 活动时间轴", "④ AI 智能助手", "⑤ 政策与规则中心", "⑥ 数据分析中心"]
    assert metric(at, "综合能力加分") == "0 / 100"
    assert metric(at, "综合测评成绩") == "待填学业成绩"
    # 首次登录自动导入活动
    assert int(metric(at, "可报名")) + int(metric(at, "即将截止")) > 0
    # 五个 Plotly 图：3 个进度 + 分类 + 时间轴
    assert len(at.get("plotly_chart")) >= 5


def test_wrong_password_is_rejected(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at, password="1234")
    at.sidebar.button[0].click()          # 退出登录
    at.run()

    at.text_input[0].set_value("DEMO-001")
    at.text_input[1].set_value("测试同学")
    at.text_input[2].set_value("9999")
    at.button[0].click()
    at.run()
    assert any("密码不正确" in e.value for e in at.error)


def test_demo_data_in_progress_is_not_counted(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)

    next(b for b in at.sidebar.button if b.label == "载入示例成果").click()
    at.run()

    # 示例中只有 R005(8) + R001(4) 计入；R090 待审核、R094 未过审、R029 进行中
    assert metric(at, "综合能力加分") == "12 / 100"
    assert metric(at, "科研创新能力") == "12 / 60"
    assert metric(at, "素质能力") == "0 / 40"


def test_profile_and_comprehensive_score(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)
    next(b for b in at.sidebar.button if b.label == "载入示例成果").click()
    at.run()

    at.number_input[0].set_value(88.0)
    at.selectbox(key="p_current").set_value("符合")
    at.selectbox(key="p_second").set_value("不符合")
    at.selectbox(key="p_credits").set_value("符合")
    at.selectbox(key="p_deferred").set_value("符合")
    at.selectbox(key="p_exchange").set_value("符合")
    at.selectbox(key="p_foreign").set_value("不符合")
    at.number_input[1].set_value(530)
    at.selectbox(key="p_foreign_valid").set_value("符合")
    for key in ("p_exam", "p_academic", "p_discipline", "p_political", "p_ideological"):
        at.selectbox(key=key).set_value("符合")
    next(b for b in at.button if b.label == "保存并重算").click()
    at.run()

    # 88 × 70% + 12 × 30% = 65.20
    assert metric(at, "综合测评成绩") == "65.20"


def test_add_edit_delete_achievement(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)

    # 新增：校级三好（3 分，素质能力），学院审核通过 + 有材料
    next(s for s in at.selectbox if s.label.startswith("对应加分项")).set_value("R090")
    next(t for t in at.text_input if t.label.startswith("成果名称")).set_value("校级三好学生")
    next(t for t in at.text_input if t.label.startswith("材料说明")).set_value("证书.jpg")
    next(c for c in at.checkbox if c.label.startswith("学院审核")).check()
    next(b for b in at.button if b.label == "保存成果").click()
    at.run()

    assert metric(at, "素质能力") == "3 / 40"
    assert metric(at, "已获得") == "1"

    # 改成"进行中"：应立即退出计分
    at.selectbox(key="edit_status").set_value("进行中")
    next(b for b in at.button if b.label == "保存修改").click()
    at.run()
    assert metric(at, "综合能力加分") == "0 / 100"

    # 删除
    next(c for c in at.checkbox if c.label.startswith("我确认删除该成果")).check()
    at.run()
    next(b for b in at.button if b.label == "删除该成果").click()
    at.run()
    assert metric(at, "已获得") == "0"


def test_activity_crud(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)
    before = int(metric(at, "可报名"))

    next(t for t in at.text_input if t.label == "活动名称").set_value("测试活动")
    next(b for b in at.button if b.label == "添加活动").click()
    at.run()
    assert int(metric(at, "可报名")) == before + 1

    # 标记已报名后，"已报名"计数 +1
    at.selectbox(key="eact_signup").set_value("已报名")
    next(b for b in at.button if b.label == "保存修改").click()
    at.run()
    assert int(metric(at, "已报名")) == 1

    # 删除
    next(c for c in at.checkbox if c.label == "我确认删除该活动").check()
    at.run()
    next(b for b in at.button if b.label == "删除该活动").click()
    at.run()
    assert int(metric(at, "已报名")) == 0


def test_switching_user_hides_previous_data(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at, sid="20250001", name="甲")
    next(b for b in at.sidebar.button if b.label == "载入示例成果").click()
    at.run()
    assert metric(at, "综合能力加分") == "12 / 100"

    at.sidebar.button[0].click()          # 退出并清空控件状态
    at.run()
    login(at, sid="20250002", name="乙", password="5678")
    assert metric(at, "综合能力加分") == "0 / 100"
    assert metric(at, "已获得") == "0"


def test_ai_tab_is_wired_without_calling_model(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)

    # 问答控件存在，且默认不触发模型调用（页面渲染不加载 BGE）
    assert at.text_input(key="rag_question") is not None
    assert any(b.label == "提问" for b in at.button)
    assert any("未配置 DEEPSEEK_API_KEY" in i.value for i in at.info)



def test_clear_achievements_requires_confirmation_and_supports_restore(app_env):
    from src import db

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)
    sid = "DEMO-001"
    achievement_id = db.add_achievement(sid, "手动录入", "R005", "已获得", True, "证明.pdf")
    at.run()
    assert metric(at, "综合能力加分") == "8 / 100"

    def click(label):
        next(button for button in at.sidebar.button if button.label == label).click()
        at.run()
        assert not at.exception

    click("清空我的成果")
    assert db.get_achievement(sid, achievement_id) is not None
    click("取消")
    assert not any(button.label == "确认归档" for button in at.sidebar.button)
    assert metric(at, "综合能力加分") == "8 / 100"

    click("清空我的成果")
    click("确认归档")
    assert db.get_achievement(sid, achievement_id) is None
    assert metric(at, "综合能力加分") == "0 / 100"

    # 恢复入口从 SQLite 读取，退出并重新登录后仍可使用。
    click("退出登录")
    login(at)
    click("恢复全部已归档成果（1 条）")
    assert db.get_achievement(sid, achievement_id) is not None
    assert metric(at, "综合能力加分") == "8 / 100"



def test_policy_center_search_review_and_comparison(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)
    section = at.radio(key="policy_center_section")

    def select(label, value):
        next(widget for widget in at.selectbox if widget.label == label).set_value(value)
        at.run()
        assert not at.exception

    select("学院或发文层级", "会计学院")
    select("适用入学年级", "2025级")
    select("政策版本", "KJ-2025-DRAFT")
    assert any("草案" in item.label and "未核实生效" in item.label for item in at.expander)

    section.set_value("规则明细").run()
    next(widget for widget in at.text_input if widget.label == "搜索规则").set_value("R072").run()
    assert any("待复核" in item.label and "R072" in item.label for item in at.expander)
    assert not any(button.key == "policy_ask_R072" for button in at.button)
    next(widget for widget in at.text_input if widget.label == "搜索规则").set_value("R005").run()
    at.button(key="policy_ask_R005").click().run()
    assert "德勤税务精英挑战赛" in at.text_input(key="rag_question").value

    at.radio(key="policy_center_section").set_value("版本对比").run()
    assert not at.exception
    assert any(item.label.startswith("新增 ·") for item in at.expander)
    assert any(item.label.startswith("删除 ·") for item in at.expander)
    assert any(item.label.startswith("修改 ·") for item in at.expander)




def test_analytics_views_show_sources_and_limits(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)

    expected = {
        "项目投入产出": ("逐份答卷", "投入效率不可计算"),
        "资源与机会公平": ("逐份答卷", "缺少客观资源可及性"),
        "长期成长价值": ("Q19–Q23", "Q18"),
        "制度激励与行为异化": ("逐份答卷", "Holm"),
    }
    for dimension, (source, limit) in expected.items():
        at.radio(key="analytics_dimension").set_value(dimension).run()
        assert not at.exception
        assert any(source in node.value for node in at.caption)
        assert any(limit in node.value for node in at.info)

    at.radio(key="analytics_dimension").set_value("项目投入产出").run()
    at.selectbox(key="analytics_chart_0").set_value("policy").run()
    assert not at.exception
    assert any("政策数据" in node.value for node in at.caption)
    assert any("不等同于学生活动实际获分" in node.value for node in at.caption)




def test_home_links_open_modules_and_research_counts_are_grounded(app_env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)
    home = at.tabs[0]
    assert home.label == "首页"
    assert [entry.value for entry in home.metric] == ["60%", "76%", "76%", "72%"]
    for denominator in ("15/25", "19/25", "18/25"):
        assert any(denominator in node.value for node in home.caption)
    assert any("Q18" in node.value for node in home.caption)
    assert any("调查比例不参与个人计分" in node.value for node in home.caption)
    home.button(key="home_analytics").click().run()
    assert not at.exception
    assert at.session_state["dashboard_page"] == "⑥ 数据分析中心"


def test_records_and_ai_evidence_have_wrapped_text_views(app_env, monkeypatch):
    from src import rag
    from src.rag import RagAnswer

    monkeypatch.setattr(rag, "ask", lambda *args, **kwargs: RagAnswer(
        "演示问题", "结果", False, "fallback",
        [rag.Evidence("R005", "规则", "有来源", "用于测试页面的原文", 8, "", "", "", "10")],
    ))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)
    assert at.selectbox(key="activity_detail").options
    next(button for button in at.sidebar.button if button.label == "载入示例成果").click().run()
    assert at.selectbox(key="achievement_detail").options
    at.button(key="ex_德勤税务精英").click().run()
    next(button for button in at.button if button.label == "提问").click().run()
    assert not at.exception
    assert any("修订草案" in item.value and "第10页" in item.value for item in at.caption)
    assert any("用于测试页面的原文" in item.value for item in at.text)

    def failing_ask(*args, **kwargs):
        raise RuntimeError("不得显示此内部错误")

    monkeypatch.setattr(rag, "ask", failing_ask)
    next(button for button in at.button if button.label == "提问").click().run()
    assert any("这次问答未完成" in item.value for item in at.error)
    assert not any("用于测试页面的原文" in item.value for item in at.text)



def test_missing_policy_read_does_not_block_other_modules(app_env, monkeypatch):
    from src import policy_center_ui

    def missing_policy():
        raise FileNotFoundError("测试缺档")

    monkeypatch.setattr(policy_center_ui, "render", missing_policy)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    login(at)
    assert not at.exception
    assert any("政策或规则文件暂时无法读取" in item.value for item in at.warning)
    assert metric(at, "综合能力加分") == "0 / 100"

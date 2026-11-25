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
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    return tmp_path


def login(at: AppTest, sid: str = "42514085", name: str = "测试同学",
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
    assert len(at.tabs) == 4
    assert [t.label for t in at.tabs] == [
        "① 个人推免进度", "② 加分项目管理", "③ 活动时间轴", "④ AI 智能助手"]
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

    at.text_input[0].set_value("42514085")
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


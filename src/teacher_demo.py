"""Session-owned course demonstration storage, separate from the application database."""
from datetime import date, timedelta
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory

from src import db, research_store

ACCOUNT = "DEMO-001"
NAME = "课程演示账号"


class Sandbox:
    def __init__(self):
        self._directory = TemporaryDirectory(prefix="swufe-teacher-demo-")
        self.path = Path(self._directory.name) / "demo.sqlite3"

    def close(self):
        self._directory.cleanup()


def create():
    sandbox = Sandbox()
    db.use_demo_database(sandbox.path)
    try:
        db.get_or_create_user(ACCOUNT, NAME, token_urlsafe(24))
        db.save_profile(ACCOUNT, {"academic_score": 85.0, "weighted_average": 85.0})
        records = (
            ("【虚构演示】会计专业竞赛全国赛一等奖", "R005", "已获得", True,
             ([research_store.RULE_CHANNELS[0]], "练习了财务案例分析与团队协作。")),
            ("【虚构演示】会计信息披露科研项目（论文成果）", "R001", "已获得", True,
             ([research_store.RULE_CHANNELS[2], research_store.RULE_CHANNELS[3]],
              "学习了文献检索、研究设计和结果表达。")),
            ("【虚构演示】志愿服务类荣誉申报", "R090", "待审核", False, None),
        )
        for title, rule, status, verified, answers in records:
            db.add_achievement(ACCOUNT, title, rule, status, verified, "虚构材料" if verified else "",
                               "课程演示记录", research_source=False, business_answers=answers)
        today = date.today()
        db.add_activity(ACCOUNT, "【虚构演示】会计数据分析工作坊（已参与）", "科研", "",
                        (today - timedelta(days=7)).isoformat(), "已报名", "模拟已完成活动")
        db.add_activity(ACCOUNT, "【虚构演示】会计案例研讨会（待参加）", "学科竞赛", "",
                        (today + timedelta(days=14)).isoformat(), "未报名", "模拟待报名活动")
    except Exception:
        sandbox.close()
        raise
    finally:
        db.use_demo_database(None)
    return sandbox

# -*- coding: utf-8 -*-
"""SQLite 存储层：用户、资格档案、个人成果、活动。

多用户隔离的唯一规则：**每一个查询都必须带 student_id 条件**，
包括按主键更新/删除（``WHERE id = ? AND student_id = ?``），
避免"猜到 id 就能改别人数据"。

隐私：``achievements.materials`` 只存"材料说明/文件名"，不存文件本体；
界面只在本人登录时做脱敏提示，不对外展示，也不会进入 AI 检索上下文。
"""

from __future__ import annotations

import csv
import hashlib
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = ROOT / "data" / "app.db"
DEFAULT_ACTIVITIES_CSV = ROOT / "data" / "activities.csv"

STATUSES = ("已获得", "进行中", "待审核")
SIGNUP_STATUSES = ("未报名", "已报名")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    student_id   TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    student_id    TEXT PRIMARY KEY REFERENCES users(student_id) ON DELETE CASCADE,
    academic_score REAL,
    weighted_average REAL,
    is_foreign    INTEGER,
    is_current    INTEGER,
    is_second     INTEGER,
    credits_complete INTEGER,
    deferred_ok   INTEGER,
    exchange_done INTEGER,
    cet4 REAL, cet6 REAL, ielts REAL,
    toefl_pct REAL, gmat_pct REAL, gre_pct REAL,
    foreign_valid INTEGER,
    no_exam INTEGER, no_academic INTEGER, no_discipline INTEGER,
    political INTEGER, ideological INTEGER,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS achievements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL REFERENCES users(student_id) ON DELETE CASCADE,
    title      TEXT NOT NULL,
    rule_id    TEXT NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('已获得', '进行中', '待审核')),
    college_verified INTEGER NOT NULL DEFAULT 0,
    materials  TEXT NOT NULL DEFAULT '',
    note       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL REFERENCES users(student_id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    category   TEXT NOT NULL DEFAULT '',
    rule_id    TEXT NOT NULL DEFAULT '',
    deadline   TEXT NOT NULL,
    signup_status TEXT NOT NULL DEFAULT '未报名',
    note       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ach_user ON achievements(student_id);
CREATE INDEX IF NOT EXISTS idx_act_user ON activities(student_id);
"""

# 允许写入的字段（白名单，避免调用方拼出任意列名）
PROFILE_FIELDS = (
    "academic_score", "weighted_average", "is_foreign", "is_current", "is_second",
    "credits_complete", "deferred_ok", "exchange_done",
    "cet4", "cet6", "ielts", "toefl_pct", "gmat_pct", "gre_pct",
    "foreign_valid", "no_exam", "no_academic", "no_discipline",
    "political", "ideological",
)
ACHIEVEMENT_FIELDS = ("title", "rule_id", "status", "college_verified", "materials", "note")
ACTIVITY_FIELDS = ("name", "category", "rule_id", "deadline", "signup_status", "note")


def db_path() -> Path:
    """允许测试用 APP_DB_PATH 指向临时库，生产默认 data/app.db。"""
    return Path(os.getenv("APP_DB_PATH", str(DEFAULT_DB_PATH)))


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def init_db() -> None:
    with closing(_connect()) as conn:
        conn.commit()


# ── 用户与口令 ────────────────────────────────────────────────
def _hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 salt.encode("utf-8"), 120_000).hex()
    return f"{salt}${digest}"


def _verify_password(password: str, stored: str) -> bool:
    if not stored or "$" not in stored:
        return False
    salt, expected = stored.split("$", 1)
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                    salt.encode("utf-8"), 120_000).hex()
    return secrets.compare_digest(candidate, expected)


def get_or_create_user(student_id: str, display_name: str,
                       password: str = "") -> dict[str, Any]:
    """登录或注册：同一学号必须口令一致，避免"知道学号就能看别人数据"。"""
    student_id = (student_id or "").strip()
    display_name = (display_name or "").strip() or student_id
    password = password or ""
    if not student_id:
        raise ValueError("学号不能为空")
    if len(password) < 4:
        raise ValueError("访问密码至少 4 位")

    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM users WHERE student_id = ?",
                           (student_id,)).fetchone()
        if row is None:
            conn.execute(
                """INSERT INTO users(student_id, display_name, password_hash, created_at)
                   VALUES (?, ?, ?, ?)""",
                (student_id, display_name, _hash_password(password), _now()),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE student_id = ?",
                               (student_id,)).fetchone()
            return dict(row)

        stored = dict(row).get("password_hash", "")
        if not stored:  # 兼容最早创建的演示账号：首次登录时补设口令
            conn.execute("UPDATE users SET password_hash = ? WHERE student_id = ?",
                         (_hash_password(password), student_id))
            conn.commit()
        elif not _verify_password(password, stored):
            raise ValueError("密码不正确")
        return dict(row)


def get_user(student_id: str) -> dict[str, Any] | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM users WHERE student_id = ?",
                           (student_id,)).fetchone()
        return dict(row) if row else None


# ── 资格档案 ──────────────────────────────────────────────────
def ensure_profile(student_id: str) -> None:
    with closing(_connect()) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO profiles(student_id, updated_at) VALUES (?, ?)",
            (student_id, _now()),
        )
        conn.commit()


def get_profile(student_id: str) -> dict[str, Any] | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM profiles WHERE student_id = ?",
                           (student_id,)).fetchone()
        return dict(row) if row else None


def save_profile(student_id: str, values: dict[str, Any]) -> None:
    unknown = set(values) - set(PROFILE_FIELDS)
    if unknown:
        raise ValueError(f"未知字段：{sorted(unknown)}")
    ensure_profile(student_id)
    sets = ", ".join(f"{k} = ?" for k in values)
    params = [values[k] for k in values] + [_now(), student_id]
    with closing(_connect()) as conn:
        conn.execute(f"UPDATE profiles SET {sets}, updated_at = ? WHERE student_id = ?",
                     params)
        conn.commit()


# ── 个人成果 ──────────────────────────────────────────────────
def list_achievements(student_id: str, status: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM achievements WHERE student_id = ?"
    params: list[Any] = [student_id]
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY CASE status WHEN '已获得' THEN 0 WHEN '待审核' THEN 1 ELSE 2 END, id"
    with closing(_connect()) as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_achievement(student_id: str, achievement_id: int) -> dict[str, Any] | None:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT * FROM achievements WHERE id = ? AND student_id = ?",
            (achievement_id, student_id),
        ).fetchone()
        return dict(row) if row else None


def _validate_achievement(status: str, college_verified: Any) -> tuple[str, int]:
    if status not in STATUSES:
        raise ValueError(f"状态必须是 {STATUSES}")
    # 进行中 / 待审核一律视为未通过学院审核，前端不可绕过
    verified = int(bool(college_verified)) if status == "已获得" else 0
    return status, verified


def add_achievement(student_id: str, title: str, rule_id: str, status: str,
                    college_verified: bool = False, materials: str = "",
                    note: str = "") -> int:
    if not (title or "").strip() or not (rule_id or "").strip():
        raise ValueError("成果名称与对应加分项不能为空")
    status, verified = _validate_achievement(status, college_verified)
    now = _now()
    with closing(_connect()) as conn:
        cur = conn.execute(
            """INSERT INTO achievements(student_id, title, rule_id, status,
                                        college_verified, materials, note,
                                        created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (student_id, title.strip(), rule_id.strip(), status, verified,
             materials.strip(), note.strip(), now, now),
        )
        conn.commit()
        return int(cur.lastrowid)


def update_achievement(student_id: str, achievement_id: int, **values: Any) -> bool:
    unknown = set(values) - set(ACHIEVEMENT_FIELDS)
    if unknown:
        raise ValueError(f"未知字段：{sorted(unknown)}")
    current = get_achievement(student_id, achievement_id)
    if current is None:
        return False
    status = values.get("status", current["status"])
    verified = values.get("college_verified", current["college_verified"])
    status, verified = _validate_achievement(status, verified)
    values["status"] = status
    values["college_verified"] = verified
    values["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in values)
    params = list(values.values()) + [achievement_id, student_id]
    with closing(_connect()) as conn:
        cur = conn.execute(
            f"UPDATE achievements SET {sets} WHERE id = ? AND student_id = ?", params)
        conn.commit()
        return cur.rowcount > 0


def delete_achievement(student_id: str, achievement_id: int) -> bool:
    with closing(_connect()) as conn:
        cur = conn.execute(
            "DELETE FROM achievements WHERE id = ? AND student_id = ?",
            (achievement_id, student_id),
        )
        conn.commit()
        return cur.rowcount > 0


# ── 活动 ──────────────────────────────────────────────────────
def list_activities(student_id: str) -> list[dict[str, Any]]:
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT * FROM activities WHERE student_id = ? ORDER BY deadline",
            (student_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def add_activity(student_id: str, name: str, category: str, rule_id: str,
                 deadline: str, signup_status: str = "未报名", note: str = "") -> int:
    if not (name or "").strip():
        raise ValueError("活动名称不能为空")
    if signup_status not in SIGNUP_STATUSES:
        raise ValueError(f"报名状态必须是 {SIGNUP_STATUSES}")
    date.fromisoformat(deadline)  # 校验日期格式
    now = _now()
    with closing(_connect()) as conn:
        cur = conn.execute(
            """INSERT INTO activities(student_id, name, category, rule_id, deadline,
                                      signup_status, note, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (student_id, name.strip(), category.strip(), rule_id.strip(), deadline,
             signup_status, note.strip(), now, now),
        )
        conn.commit()
        return int(cur.lastrowid)


def update_activity(student_id: str, activity_id: int, **values: Any) -> bool:
    unknown = set(values) - set(ACTIVITY_FIELDS)
    if unknown:
        raise ValueError(f"未知字段：{sorted(unknown)}")
    if "signup_status" in values and values["signup_status"] not in SIGNUP_STATUSES:
        raise ValueError(f"报名状态必须是 {SIGNUP_STATUSES}")
    if "deadline" in values:
        date.fromisoformat(values["deadline"])
    values["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in values)
    params = list(values.values()) + [activity_id, student_id]
    with closing(_connect()) as conn:
        cur = conn.execute(
            f"UPDATE activities SET {sets} WHERE id = ? AND student_id = ?", params)
        conn.commit()
        return cur.rowcount > 0


def delete_activity(student_id: str, activity_id: int) -> bool:
    with closing(_connect()) as conn:
        cur = conn.execute(
            "DELETE FROM activities WHERE id = ? AND student_id = ?",
            (activity_id, student_id),
        )
        conn.commit()
        return cur.rowcount > 0


# ── 示例数据（首次进入时可选）────────────────────────────────
def seed_activities(student_id: str, within_days: int = 400, limit: int = 12) -> int:
    """从 data/activities.csv 给新用户导入一批活动（只导一次）。"""
    if list_activities(student_id):
        return 0
    csv_path = DEFAULT_ACTIVITIES_CSV
    if not csv_path.is_file():
        return 0

    today = date.today()
    rows: list[dict[str, str]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            try:
                deadline = date.fromisoformat(row.get("deadline", ""))
            except ValueError:
                continue
            if today - timedelta(days=45) <= deadline <= today + timedelta(days=within_days):
                rows.append(row)
    rows.sort(key=lambda r: r["deadline"])
    rows = rows[:limit]

    now = _now()
    with closing(_connect()) as conn:
        for row in rows:
            conn.execute(
                """INSERT INTO activities(student_id, name, category, rule_id, deadline,
                                          signup_status, note, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, '未报名', ?, ?, ?)""",
                (student_id, row.get("name", ""), row.get("cat_l2", ""), "",
                 row.get("deadline", ""), row.get("availability_note", ""), now, now),
            )
        conn.commit()
    return len(rows)


DEMO_ACHIEVEMENTS = (
    # title, rule_id, status, college_verified, materials, note
    ("德勤税务精英挑战赛（全国赛·特等奖/一等奖）", "R005", "已获得", True,
     "获奖证书.pdf", "示例数据，可在“加分项目管理”删除"),
    ("C级期刊论文（独立作者）", "R001", "已获得", True,
     "期刊原件扫描.pdf", "示例数据"),
    ("校级三好学生", "R090", "待审核", False,
     "证书照片.jpg", "待学院审核，暂不计分"),
    ("光华杯篮球赛冠军（单项）", "R094", "已获得", False,
     "证书.pdf", "未通过学院审核前不计分"),
    ("四川省智慧财经云管理创新大赛（省赛）", "R029", "进行中", False,
     "", "正在参赛，不计分"),
)


def seed_demo_achievements(student_id: str) -> int:
    if list_achievements(student_id):
        return 0
    for title, rule_id, status, verified, materials, note in DEMO_ACHIEVEMENTS:
        add_achievement(student_id, title, rule_id, status, verified, materials, note)
    return len(DEMO_ACHIEVEMENTS)


def clear_demo(student_id: str) -> None:
    """只清空当前用户的成果（用于演示后重置）。"""
    with closing(_connect()) as conn:
        conn.execute("DELETE FROM achievements WHERE student_id = ?", (student_id,))
        conn.commit()

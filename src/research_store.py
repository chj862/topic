"""Consent-gated research storage. Business identifiers stay in private mapping tables."""
import json
import math
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from uuid import UUID, uuid4

NOTICE = "2026-11-v1"
COHORTS = ("core", "other", "unconfirmed")
CATEGORIES = ("学科竞赛", "科研", "社会实践", "志愿服务", "文体", "其他")
RULE_CHANNELS = (
    "学院官网或正式文件", "学生手册、综测细则", "辅导员或老师通知",
    "学长学姐经验分享", "同学、社团或学生组织", "微信群、QQ群等社交平台",
    "其他", "没有了解过任何渠道",
)
RULE_CHANNEL_METRIC = "获取综测规则的信息渠道 · 选择人数"
GROWTH_NOTE_METRIC = "成长价值 · 填写人数"
GROWTH_NOTE_LIMIT = 300
GROWTH_FIELDS = ("professional", "research", "practice", "teamwork", "innovation")
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS r.control (id INTEGER PRIMARY KEY, revision INTEGER NOT NULL)",
    "INSERT INTO r.control VALUES (1, 0) ON CONFLICT (id) DO NOTHING",
    """CREATE TABLE IF NOT EXISTS r.eligibility (
        participant TEXT PRIMARY KEY, cohort TEXT NOT NULL CHECK (cohort IN ('core','other','unconfirmed')),
        verified_at TEXT, method TEXT)""",
    """CREATE TABLE IF NOT EXISTS r.consent (
        participant TEXT PRIMARY KEY, notice TEXT NOT NULL, granted_at TEXT NOT NULL, revoked_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS r.observations (
        event_id TEXT PRIMARY KEY, participant TEXT NOT NULL, entity TEXT NOT NULL,
        kind TEXT NOT NULL, action TEXT NOT NULL, source TEXT NOT NULL,
        observed_at TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL,
        UNIQUE (entity, revision))""",
    """CREATE TABLE IF NOT EXISTS r.clean (
        event_id TEXT PRIMARY KEY, participant TEXT NOT NULL, entity TEXT NOT NULL,
        kind TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS r.quality_rejected (
        event_id TEXT PRIMARY KEY, participant TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS r.aggregates (
        id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, refreshed_at TEXT NOT NULL, payload TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS r.release_changes (
        participant TEXT NOT NULL, cohort TEXT NOT NULL, PRIMARY KEY (participant, cohort))""",
    "CREATE TABLE IF NOT EXISTS r.release_marker (id INTEGER PRIMARY KEY)",
    """CREATE TABLE IF NOT EXISTS r.runs (
        id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT NOT NULL, status TEXT NOT NULL)""",
)
PRIVATE_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS research_identity (
        account TEXT PRIMARY KEY, participant TEXT NOT NULL UNIQUE,
        cohort TEXT NOT NULL DEFAULT 'unconfirmed', method TEXT, verified_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS research_entity (
        participant TEXT NOT NULL, kind TEXT NOT NULL, business_id INTEGER NOT NULL,
        entity TEXT NOT NULL UNIQUE, PRIMARY KEY (participant, kind, business_id))""",
    """CREATE TABLE IF NOT EXISTS research_excluded (
        account TEXT PRIMARY KEY)""",
)


def enabled():
    from src import db

    return not db.in_demo_database() and os.getenv("ENABLE_DYNAMIC_RESEARCH") == "1"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def query(conn, sql, params=()):
    if isinstance(conn, sqlite3.Connection):
        return conn.execute(re.sub(r"\br\.", "research_", sql), params)
    return conn.execute(re.sub(r"\br\.", "research.", sql).replace("?", "%s"), params)


def setup(conn):
    """Explicit provisioning with the application owner, never at app startup."""
    if not isinstance(conn, sqlite3.Connection):
        conn.execute("CREATE SCHEMA IF NOT EXISTS research")
        conn.execute("REVOKE ALL ON SCHEMA research FROM PUBLIC")
    for statement in (*SCHEMA, *PRIVATE_SCHEMA):
        query(conn, statement)
    conn.commit()


def lock(conn):
    query(conn, "UPDATE r.control SET revision = revision WHERE id = 1")


def bump(conn):
    return query(conn, "UPDATE r.control SET revision = revision + 1 WHERE id = 1 RETURNING revision").fetchone()["revision"]


def mark_changed(conn, participant, cohort=None):
    if cohort is None:
        row = query(conn, "SELECT cohort FROM r.eligibility WHERE participant = ?", (participant,)).fetchone()
        if not row:
            return
        cohort = row["cohort"]
    query(conn, "INSERT INTO r.release_changes VALUES (?, ?) ON CONFLICT (participant, cohort) DO NOTHING",
          (participant, cohort))


def is_demo(account):
    return account.strip().upper().startswith(("DEMO-", "DEMO_"))


def active(conn, account):
    if is_demo(account):
        return None
    return query(conn, """SELECT i.participant, i.cohort FROM research_identity i
        JOIN r.consent c ON i.participant = c.participant
        WHERE i.account = ? AND c.revoked_at IS NULL
        AND NOT EXISTS (SELECT 1 FROM research_excluded x WHERE x.account = i.account)""", (account,)).fetchone()


def connect_app():
    from src import db
    return closing(db._connect())


def status(account):
    with connect_app() as conn:
        row = query(conn, "SELECT cohort FROM research_identity WHERE account = ?", (account,)).fetchone()
        return bool(active(conn, account)), row["cohort"] if row else "unconfirmed"


def grant(account):
    with connect_app() as conn:
        lock(conn)
        if not query(conn, "SELECT 1 FROM users WHERE student_id = ?", (account,)).fetchone():
            raise ValueError("账号不存在。")
        if is_demo(account) or query(conn, "SELECT 1 FROM research_excluded WHERE account = ?", (account,)).fetchone():
            raise ValueError("演示账号不可加入研究。")
        if not active(conn, account):
            participant = str(uuid4())
            row = query(conn, """INSERT INTO research_identity(account, participant) VALUES (?, ?)
                ON CONFLICT(account) DO UPDATE SET participant = excluded.participant
                RETURNING cohort, method, verified_at""", (account, participant)).fetchone()
            query(conn, "INSERT INTO r.consent VALUES (?, ?, ?, NULL)", (participant, NOTICE, now()))
            query(conn, "INSERT INTO r.eligibility VALUES (?, ?, ?, ?)",
                  (participant, row["cohort"], row["verified_at"], row["method"]))
            mark_changed(conn, participant, row["cohort"])
            bump(conn)
        conn.commit()


def withdraw(account):
    with connect_app() as conn:
        lock(conn)
        row = active(conn, account)
        if row:
            participant = row["participant"]
            mark_changed(conn, participant, row["cohort"])
            query(conn, "UPDATE r.consent SET revoked_at = ? WHERE participant = ?", (now(), participant))
            for table in ("r.clean", "r.quality_rejected", "r.observations", "r.eligibility", "research_entity"):
                query(conn, f"DELETE FROM {table} WHERE participant = ?", (participant,))
            query(conn, "UPDATE research_identity SET participant = ? WHERE account = ?", (str(uuid4()), account))
            query(conn, "DELETE FROM r.aggregates WHERE id = 1")
            bump(conn)
        conn.commit()


def exclude_demo(account):
    """An operator marks demo accounts before inviting research participants."""
    with connect_app() as conn:
        lock(conn)
        if not query(conn, "SELECT 1 FROM users WHERE student_id = ?", (account,)).fetchone():
            raise ValueError("Account does not exist.")
        if active(conn, account):
            raise ValueError("An active enrollment must first be withdrawn.")
        query(conn, "INSERT INTO research_excluded VALUES (?) ON CONFLICT (account) DO NOTHING", (account,))
        conn.commit()


def confirm(account, cohort):
    """Operator-only. Call after independent, authorized institutional verification."""
    if cohort not in COHORTS:
        raise ValueError("Unknown cohort.")
    with connect_app() as conn:
        lock(conn)
        if not query(conn, "SELECT 1 FROM users WHERE student_id = ?", (account,)).fetchone():
            raise ValueError("Account does not exist.")
        if is_demo(account) or query(conn, "SELECT 1 FROM research_excluded WHERE account = ?", (account,)).fetchone():
            raise ValueError("演示账号不可核实为研究参与者。")
        previous = active(conn, account)
        verified_at = now() if cohort != "unconfirmed" else None
        method = "institutional_review" if verified_at else None
        row = query(conn, """INSERT INTO research_identity VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET cohort = excluded.cohort,
            method = excluded.method, verified_at = excluded.verified_at
            RETURNING participant""", (account, str(uuid4()), cohort, method, verified_at)).fetchone()
        query(conn, "UPDATE r.eligibility SET cohort = ?, verified_at = ?, method = ? WHERE participant = ?",
              (cohort, verified_at, method, row["participant"]))
        if previous and previous["cohort"] != cohort:
            mark_changed(conn, row["participant"], previous["cohort"])
            mark_changed(conn, row["participant"], cohort)
            query(conn, "DELETE FROM r.aggregates WHERE id = 1")
            bump(conn)
        conn.commit()


def _append(conn, participant, entity, kind, action, source, payload):
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False)
    previous = query(conn, """SELECT payload FROM r.observations WHERE entity = ?
        ORDER BY revision DESC LIMIT 1""", (entity,)).fetchone()
    if previous and previous["payload"] == encoded:
        return
    old = json.loads(previous["payload"]) if previous else {}
    if kind == "project" and old.get("completed") is True and action == "completed":
        action = "investment_updated"
    if kind == "achievement" and action == "updated" and previous:
        if (old.get("status"), old.get("review_marked")) != (payload.get("status"), payload.get("review_marked")):
            action = "review_changed"
    mark_changed(conn, participant)
    query(conn, "INSERT INTO r.observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
          (str(uuid4()), participant, entity, kind, action, source, now(), bump(conn), encoded))


def normalize_rule_channels(channels):
    if not isinstance(channels, (tuple, list)) or any(item not in RULE_CHANNELS for item in channels):
        raise ValueError("请选择有效的信息渠道。")
    selected = [option for option in RULE_CHANNELS if option in channels]
    if RULE_CHANNELS[-1] in selected and len(selected) > 1:
        raise ValueError("选择「没有了解过任何渠道」时，请取消其他选项。")
    return selected


def normalize_achievement_answers(answers):
    channels, growth_note = answers
    if not isinstance(growth_note, str) or len(growth_note.strip()) > GROWTH_NOTE_LIMIT:
        raise ValueError("成长价值最多填写 300 字。")
    return normalize_rule_channels(channels), growth_note.strip()


def capture_ready(conn):
    if not enabled():
        return False
    if isinstance(conn, sqlite3.Connection):
        return bool(query(conn, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_control'").fetchone())
    return query(conn, """SELECT to_regclass('research.control') IS NOT NULL
        AND to_regclass('research.observations') IS NOT NULL
        AND to_regclass('research.eligibility') IS NOT NULL
        AND to_regclass('research.consent') IS NOT NULL
        AND to_regclass('research.release_changes') IS NOT NULL
        AND to_regclass('research.aggregates') IS NOT NULL
        AND to_regclass('public.research_identity') IS NOT NULL
        AND to_regclass('public.research_entity') IS NOT NULL
        AND to_regclass('public.research_excluded') IS NOT NULL AS ready""").fetchone()["ready"]


def achievement_answers(account, achievement_id):
    if not enabled():
        return None
    with connect_app() as conn:
        row = active(conn, account)
        if not row:
            return None
        record = query(conn, """SELECT o.payload FROM research_entity e
            JOIN r.observations o ON o.entity = e.entity
            WHERE e.participant = ? AND e.kind = 'achievement' AND e.business_id = ?
            ORDER BY o.revision DESC LIMIT 1""", (row["participant"], achievement_id)).fetchone()
        if record is None:
            return None
        payload = json.loads(record["payload"])
        return {key: payload[key] for key in ("rule_channels", "growth_note") if key in payload}


def capture(conn, account, kind, business_id, action, *, answers=None):
    """Called inside the successful business mutation transaction."""
    if not capture_ready(conn):
        return
    if kind not in ("achievement", "activity"):
        raise ValueError("Unknown research entity.")
    lock(conn)
    row = active(conn, account)
    if not row:
        return
    participant = row["participant"]
    params = (participant, kind, business_id)
    if action == "created":
        query(conn, """INSERT INTO research_entity VALUES (?, ?, ?, ?)
            ON CONFLICT(participant, kind, business_id) DO NOTHING""", (*params, str(uuid4())))
    mapping = query(conn, """SELECT entity FROM research_entity WHERE participant = ? AND kind = ?
        AND business_id = ?""", params).fetchone()
    if not mapping:
        return
    if action == "deleted":
        payload = {"state": "deleted"}
    elif kind == "achievement":
        record = query(conn, """SELECT rule_id, status, college_verified, created_at FROM achievements
            WHERE id = ? AND student_id = ?""", (business_id, account)).fetchone()
        rule = record["rule_id"]
        payload = {"state": "archived" if action == "archived" else "active",
                   "rule": rule if re.fullmatch(r"R[0-9]{3}", rule) else None,
                   "status": record["status"], "review_marked": bool(record["college_verified"]),
                   "created_at": record["created_at"]}
        verified_core = query(conn, """SELECT 1 FROM r.eligibility
            WHERE participant = ? AND cohort = 'core' AND verified_at IS NOT NULL""", (participant,)).fetchone()
        if answers is not None and verified_core:
            channels, growth_note = normalize_achievement_answers(answers)
            payload.update(rule_channels=channels, growth_note=growth_note)
        elif action != "created":
            previous = query(conn, """SELECT payload FROM r.observations WHERE entity = ?
                ORDER BY revision DESC LIMIT 1""", (mapping["entity"],)).fetchone()
            saved = json.loads(previous["payload"]) if previous else {}
            payload.update({key: saved[key] for key in ("rule_channels", "growth_note") if key in saved})
    else:
        record = query(conn, """SELECT category, signup_status FROM activities
            WHERE id = ? AND student_id = ?""", (business_id, account)).fetchone()
        payload = {"state": "active", "category": record["category"] if record["category"] in CATEGORIES else "其他",
                   "signup": record["signup_status"]}
    _append(conn, participant, mapping["entity"], kind, action, "business", payload)
    if kind == "achievement" and action in ("archived", "deleted"):
        query(conn, "DELETE FROM r.aggregates WHERE id = 1")


def projects(account):
    with connect_app() as conn:
        row = active(conn, account)
        if not row:
            return {}
        records = query(conn, """SELECT e.business_id, a.name FROM research_entity e
            JOIN activities a ON a.id = e.business_id
            WHERE e.participant = ? AND e.kind = 'activity' AND a.student_id = ? ORDER BY a.id""",
                        (row["participant"], account)).fetchall()
        return {record["business_id"]: record["name"] for record in records}


def project_answers(account, activity_id):
    with connect_app() as conn:
        row = query(conn, """SELECT o.payload FROM research_identity i
            JOIN r.consent c ON c.participant = i.participant AND c.revoked_at IS NULL
            JOIN research_entity e ON e.participant = i.participant AND e.kind = 'activity'
            JOIN r.observations o ON o.entity = e.entity || '-project'
            WHERE i.account = ? AND e.business_id = ? ORDER BY o.revision DESC LIMIT 1""",
                    (account, activity_id)).fetchone()
        return json.loads(row["payload"]) if row else {}


def report_project(account, activity_id, **answers):
    with connect_app() as conn:
        lock(conn)
        row = active(conn, account)
        if not row:
            raise ValueError("研究授权未生效。")
        key = (row["participant"], activity_id, account)
        mapping = query(conn, """SELECT e.entity FROM research_entity e JOIN activities a ON a.id = e.business_id
            WHERE e.participant = ? AND e.kind = 'activity' AND a.id = ? AND a.student_id = ?""", key).fetchone()
        if not mapping:
            raise ValueError("活动不可用于研究记录。")
        payload = clean_payload("project", {**answers, "activity": mapping["entity"]})
        if payload is None:
            raise ValueError("请核对研究问项。")
        _append(conn, row["participant"], mapping["entity"] + "-project", "project",
                "completed" if payload["completed"] is True else "investment_updated", "self_report", payload)
        conn.commit()


def clean_payload(kind, data):
    """Validate and encode the only values the research pipeline may use."""
    if not isinstance(data, dict):
        return None
    state = data.get("state")
    if kind in ("achievement", "activity") and state in ("active", "archived", "deleted"):
        if state == "deleted":
            return {"state": state}
        if kind == "achievement" and data.get("status") in ("已获得", "进行中", "待审核"):
            rule = data.get("rule")
            growth_note = data.get("growth_note")
            try:
                created = datetime.fromisoformat(data.get("created_at") or "")
                quarter = f"{created.year}-Q{(created.month - 1) // 3 + 1}"
            except (TypeError, ValueError):
                quarter = None
            return {"state": state, "rule": rule if isinstance(rule, str) and re.fullmatch(r"R[0-9]{3}", rule) else None,
                    "status": data["status"], "review_marked": data.get("review_marked") is True,
                    "rule_channels": normalize_rule_channels(data.get("rule_channels", [])),
                    "growth_reported": isinstance(growth_note, str) and bool(growth_note.strip()),
                    "growth_themes": growth_themes(growth_note),
                    "quarter": quarter}
        if kind == "activity" and state == "active" and data.get("signup") in ("未报名", "已报名"):
            return {"state": state, "signup": data["signup"],
                    "category": data["category"] if data.get("category") in CATEGORIES else "其他"}
    if kind == "project" and isinstance(data.get("activity"), str):
        try:
            activity = str(UUID(data["activity"]))
        except ValueError:
            return None
        completed = data.get("completed")
        if completed is not None and type(completed) is not bool:
            return None
        result = {"activity": activity, "completed": completed}
        for key, limit in (("hours", 10000), ("awarded", 100), ("resource", 1), ("incentive", 1),
                           *((field, 5) for field in GROWTH_FIELDS)):
            value = data.get(key)
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= limit):
                return None
            if key in ("resource", "incentive") and value not in (None, 0, 1):
                return None
            if key in GROWTH_FIELDS and value not in (None, 1, 2, 3, 4, 5):
                return None
            result[key] = value
        return result
    return None


GROWTH_THEME_METRIC = "成长反馈主题（关键词归类）"
GROWTH_KEYWORDS = {
    "专业知识": ("专业知识", "专业技能", "会计", "财务"),
    "科研能力": ("科研", "文献", "研究方法", "数据分析"),
    "实践能力": ("实践", "解决问题", "实操"),
    "团队协作": ("协作", "合作", "沟通", "分工"),
    "创新能力": ("创新", "创意", "新方法"),
}


def growth_themes(note):
    if not isinstance(note, str) or not note.strip():
        return []
    return [label for label, words in GROWTH_KEYWORDS.items() if any(word in note for word in words)] or ["未归类"]


def refresh_snapshot():
    from research.pipeline import publish

    if not enabled():
        return "disabled", None
    with connect_app() as conn:
        if not capture_ready(conn):
            return "unavailable", None
        state = publish(conn)
        row = query(conn, "SELECT refreshed_at, payload FROM r.aggregates WHERE id = 1").fetchone()
        conn.commit()
    if state == "privacy_hold" or row is None:
        return state, None
    return state, (row["refreshed_at"], json.loads(row["payload"]))


def refresh_after_event():
    """Best effort after commit. A failed publication leaves pending revisions for retry."""
    if enabled():
        try:
            refresh_snapshot()
        except Exception:
            # Preserve the business write and retry when viewing an indicator or during daily reconciliation.
            pass


def snapshot():
    with connect_app() as conn:
        row = query(conn, "SELECT refreshed_at, payload FROM r.aggregates WHERE id = 1").fetchone()
        return (row["refreshed_at"], json.loads(row["payload"])) if row else None

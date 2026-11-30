"""Scheduled incremental cleaning and atomic publication of a group snapshot."""
import argparse
import getpass
import json
import os
import sqlite3
from contextlib import closing
from uuid import uuid4

from src import research_store as store

STATUS_PAYLOAD_SUPPORTED = True


def connect():
    url = os.getenv("RESEARCH_DATABASE_URL", "").strip()
    path = os.getenv("RESEARCH_SQLITE_PATH", "").strip()
    if bool(url) == bool(path):
        raise RuntimeError("Set exactly one explicit research database target.")
    if path:
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        return conn
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    from psycopg.rows import dict_row

    tls = conninfo_to_dict(url).get("sslmode", "require")
    if tls not in ("require", "verify-ca", "verify-full"):
        raise ValueError("Research PostgreSQL connections require TLS.")
    return psycopg.connect(url, row_factory=dict_row, sslmode=tls, connect_timeout=10)


def clean(conn):
    rows = store.query(conn, """SELECT o.* FROM r.observations o
        JOIN r.consent c ON c.participant = o.participant AND c.revoked_at IS NULL
        WHERE NOT EXISTS (SELECT 1 FROM r.clean x WHERE x.event_id = o.event_id)
        AND NOT EXISTS (SELECT 1 FROM r.quality_rejected x WHERE x.event_id = o.event_id)
        ORDER BY o.revision""").fetchall()
    for row in rows:
        try:
            payload = (store.clean_payload(row["kind"], json.loads(row["payload"]))
                       if row["source"] == ("self_report" if row["kind"] == "project" else "business") else None)
        except (ValueError, TypeError, KeyError):
            payload = None
        if payload is None:
            store.query(conn, "INSERT INTO r.quality_rejected VALUES (?, ?)",
                        (row["event_id"], row["participant"]))
        else:
            store.query(conn, "INSERT INTO r.clean VALUES (?, ?, ?, ?, ?, ?)",
                        (row["event_id"], row["participant"], row["entity"],
                         row["kind"], row["revision"], json.dumps(payload, ensure_ascii=False)))


def publish(conn):
    from research.auto_analysis import STATUS_VERSION, analyze

    store.lock(conn)
    revision = store.query(conn, "SELECT revision FROM r.control WHERE id = 1").fetchone()["revision"]
    existing = store.query(conn, "SELECT revision, payload FROM r.aggregates WHERE id = 1").fetchone()
    if (existing and existing["revision"] == revision
            and json.loads(existing["payload"]).get("status_version") == STATUS_VERSION):
        return "unchanged"
    clean(conn)
    if store.query(conn, "SELECT id FROM r.release_marker WHERE id = 1").fetchone():
        changed = store.query(conn, "SELECT count(*) AS n FROM r.release_changes GROUP BY cohort")
        if any(row["n"] < 5 for row in changed):
            return "privacy_hold"
    cohorts = [r["cohort"] for r in store.query(conn, """SELECT CASE WHEN e.cohort = 'core' AND e.verified_at IS NULL
        THEN 'unconfirmed' ELSE e.cohort END AS cohort FROM r.eligibility e
        JOIN r.consent c ON e.participant = c.participant AND c.revoked_at IS NULL""")]
    rows = store.query(conn, """SELECT x.* FROM r.clean x
        JOIN r.consent c ON x.participant = c.participant AND c.revoked_at IS NULL
        JOIN r.eligibility e ON e.participant = x.participant
        WHERE e.cohort = 'core' AND e.verified_at IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM r.observations newer
                        WHERE newer.entity = x.entity AND newer.revision > x.revision)""")
    records = [dict(json.loads(r["payload"]), participant=r["participant"], entity=r["entity"], kind=r["kind"])
               for r in rows]
    active_activities = {r["entity"] for r in records if r["kind"] == "activity" and r["state"] == "active"}
    project = [r for r in records if r["kind"] == "project" and r["activity"] in active_activities]
    rejected = store.query(conn, """SELECT count(DISTINCT participant) AS n FROM r.quality_rejected""").fetchone()["n"]
    quality = {"含不合格记录的参与者": rejected}
    labels = {"hours": "累计投入", "awarded": "最终认定加分自报", "resource": "资源支持", "incentive": "加分动机",
              "professional": "专业知识", "research": "科研能力", "practice": "实践能力",
              "teamwork": "团队协作", "innovation": "创新能力"}
    for key, label in labels.items():
        quality[f"{label}缺报人数"] = len({r["participant"] for r in project if r.get(key) is None})
    snapshot = analyze(cohorts, records, quality)
    store.query(conn, """INSERT INTO r.aggregates VALUES (1, ?, ?, ?) ON CONFLICT (id)
        DO UPDATE SET revision = excluded.revision, refreshed_at = excluded.refreshed_at,
        payload = excluded.payload""", (revision, store.now(), json.dumps(snapshot, ensure_ascii=False, allow_nan=False)))
    store.query(conn, "INSERT INTO r.release_marker VALUES (1) ON CONFLICT (id) DO NOTHING")
    store.query(conn, "DELETE FROM r.release_changes")
    return "success"


def run():
    run_id, started = str(uuid4()), store.now()
    try:
        with closing(connect()) as conn:
            status = publish(conn)
            store.query(conn, "INSERT INTO r.runs VALUES (?, ?, ?, ?)", (run_id, started, store.now(), status))
            conn.commit()
    except Exception:
        try:
            with closing(connect()) as conn:
                store.query(conn, "INSERT INTO r.runs VALUES (?, ?, ?, 'failed')", (run_id, started, store.now()))
                conn.commit()
        except Exception:
            pass
        raise
    return status


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("run", "init", "verify", "exclude-demo"))
    parser.add_argument("--cohort", choices=store.COHORTS)
    args = parser.parse_args()
    if args.command == "verify" and not args.cohort:
        parser.error("verify requires --cohort after independent eligibility review")
    try:
        if args.command == "init":
            with closing(connect()) as conn:
                store.setup(conn)
        elif args.command in ("verify", "exclude-demo"):
            # Operator runs with explicit, provisioned business storage target.
            if os.getenv("RESEARCH_DATABASE_URL"):
                os.environ["DATABASE_URL"] = os.environ["RESEARCH_DATABASE_URL"]
            elif os.getenv("RESEARCH_SQLITE_PATH"):
                os.environ["DATABASE_URL"] = ""
                os.environ["APP_DB_PATH"] = os.environ["RESEARCH_SQLITE_PATH"]
            else:
                raise RuntimeError("Explicit target required.")
            account = getpass.getpass("业务账户标识（不回显）：").strip()
            if args.command == "verify":
                store.confirm(account, args.cohort)
            else:
                store.exclude_demo(account)
        else:
            print(f"{store.now()} research pipeline {run()}")
    except Exception as exc:
        # Do not serialize connection details, input data, or credential-bearing traces.
        print(f"{store.now()} research pipeline failed: {type(exc).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""
prototypes/ops-cockpit/db.py — one Postgres connection PER ROLE, on the shared `gestalt` DB.
===========================================================================================

THE POINT: the app never decides who may write what. Each of the four QWELL roles logs in as
its OWN Postgres role, so Row-Level Security (db/schema.sql) refuses out-of-role writes and the
SECURITY DEFINER audit trigger records the real actor in the append-only audit_log.

    chief_of_staff  plans, delegates (the only role that can INSERT an assignment), digest
    finance         gift intake + gift ledger: its own artifact/finding rows only
    operations      volunteer journey + hourly curation: its own rows only
    redteam         reads everything, writes findings only (finding, curation_finding kind=review)

CONFIG (env vars; defaults match db/setup.sh so a fresh clone works with no .env):
    GESTALT_HOST (127.0.0.1)  GESTALT_DB (gestalt)
    GESTALT_PW_CHIEF_OF_STAFF / _FINANCE / _OPERATIONS / _REDTEAM   ("<role>-local")

Connections are opened per call (autocommit) and closed right away: simple, thread-safe, and
fast enough for a cockpit polling every few seconds.
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager

import psycopg2
import psycopg2.extras

ROLES = ("chief_of_staff", "finance", "operations", "redteam")
CAMPAIGN_NAME = "Track1 Org Operations (QWELL volunteer journey)"


def _dsn(role: str) -> dict:
    if role not in ROLES:                       # role names never come from user input, but be strict
        raise ValueError(f"unknown role {role!r}")
    return {"host": os.environ.get("GESTALT_HOST", "127.0.0.1"),
            "dbname": os.environ.get("GESTALT_DB", "gestalt"),
            "user": role,
            "password": os.environ.get(f"GESTALT_PW_{role.upper()}", f"{role}-local"),
            "connect_timeout": 5}


@contextmanager
def cursor(role: str):
    """``with cursor('finance') as cur:`` -> a dict cursor logged in AS that role."""
    conn = psycopg2.connect(**_dsn(role))
    conn.autocommit = True
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            yield cur
    finally:
        conn.close()


def query(role: str, sql: str, args=()) -> list[dict]:
    with cursor(role) as cur:
        cur.execute(sql, args)
        return [dict(r) for r in cur.fetchall()] if cur.description else []


def one(role: str, sql: str, args=()):
    rows = query(role, sql, args)
    return rows[0] if rows else None


def J(value) -> str:
    """Serialize a dict for a jsonb column."""
    return json.dumps(value, default=str)


def campaign_id() -> int:
    """The Track 1 campaign. On a fresh DB the chief_of_staff creates it (audited)."""
    row = one("chief_of_staff", "SELECT id FROM campaign WHERE name = %s ORDER BY id LIMIT 1", (CAMPAIGN_NAME,))
    if row:
        return row["id"]
    return one("chief_of_staff",
               "INSERT INTO campaign(name, product_kind, status, meta) VALUES (%s, 'org_operations', 'active', %s) "
               "RETURNING id", (CAMPAIGN_NAME, J({"track": 1, "data": "fictional pack data"})))["id"]


def try_write(role: str, sql: str, args=()) -> dict:
    """Attempt a write inside a transaction that is ALWAYS rolled back. Used by the RLS proof panel."""
    conn = psycopg2.connect(**_dsn(role))
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args)
        return {"role": role, "sql": sql, "result": "allowed"}
    except psycopg2.Error as exc:
        return {"role": role, "sql": sql, "result": "refused",
                "error": (exc.pgerror or str(exc)).strip().splitlines()[0]}
    finally:
        conn.rollback()
        conn.close()

"""Idempotent seed script: generates bcrypt password hashes for demo employees."""

from __future__ import annotations

import os
import sys

import bcrypt
import psycopg

DEFAULT_EMPLOYEES = ("E101", "E102", "E103")


def seed_credentials() -> None:
    db_url = os.environ.get("APP_DB_URL")
    if not db_url:
        raise RuntimeError("APP_DB_URL environment variable is required.")
    default_pw = os.environ.get("SEED_DEFAULT_PASSWORD", "Password123!")
    pw_hash = bcrypt.hashpw(default_pw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            for emp_id in DEFAULT_EMPLOYEES:
                cur.execute(
                    """
                    INSERT INTO employee_credentials (employee_id, password_hash)
                    VALUES (%s, %s)
                    ON CONFLICT (employee_id) DO NOTHING
                    """,
                    (emp_id, pw_hash),
                )
        conn.commit()
    print(f"Seeded credentials for {len(DEFAULT_EMPLOYEES)} employees (idempotent).")


if __name__ == "__main__":
    try:
        seed_credentials()
    except Exception as exc:
        print(f"Seed failed: {exc}", file=sys.stderr)
        sys.exit(1)

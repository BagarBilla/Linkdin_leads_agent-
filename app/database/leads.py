import sqlite3
from pathlib import Path
from datetime import datetime, timezone


DB_PATH = Path(__file__).resolve().parent / "leads.db"


def get_connection():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():

    with get_connection() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS leads (
                profile_url TEXT PRIMARY KEY,
                hr_name TEXT,
                status TEXT NOT NULL,
                initial_message TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                initial_message_at TEXT,
                error TEXT
            )
        """)

        conn.commit()


def get_lead(profile_url):

    with get_connection() as conn:

        row = conn.execute(
            "SELECT * FROM leads WHERE profile_url = ?",
            (profile_url,)
        ).fetchone()

        return dict(row) if row else None


def is_processed(profile_url):

    lead = get_lead(profile_url)

    if not lead:
        return False

    # Failed attempts can be retried in a later run.
    return lead["status"] != "ERROR"



def save_lead(
    profile_url,
    hr_name,
    status,
    initial_message=None,
    error=None,
    has_hr_replied=False,
    last_processed_hr_timestamp=None,
    last_observation_at=None,
    followup_due_at=None,
    followup_sent_at=None
):
    now = datetime.now(timezone.utc).isoformat()
    initial_message_at = now if status == "INITIAL_SENT" else None

    with get_connection() as conn:
        conn.execute("""
            INSERT INTO leads (
                profile_url,
                hr_name,
                status,
                initial_message,
                created_at,
                updated_at,
                initial_message_at,
                error,
                has_hr_replied,
                last_processed_hr_timestamp,
                last_observation_at,
                followup_due_at,
                followup_sent_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

            ON CONFLICT(profile_url) DO UPDATE SET
                hr_name = excluded.hr_name,
                status = excluded.status,
                initial_message = COALESCE(
                    excluded.initial_message,
                    leads.initial_message
                ),
                updated_at = excluded.updated_at,
                initial_message_at = COALESCE(
                    excluded.initial_message_at,
                    leads.initial_message_at
                ),
                error = excluded.error,
                has_hr_replied = COALESCE(
                    excluded.has_hr_replied,
                    leads.has_hr_replied
                ),
                last_processed_hr_timestamp = COALESCE(
                    excluded.last_processed_hr_timestamp,
                    leads.last_processed_hr_timestamp
                ),
                last_observation_at = COALESCE(
                    excluded.last_observation_at,
                    leads.last_observation_at
                ),
                followup_due_at = COALESCE(
                    excluded.followup_due_at,
                    leads.followup_due_at
                ),
                followup_sent_at = COALESCE(
                    excluded.followup_sent_at,
                    leads.followup_sent_at
                )
        """, (
            profile_url,
            hr_name,
            status,
            initial_message,
            now,
            now,
            initial_message_at,
            error,
            int(has_hr_replied) if has_hr_replied is not None else None,
            last_processed_hr_timestamp,
            last_observation_at,
            followup_due_at,
            followup_sent_at
        ))

        conn.commit()


def get_active_leads():

    active_statuses = (
        "INITIAL_SENT",
        "AWAITING_REPLY",
        "NEEDS_FOLLOWUP",
        "FOLLOWUP_SENT",
        "REPLIED"
    )

    placeholders = ", ".join("?" for _ in active_statuses)

    with get_connection() as conn:

        rows = conn.execute(
            f"""
            SELECT
                profile_url,
                hr_name,
                status,
                initial_message,
                initial_message_at,
                updated_at,
                has_hr_replied,
                last_processed_hr_timestamp,
                last_observation_at,
                followup_due_at,
                followup_sent_at
            FROM leads
            WHERE initial_message_at IS NOT NULL
            AND status IN ({placeholders})
            ORDER BY initial_message_at ASC
            """,
            active_statuses
        ).fetchall()

        return [dict(row) for row in rows]



def mark_followup_sending(profile_url):
    now = datetime.now(timezone.utc).isoformat()

    with get_connection() as conn:
        cursor = conn.execute("""
            UPDATE leads
            SET status = 'SENDING_FOLLOWUP',
                sending_followup_at = ?,
                updated_at = ?
            WHERE profile_url = ?
              AND has_hr_replied = 0
              AND followup_sent_at IS NULL
              AND status = 'NEEDS_FOLLOWUP'
        """, (now, now, profile_url))

        conn.commit()

        return cursor.rowcount == 1


def mark_followup_sent(profile_url):
    now = datetime.now(timezone.utc).isoformat()

    with get_connection() as conn:
        cursor = conn.execute("""
            UPDATE leads
            SET status = 'FOLLOWUP_SENT',
                followup_sent_at = ?,
                updated_at = ?
            WHERE profile_url = ?
              AND status = 'SENDING_FOLLOWUP'
              AND followup_sent_at IS NULL
        """, (now, now, profile_url))

        conn.commit()

        return cursor.rowcount == 1


def mark_hr_replied(
    profile_url,
    last_processed_hr_timestamp=None,
    last_observation_at=None
):
    now = datetime.now(timezone.utc).isoformat()

    with get_connection() as conn:
        cursor = conn.execute("""
            UPDATE leads
            SET has_hr_replied = 1,
                status = 'REPLIED',
                last_processed_hr_timestamp = COALESCE(
                    ?, last_processed_hr_timestamp
                ),
                last_observation_at = COALESCE(
                    ?, last_observation_at
                ),
                updated_at = ?
            WHERE profile_url = ?
        """, (
            last_processed_hr_timestamp,
            last_observation_at or now,
            now,
            profile_url
        ))

        conn.commit()

        return cursor.rowcount == 1



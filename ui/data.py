"""Read-only database and environment inspection helpers for the UI."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
LEADS_DB_PATH = BASE_DIR / "app" / "database" / "leads.db"
CHECKPOINTS_DB_PATH = BASE_DIR / "checkpoints.db"
BROCHURE_PATH = BASE_DIR / "data" / "resumes" / "Srinath_University_Placement_Brochure.pdf"
CHROMA_PATH = BASE_DIR / "data" / "chroma_db"
BROWSER_PROFILE_PATH = BASE_DIR / "browser_data" / "linkedin_profile"

load_dotenv(BASE_DIR / ".env")


def get_environment_status() -> dict[str, Any]:
    """Return non-sensitive readiness checks for local configuration and storage."""
    google_key_present = bool(os.getenv("GOOGLE_API_KEY", "").strip())
    brochure_exists = BROCHURE_PATH.is_file()
    chroma_exists = CHROMA_PATH.exists() and any(CHROMA_PATH.iterdir()) if CHROMA_PATH.exists() else False
    browser_profile_exists = (
        BROWSER_PROFILE_PATH.exists() and any(BROWSER_PROFILE_PATH.iterdir())
        if BROWSER_PROFILE_PATH.exists()
        else False
    )
    return {
        "google_api_key_set": google_key_present,
        "brochure_exists": brochure_exists,
        "brochure_name": BROCHURE_PATH.name,
        "chroma_ready": chroma_exists,
        "browser_profile_exists": browser_profile_exists,
        "leads_db_exists": LEADS_DB_PATH.is_file(),
        "checkpoints_db_exists": CHECKPOINTS_DB_PATH.is_file(),
    }


def load_all_leads_df() -> pd.DataFrame:
    """Load all rows from app/database/leads.db into a DataFrame."""
    expected_cols = [
        "profile_url",
        "hr_name",
        "status",
        "initial_message",
        "created_at",
        "updated_at",
        "initial_message_at",
        "has_hr_replied",
        "last_processed_hr_timestamp",
        "last_observation_at",
        "followup_due_at",
        "followup_sent_at",
        "error",
    ]
    if not LEADS_DB_PATH.is_file():
        return pd.DataFrame(columns=expected_cols)

    with sqlite3.connect(LEADS_DB_PATH) as conn:
        table_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='leads'"
        ).fetchone()
        if not table_exists:
            return pd.DataFrame(columns=expected_cols)

        df = pd.read_sql_query(
            "SELECT * FROM leads ORDER BY updated_at DESC",
            conn,
        )

    for col in expected_cols:
        if col not in df.columns:
            df[col] = None

    if "has_hr_replied" in df.columns:
        df["has_hr_replied"] = df["has_hr_replied"].fillna(0).astype(bool)

    return df


def get_lead_summary_counts() -> dict[str, int]:
    """Compute summary KPI counts from the leads table."""
    df = load_all_leads_df()
    if df.empty:
        return {
            "total": 0,
            "awaiting_reply": 0,
            "replied": 0,
            "needs_followup": 0,
            "followup_sent": 0,
            "errors": 0,
        }

    statuses = df["status"].fillna("").astype(str)
    return {
        "total": int(len(df)),
        "awaiting_reply": int(statuses.isin(["INITIAL_SENT", "AWAITING_REPLY"]).sum()),
        "replied": int((statuses == "REPLIED").sum()),
        "needs_followup": int(statuses.isin(["NEEDS_FOLLOWUP", "SENDING_FOLLOWUP"]).sum()),
        "followup_sent": int((statuses == "FOLLOWUP_SENT").sum()),
        "errors": int((statuses == "ERROR").sum()),
    }


def list_checkpoint_thread_ids() -> list[str]:
    """Return all distinct thread_ids stored in checkpoints.db."""
    if not CHECKPOINTS_DB_PATH.is_file():
        return []

    with sqlite3.connect(CHECKPOINTS_DB_PATH) as conn:
        table_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='checkpoints'"
        ).fetchone()
        if not table_exists:
            return []

        rows = conn.execute(
            "SELECT DISTINCT thread_id FROM checkpoints ORDER BY thread_id"
        ).fetchall()
    return [row[0] for row in rows if row and row[0]]


def get_chroma_collection_stats() -> dict[str, Any]:
    """Inspect ChromaDB chunk count and metadata without modifying the store."""
    if not CHROMA_PATH.exists():
        return {"exists": False, "chunk_count": 0, "sources": []}

    try:
        from app.knowledge.retriever import get_vector_store

        store = get_vector_store()
        data = store.get(include=["metadatas"])
        ids = data.get("ids") or []
        metadatas = data.get("metadatas") or []
        sources = sorted(
            {
                str(m.get("source"))
                for m in metadatas
                if isinstance(m, dict) and m.get("source")
            }
        )
        return {
            "exists": True,
            "chunk_count": len(ids),
            "sources": sources,
        }
    except Exception as exc:
        return {
            "exists": True,
            "chunk_count": 0,
            "sources": [],
            "error": str(exc),
        }

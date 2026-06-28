"""
Skill: log-financial-anomaly
Entry points:
  - log_insight_to_sheet_impl   (public — called by the agent's tool-calling loop)
  - _get_existing_insights      (internal dedup helper, exposed for testing)

Appends a categorised insight row to the Insights_Log tab of the active
spreadsheet. Deduplicates on (category, observation) before every write.
"""

from __future__ import annotations

from datetime import datetime

from googleapiclient.errors import HttpError


def _get_existing_insights(
    sheets_service,
    spreadsheet_id: str,
    tab_name: str,
) -> set[tuple[str, str]]:
    """
    Return a set of (category, observation) pairs already present in the
    Insights_Log tab by reading columns C and D from row 2 downwards.

    Returns an empty set on HTTP error (fail-open: prefer a duplicate
    over blocking every subsequent log call).
    """
    try:
        result = (
            sheets_service.spreadsheets()
            .values()
            .get(
                spreadsheetId=spreadsheet_id,
                # Columns C (category) and D (observation), skipping header row 1
                range=f"'{tab_name}'!C2:D",
            )
            .execute()
        )
        return {
            (row[0].strip(), row[1].strip())
            for row in (result.get("values") or [])
            if len(row) >= 2 and row[0] and row[1]
        }
    except HttpError as exc:
        print(f"[INSIGHTS] Could not read existing insights for dedup check: {exc}")
        return set()


def log_insight_to_sheet_impl(
    sheets_service,
    spreadsheet_id: str,
    tab_name: str,
    category: str,
    observation: str,
    severity: str,
    time_period_compared: str = "",
) -> dict:
    """
    Append a single insight row to the Insights_Log tab.

    Deduplication: if an identical (category, observation) pair already
    exists in the tab the row is silently skipped and
    {"status": "duplicate"} is returned. This prevents Gemini's
    multi-turn analytics loop from logging the same anomaly repeatedly
    across separate runs.

    Returns one of:
      {"status": "logged",    "timestamp": "<ISO string>"}
      {"status": "duplicate", "category": "...", "observation": "..."}
      {"status": "error",     "detail": "<HTTP error string>"}
    """
    # --- Deduplication check ---
    existing = _get_existing_insights(sheets_service, spreadsheet_id, tab_name)
    if (category.strip(), observation.strip()) in existing:
        print(f"[INSIGHTS] Duplicate skipped — [{category}]: {observation[:60]}")
        return {"status": "duplicate", "category": category, "observation": observation}

    # --- Append new insight ---
    timestamp = datetime.now().isoformat(timespec="seconds")
    row = [timestamp, time_period_compared, category, observation, severity]
    try:
        sheets_service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range=f"'{tab_name}'!A2",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": [row]},
        ).execute()
        print(f"[INSIGHTS] Logged [{severity}] {category}: {observation[:60]}")
        return {"status": "logged", "timestamp": timestamp}
    except HttpError as exc:
        return {"status": "error", "detail": str(exc)}

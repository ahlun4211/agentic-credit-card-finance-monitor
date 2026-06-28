# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""
Tools gateway module for the Credit Card Finance Monitor ADK agent.
Acts as a clean controller and re-exports modules for perfect backward compatibility.
"""

from __future__ import annotations

from datetime import datetime

from . import config

# 4. Import Analysis Engine
from .analysis_engine import (
    _get_existing_insights,
    analyze_financial_data,
    fetch_historical_data_impl,
    log_insight_to_sheet_impl,
)

# 1. Import GCP authorization & services
from .config import (
    CREDENTIALS_FILE,
    SCOPES,
    TOKEN_FILE,
)

# 2. Import Email Processor functions
from .email_processor import (
    decode_email_body,
    fetch_emails_via_mcp,
    mark_emails_read,
)

# 3. Import Extraction tools & schemas
from .extraction_tools import (
    StatementRecord,
    extract_statement_with_gemini,
)
from .gcp_services import (
    get_credentials,
    get_drive_service,
    get_gemini_client,
    get_gmail_service,
    get_sheets_service,
)

# 5. Import Spreadsheet manipulation helpers & constants
from .spreadsheet_tools import (
    FOLDER_NAME,
    HEADER_ROW,
    INSIGHTS_HEADER,
    INSIGHTS_TAB,
    MONTH_NAMES,
    _format_all_existing_tabs,
    append_row_to_sheet,
    ensure_sheet_tab,
    get_existing_message_ids,
    get_or_create_folder,
    get_or_create_spreadsheet,
    get_sheet_metadata,
    setup_frozen_header,
    setup_insights_tab,
    sort_tab_by_due_date,
)

# Constants for backward-compatible naming & script access
CURRENT_YEAR = datetime.now().year
SHEET_NAME = f"Monthly_Finances_{CURRENT_YEAR}"
GEMINI_MODEL = config.GEMINI_MODEL

# Define __all__ to explicitly declare public API and prevent Ruff F401 (unused import) removals
__all__ = [
    "CREDENTIALS_FILE",
    "CURRENT_YEAR",
    "FOLDER_NAME",
    "GEMINI_MODEL",
    "HEADER_ROW",
    "INSIGHTS_HEADER",
    "INSIGHTS_TAB",
    "MONTH_NAMES",
    "SCOPES",
    "SHEET_NAME",
    "TOKEN_FILE",
    "StatementRecord",
    "_format_all_existing_tabs",
    "_get_existing_insights",
    "analyze_financial_data",
    "append_row_to_sheet",
    "decode_email_body",
    "ensure_sheet_tab",
    "extract_statement_with_gemini",
    "fetch_emails_via_mcp",
    "fetch_historical_data_impl",
    "get_credentials",
    "get_drive_service",
    "get_existing_message_ids",
    "get_gemini_client",
    "get_gmail_service",
    "get_or_create_folder",
    "get_or_create_spreadsheet",
    "get_sheet_metadata",
    "get_sheets_service",
    "get_spreadsheet_summary",
    "log_insight_to_sheet_impl",
    "mark_emails_read",
    "process_new_statements",
    "setup_frozen_header",
    "setup_insights_tab",
    "sort_tab_by_due_date",
]


# ===========================================================================
# Compound ADK Tools
# ===========================================================================


async def process_new_statements() -> dict:
    """Fetch unread statement emails via Gmail MCP, extract statement details with Gemini, and write to spreadsheet.

    Returns:
        dict: A status dict summary with processed and inserted counts.
    """
    creds = get_credentials()
    gmail_service = get_gmail_service()
    drive_service = get_drive_service()
    sheets_service = get_sheets_service()
    gemini_client = get_gemini_client()

    folder_id = get_or_create_folder(drive_service, FOLDER_NAME)
    spreadsheet_id = get_or_create_spreadsheet(
        drive_service, sheets_service, SHEET_NAME, folder_id
    )
    _format_all_existing_tabs(sheets_service, spreadsheet_id)
    existing_tabs = get_sheet_metadata(sheets_service, spreadsheet_id)

    try:
        emails = await fetch_emails_via_mcp(gmail_service, creds)
    except Exception as exc:
        print(f"[GMAIL] Failed to fetch emails: {exc}")
        return {
            "status": "error",
            "processed_count": 0,
            "message": (
                f"Failed to fetch emails: {exc}. This typically occurs when the application lacks required "
                "Gmail API permissions (e.g. read/modify scope 'https://www.googleapis.com/auth/gmail.modify'). "
                "Please verify that the correct OAuth scopes are authorized for your credentials."
            ),
        }

    if not emails:
        return {
            "status": "success",
            "processed_count": 0,
            "message": "No unread Project-Statements emails found.",
        }

    new_rows = 0
    processed_internal_ids: list[str] = []  # Gmail internal IDs for mark-as-read
    for email in emails:
        msg_id = email["message_id"]
        # internal_id is set by the direct fallback; MCP path uses the same id
        # for both dedup and batchModify since MCP exposes the internal ID.
        internal_id = email.get("internal_id", msg_id)
        subject = email["subject"]
        body = email["body"]

        # Always mark fetched emails as processed so they don't get stuck in an infinite loop
        processed_internal_ids.append(internal_id)

        if not body.strip():
            continue

        try:
            record = extract_statement_with_gemini(gemini_client, subject, body)
            if record is None:
                print(
                    f"[GMAIL] Gemini could not extract statement details from subject: '{subject}'. Skipping."
                )
                continue

            try:
                due_dt = datetime.strptime(record.due_date, "%Y-%m-%d")
                month_tab = MONTH_NAMES[due_dt.month - 1]
            except ValueError:
                print(
                    f"[GMAIL] Invalid due date '{record.due_date}' in parsed statement. Skipping."
                )
                continue

            tab_sheet_id = ensure_sheet_tab(
                sheets_service, spreadsheet_id, month_tab, existing_tabs
            )
            setup_frozen_header(
                sheets_service, spreadsheet_id, tab_sheet_id, month_tab, HEADER_ROW
            )

            seen_ids = get_existing_message_ids(
                sheets_service, spreadsheet_id, month_tab
            )
            if msg_id in seen_ids:
                print(
                    f"[GMAIL] Email '{subject}' (ID: {msg_id}) already stored in '{month_tab}'."
                )
                continue

            append_row_to_sheet(
                sheets_service, spreadsheet_id, month_tab, record, msg_id
            )
            new_rows += 1
            sort_tab_by_due_date(
                sheets_service, spreadsheet_id, tab_sheet_id, month_tab
            )
        except Exception as exc:
            print(f"[GMAIL] Error processing email '{subject}': {exc}")

        # Introduce a small rate-limiting sleep between emails to prevent Google Sheets 429 quota limits
        import time

        time.sleep(1.5)

    # Mark every fetched email as read so it won't be picked up on the next run.
    if processed_internal_ids:
        mark_result = mark_emails_read(processed_internal_ids)
        print(f"[GMAIL] Mark-as-read: {mark_result['message']}")

    return {
        "status": "success",
        "processed_count": len(emails),
        "inserted_count": new_rows,
        "message": f"Processed {len(emails)} email(s) and inserted {new_rows} new row(s).",
    }


def get_spreadsheet_summary() -> dict:
    """Return current month's total credit card balance and row counts from spreadsheet.

    Returns:
        dict: A dictionary containing row count, total balance, and message.
    """
    try:
        sheets_service = get_sheets_service()
        drive_service = get_drive_service()
        folder_id = get_or_create_folder(drive_service, FOLDER_NAME)
        spreadsheet_id = get_or_create_spreadsheet(
            drive_service, sheets_service, SHEET_NAME, folder_id
        )
        _format_all_existing_tabs(sheets_service, spreadsheet_id)

        current_month = MONTH_NAMES[datetime.now().month - 1]
        existing_tabs = get_sheet_metadata(sheets_service, spreadsheet_id)

        if current_month not in existing_tabs:
            return {
                "status": "success",
                "current_month": current_month,
                "row_count": 0,
                "total_balance": 0.0,
                "message": f"No sheet tab exists for the current month: {current_month}.",
            }

        result = (
            sheets_service.spreadsheets()
            .values()
            .get(
                spreadsheetId=spreadsheet_id,
                range=f"'{current_month}'!A2:E",
            )
            .execute()
        )

        rows = result.get("values") or []
        row_count = len(rows)

        total_balance = 0.0
        for r in rows:
            if len(r) >= 5 and r[4]:
                try:
                    total_balance += float(str(r[4]).replace(",", "").replace("$", ""))
                except (ValueError, TypeError):
                    pass

        return {
            "status": "success",
            "current_month": current_month,
            "row_count": row_count,
            "total_balance": total_balance,
            "message": f"Current month: {current_month}. Found {row_count} statements with a total balance of ${total_balance:.2f}.",
        }
    except Exception as exc:
        return {"status": "error", "message": str(exc)}

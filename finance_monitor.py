"""
Agentic Credit Card Finance Monitor
Combines Google Workspace MCP, Gemini AI, Gmail, Drive, and Sheets APIs
to extract, deduplicate, store, and analyze credit card statement data.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Third-party imports
# ---------------------------------------------------------------------------
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from pydantic import BaseModel, Field, field_validator
from google import genai
from google.genai import types as genai_types
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

# ---------------------------------------------------------------------------
# Constants & Configuration
# ---------------------------------------------------------------------------
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]

CREDENTIALS_FILE = "credentials.json"
TOKEN_FILE = "token.json"
GMAIL_QUERY = 'label:Project-Statements is:unread'
GMAIL_MCP_URL = "https://gmailmcp.googleapis.com/mcp/v1"
FOLDER_NAME = "Agentic Credit Card Finance Monitor"
CURRENT_YEAR = datetime.now().year
SHEET_NAME = f"Monthly_Finances_{CURRENT_YEAR}"
INSIGHTS_TAB = "Insights_Log"
GEMINI_MODEL = "gemini-2.0-flash"

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

HEADER_ROW = [
    "Company", "Card Name", "Last 4 Digits", "Due Date", "Balance ($)", "Gmail Message-ID",
]

INSIGHTS_HEADER = [
    "Timestamp", "Category", "Observation", "Severity",
]

# ---------------------------------------------------------------------------
# Pydantic Schema
# ---------------------------------------------------------------------------

class StatementRecord(BaseModel):
    """Parsed credit card statement extracted from an email body."""

    company: str = Field(..., description="Issuing company / bank name")
    card_name: str = Field(..., description="Name of the credit card product")
    last_four: str = Field(..., description="Last 4 digits of the card number")
    due_date: str = Field(..., description="Payment due date in YYYY-MM-DD format")
    balance: float = Field(..., description="Current statement balance as a float")

    @field_validator("last_four")
    @classmethod
    def validate_last_four(cls, v: str) -> str:
        digits = re.sub(r"\D", "", v)
        if len(digits) != 4:
            raise ValueError(f"last_four must be exactly 4 digits, got: '{v}'")
        return digits

    @field_validator("due_date")
    @classmethod
    def validate_due_date(cls, v: str) -> str:
        # Attempt to normalise common date formats to YYYY-MM-DD
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%B %d, %Y", "%b %d, %Y", "%d-%b-%Y"):
            try:
                return datetime.strptime(v.strip(), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
        raise ValueError(f"Unrecognised due_date format: '{v}'")

    @field_validator("balance", mode="before")
    @classmethod
    def coerce_balance(cls, v: Any) -> float:
        if isinstance(v, str):
            v = re.sub(r"[$,\s]", "", v)
        return float(v)


# ---------------------------------------------------------------------------
# OAuth 2.0 Desktop Flow
# ---------------------------------------------------------------------------

def get_credentials() -> Credentials:
    """Return valid OAuth 2.0 credentials, refreshing or re-authorising as needed."""
    creds: Optional[Credentials] = None

    if Path(TOKEN_FILE).exists():
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as exc:
                print(f"[AUTH] Token refresh failed ({exc}); initiating new flow.")
                creds = None

        if not creds:
            if not Path(CREDENTIALS_FILE).exists():
                raise FileNotFoundError(
                    f"'{CREDENTIALS_FILE}' not found. Download it from Google Cloud Console "
                    "(OAuth 2.0 Desktop client) and place it in the working directory."
                )
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        Path(TOKEN_FILE).write_text(creds.to_json())
        print("[AUTH] Token saved to", TOKEN_FILE)

    return creds


# ---------------------------------------------------------------------------
# Gmail helpers (MCP + direct API fallback)
# ---------------------------------------------------------------------------

def decode_email_body(payload: dict) -> str:
    """Recursively decode a Gmail message payload into plain text."""
    parts = payload.get("parts", [])
    if not parts:
        data = payload.get("body", {}).get("data", "")
        return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace") if data else ""

    text_parts: list[str] = []
    for part in parts:
        mime = part.get("mimeType", "")
        if mime == "text/plain":
            data = part.get("body", {}).get("data", "")
            if data:
                text_parts.append(
                    base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
                )
        elif mime.startswith("multipart/"):
            text_parts.append(decode_email_body(part))

    return "\n".join(text_parts)


async def fetch_emails_via_mcp(gmail_service, creds: Credentials) -> list[dict]:
    """
    Fetch unread Project-Statements emails via Google's official remote Gmail MCP
    server (gmailmcp.googleapis.com) using the streamable-HTTP transport.

    The user's existing OAuth 2.0 access token is injected as a Bearer token in
    the Authorization header — no separate login step required.

    Falls back to the direct Gmail REST API if the MCP endpoint is unreachable
    (e.g. the gmailmcp.googleapis.com API has not been enabled in the GCP project).

    Returns a list of dicts: {message_id, subject, body}.
    """
    # Ensure the token is fresh before injecting it
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception as exc:
            print(f"[MCP] Could not refresh token before MCP call: {exc}")

    auth_headers = {"Authorization": f"Bearer {creds.token}"}

    try:
        async with streamablehttp_client(
            url=GMAIL_MCP_URL,
            headers=auth_headers,
        ) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()

                # --- Search for matching emails ---
                list_result = await session.call_tool(
                    "search_emails",
                    {"query": GMAIL_QUERY, "maxResults": 50},
                )
                raw_messages = list_result.content if hasattr(list_result, "content") else []

                emails: list[dict] = []
                for msg_stub in raw_messages:
                    msg_id = (
                        msg_stub.get("id")
                        or msg_stub.get("messageId")
                        or msg_stub.get("message_id", "")
                    )
                    if not msg_id:
                        continue

                    # --- Fetch full email detail ---
                    try:
                        detail_result = await session.call_tool(
                            "get_email",
                            {"messageId": msg_id},
                        )
                        detail = detail_result.content[0] if detail_result.content else {}
                    except Exception as detail_exc:
                        print(f"[MCP] Could not fetch detail for {msg_id}: {detail_exc}")
                        detail = {}

                    emails.append({
                        "message_id": msg_id,
                        "subject": detail.get("subject", ""),
                        "body": detail.get("body", "") or detail.get("snippet", ""),
                    })

                print(
                    f"[MCP] Fetched {len(emails)} email(s) via "
                    f"gmailmcp.googleapis.com (streamable-HTTP)."
                )
                return emails

    except Exception as exc:
        print(
            f"[MCP] Official Gmail MCP endpoint unavailable ({exc}).\n"
            f"      Ensure gmailmcp.googleapis.com is enabled in your GCP project.\n"
            f"      Falling back to direct Gmail REST API."
        )
        return _fetch_emails_direct(gmail_service)


def _fetch_emails_direct(gmail_service) -> list[dict]:
    """Direct Gmail REST API fallback for fetching unread Project-Statements emails."""
    emails: list[dict] = []
    try:
        response = (
            gmail_service.users()
            .messages()
            .list(userId="me", q=GMAIL_QUERY, maxResults=50)
            .execute()
        )
        messages = response.get("messages", [])

        for stub in messages:
            msg_id = stub["id"]
            try:
                full_msg = (
                    gmail_service.users()
                    .messages()
                    .get(userId="me", id=msg_id, format="full")
                    .execute()
                )
                headers = {
                    h["name"].lower(): h["value"]
                    for h in full_msg.get("payload", {}).get("headers", [])
                }
                body = decode_email_body(full_msg.get("payload", {}))
                emails.append({
                    "message_id": headers.get("message-id", msg_id),
                    "subject": headers.get("subject", ""),
                    "body": body,
                })
            except HttpError as inner_exc:
                print(f"[GMAIL] Could not fetch message {msg_id}: {inner_exc}")

    except HttpError as exc:
        print(f"[GMAIL] List messages failed: {exc}")

    print(f"[GMAIL] Fetched {len(emails)} emails via direct API.")
    return emails


# ---------------------------------------------------------------------------
# Gemini extraction
# ---------------------------------------------------------------------------

def extract_statement_with_gemini(
    client: genai.Client,
    email_subject: str,
    email_body: str,
) -> Optional[StatementRecord]:
    """
    Use Gemini to parse a single email into a StatementRecord.
    Returns None if extraction fails or confidence is low.
    """
    schema = {
        "type": "object",
        "properties": {
            "company": {"type": "string"},
            "card_name": {"type": "string"},
            "last_four": {"type": "string"},
            "due_date": {"type": "string"},
            "balance": {"type": "number"},
        },
        "required": ["company", "card_name", "last_four", "due_date", "balance"],
    }

    system_prompt = (
        "You are a financial data extraction specialist. "
        "Extract credit card statement data from the provided email text. "
        "Return ONLY valid JSON matching the schema with no additional text. "
        "For due_date, always output in YYYY-MM-DD format. "
        "For balance, output only the numeric value (no currency symbols). "
        "For last_four, output only the 4-digit card number suffix. "
        "If any required field cannot be found, output null for that field."
    )

    user_prompt = (
        f"Subject: {email_subject}\n\n"
        f"Email Body:\n{email_body[:8000]}"
    )

    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=user_prompt,
            config=genai_types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.0,
            ),
        )

        raw_json = response.text.strip()
        data = json.loads(raw_json)

        # Reject if any required field is null/empty
        required_fields = ["company", "card_name", "last_four", "due_date", "balance"]
        for field in required_fields:
            if data.get(field) is None or data.get(field) == "":
                print(f"[GEMINI] Null field '{field}' in extraction; skipping email.")
                return None

        return StatementRecord(**data)

    except (json.JSONDecodeError, ValueError) as exc:
        print(f"[GEMINI] Extraction parse error: {exc}")
        return None
    except Exception as exc:
        print(f"[GEMINI] API error during extraction: {exc}")
        return None


# ---------------------------------------------------------------------------
# Drive API helpers
# ---------------------------------------------------------------------------

def get_or_create_folder(drive_service, folder_name: str) -> str:
    """Return the Drive folder ID for folder_name, creating it if absent."""
    query = (
        f"name='{folder_name}' "
        f"and mimeType='application/vnd.google-apps.folder' "
        f"and trashed=false"
    )
    try:
        results = drive_service.files().list(
            q=query,
            spaces="drive",
            fields="files(id, name)",
            pageSize=1,
        ).execute()
        files = results.get("files", [])
        if files:
            folder_id = files[0]["id"]
            print(f"[DRIVE] Found existing folder '{folder_name}' → {folder_id}")
            return folder_id
    except HttpError as exc:
        print(f"[DRIVE] Folder search failed: {exc}")

    # Create folder
    try:
        metadata = {
            "name": folder_name,
            "mimeType": "application/vnd.google-apps.folder",
        }
        folder = drive_service.files().create(body=metadata, fields="id").execute()
        folder_id = folder["id"]
        print(f"[DRIVE] Created folder '{folder_name}' → {folder_id}")
        return folder_id
    except HttpError as exc:
        raise RuntimeError(f"Could not create Drive folder '{folder_name}': {exc}") from exc


# ---------------------------------------------------------------------------
# Sheets API helpers
# ---------------------------------------------------------------------------

def get_or_create_spreadsheet(
    drive_service,
    sheets_service,
    spreadsheet_name: str,
    folder_id: str,
) -> str:
    """Return the spreadsheet ID for spreadsheet_name inside folder_id, creating if absent."""
    query = (
        f"name='{spreadsheet_name}' "
        f"and mimeType='application/vnd.google-apps.spreadsheet' "
        f"and '{folder_id}' in parents "
        f"and trashed=false"
    )
    try:
        results = drive_service.files().list(
            q=query,
            spaces="drive",
            fields="files(id, name)",
            pageSize=1,
        ).execute()
        files = results.get("files", [])
        if files:
            ss_id = files[0]["id"]
            print(f"[SHEETS] Found existing spreadsheet '{spreadsheet_name}' → {ss_id}")
            return ss_id
    except HttpError as exc:
        print(f"[SHEETS] Spreadsheet search failed: {exc}")

    # Create spreadsheet
    try:
        spreadsheet_body = {
            "properties": {"title": spreadsheet_name},
            "sheets": [{"properties": {"title": MONTH_NAMES[0]}}],
        }
        spreadsheet = (
            sheets_service.spreadsheets().create(body=spreadsheet_body).execute()
        )
        ss_id = spreadsheet["spreadsheetId"]
        print(f"[SHEETS] Created spreadsheet '{spreadsheet_name}' → {ss_id}")

        # Move into the correct Drive folder
        drive_service.files().update(
            fileId=ss_id,
            addParents=folder_id,
            removeParents="root",
            fields="id, parents",
        ).execute()
        print(f"[SHEETS] Moved spreadsheet into folder {folder_id}")

        return ss_id
    except HttpError as exc:
        raise RuntimeError(f"Could not create spreadsheet '{spreadsheet_name}': {exc}") from exc


def get_sheet_metadata(sheets_service, spreadsheet_id: str) -> dict:
    """Return spreadsheet metadata (title → sheetId mapping)."""
    try:
        meta = sheets_service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        return {
            sheet["properties"]["title"]: sheet["properties"]["sheetId"]
            for sheet in meta.get("sheets", [])
        }
    except HttpError as exc:
        raise RuntimeError(f"Could not fetch spreadsheet metadata: {exc}") from exc


def ensure_sheet_tab(
    sheets_service,
    spreadsheet_id: str,
    tab_name: str,
    existing_tabs: dict,
) -> int:
    """Ensure a tab named tab_name exists; return its sheetId."""
    if tab_name in existing_tabs:
        return existing_tabs[tab_name]

    try:
        request = {
            "addSheet": {
                "properties": {"title": tab_name}
            }
        }
        response = (
            sheets_service.spreadsheets()
            .batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={"requests": [request]},
            )
            .execute()
        )
        new_sheet_id = response["replies"][0]["addSheet"]["properties"]["sheetId"]
        print(f"[SHEETS] Created tab '{tab_name}' → sheetId {new_sheet_id}")
        existing_tabs[tab_name] = new_sheet_id
        return new_sheet_id
    except HttpError as exc:
        raise RuntimeError(f"Could not create tab '{tab_name}': {exc}") from exc


def setup_frozen_header(
    sheets_service,
    spreadsheet_id: str,
    sheet_id: int,
    tab_name: str,
    headers: list[str],
) -> None:
    """
    Initialise a tab with:
      - Row 1: column headers (bold)
      - Row 2: =SUM(E:E) in column F
      - Rows 1-2 frozen
    Only runs if A1 is empty (idempotent).
    """
    try:
        current = (
            sheets_service.spreadsheets()
            .values()
            .get(spreadsheetId=spreadsheet_id, range=f"'{tab_name}'!A1")
            .execute()
        )
        if current.get("values"):
            return  # Already initialised
    except HttpError:
        pass

    # Write header row
    try:
        sheets_service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f"'{tab_name}'!A1",
            valueInputOption="USER_ENTERED",
            body={"values": [headers, ["", "", "", "", "", "=SUM(E:E)"]]},
        ).execute()
    except HttpError as exc:
        print(f"[SHEETS] Header write failed for '{tab_name}': {exc}")
        return

    requests = [
        # Freeze rows 1 & 2
        {
            "updateSheetProperties": {
                "properties": {
                    "sheetId": sheet_id,
                    "gridProperties": {"frozenRowCount": 2},
                },
                "fields": "gridProperties.frozenRowCount",
            }
        },
        # Bold the header row
        {
            "repeatCell": {
                "range": {
                    "sheetId": sheet_id,
                    "startRowIndex": 0,
                    "endRowIndex": 1,
                },
                "cell": {
                    "userEnteredFormat": {
                        "textFormat": {"bold": True},
                        "backgroundColor": {"red": 0.2, "green": 0.4, "blue": 0.8},
                        "horizontalAlignment": "CENTER",
                    }
                },
                "fields": "userEnteredFormat(textFormat,backgroundColor,horizontalAlignment)",
            }
        },
        # Alternate row banding for readability
        {
            "addBanding": {
                "bandedRange": {
                    "sheetId": sheet_id,
                    "range": {
                        "sheetId": sheet_id,
                        "startRowIndex": 2,
                        "endRowIndex": 1000,
                        "startColumnIndex": 0,
                        "endColumnIndex": len(headers),
                    },
                    "rowProperties": {
                        "firstBandColorStyle": {
                            "rgbColor": {"red": 0.95, "green": 0.95, "blue": 1.0}
                        },
                        "secondBandColorStyle": {
                            "rgbColor": {"red": 1.0, "green": 1.0, "blue": 1.0}
                        },
                    },
                }
            }
        },
    ]

    try:
        sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": requests},
        ).execute()
        print(f"[SHEETS] Frozen header initialised on tab '{tab_name}'.")
    except HttpError as exc:
        print(f"[SHEETS] Format requests failed for '{tab_name}': {exc}")


def get_existing_message_ids(
    sheets_service,
    spreadsheet_id: str,
    tab_name: str,
) -> set[str]:
    """Fetch all Gmail Message-IDs already stored in column F (index 5)."""
    try:
        result = (
            sheets_service.spreadsheets()
            .values()
            .get(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab_name}'!F3:F",
            )
            .execute()
        )
        return {
            row[0]
            for row in result.get("values", [])
            if row and row[0]
        }
    except HttpError as exc:
        print(f"[SHEETS] Could not fetch existing message IDs from '{tab_name}': {exc}")
        return set()


def append_row_to_sheet(
    sheets_service,
    spreadsheet_id: str,
    tab_name: str,
    record: StatementRecord,
    message_id: str,
) -> None:
    """Append a single statement row starting from Row 3."""
    row = [
        record.company,
        record.card_name,
        record.last_four,
        record.due_date,
        record.balance,
        message_id,
    ]
    try:
        sheets_service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range=f"'{tab_name}'!A3",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": [row]},
        ).execute()
        print(f"[SHEETS] Appended row to '{tab_name}': {record.company} / {record.card_name}")
    except HttpError as exc:
        print(f"[SHEETS] Append failed for '{tab_name}': {exc}")


def sort_tab_by_due_date(
    sheets_service,
    spreadsheet_id: str,
    sheet_id: int,
) -> None:
    """Sort rows 3+ of the sheet by Due Date (column D, index 3) ascending."""
    sort_request = {
        "sortRange": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": 2,  # Row 3 (0-indexed)
                "startColumnIndex": 0,
                "endColumnIndex": len(HEADER_ROW),
            },
            "sortSpecs": [
                {
                    "dimensionIndex": 3,  # Column D = Due Date
                    "sortOrder": "ASCENDING",
                }
            ],
        }
    }
    try:
        sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [sort_request]},
        ).execute()
        print("[SHEETS] Tab sorted by Due Date.")
    except HttpError as exc:
        print(f"[SHEETS] Sort failed: {exc}")


# ---------------------------------------------------------------------------
# Insights Log helpers
# ---------------------------------------------------------------------------

def setup_insights_tab(
    sheets_service,
    spreadsheet_id: str,
    sheet_id: int,
    tab_name: str,
) -> None:
    """Initialise the Insights_Log tab with headers (idempotent)."""
    try:
        current = (
            sheets_service.spreadsheets()
            .values()
            .get(spreadsheetId=spreadsheet_id, range=f"'{tab_name}'!A1")
            .execute()
        )
        if current.get("values"):
            return
    except HttpError:
        pass

    try:
        sheets_service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f"'{tab_name}'!A1",
            valueInputOption="USER_ENTERED",
            body={"values": [INSIGHTS_HEADER]},
        ).execute()

        sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={
                "requests": [
                    {
                        "repeatCell": {
                            "range": {
                                "sheetId": sheet_id,
                                "startRowIndex": 0,
                                "endRowIndex": 1,
                            },
                            "cell": {
                                "userEnteredFormat": {
                                    "textFormat": {"bold": True},
                                    "backgroundColor": {
                                        "red": 0.8,
                                        "green": 0.2,
                                        "blue": 0.2,
                                    },
                                }
                            },
                            "fields": "userEnteredFormat(textFormat,backgroundColor)",
                        }
                    }
                ]
            },
        ).execute()
        print(f"[SHEETS] Insights tab '{tab_name}' initialised.")
    except HttpError as exc:
        print(f"[SHEETS] Insights tab setup failed: {exc}")


def _get_existing_insights(
    sheets_service,
    spreadsheet_id: str,
    tab_name: str,
) -> set[tuple[str, str]]:
    """Return a set of (category, observation) pairs already in the Insights_Log tab."""
    try:
        result = (
            sheets_service.spreadsheets()
            .values()
            .get(
                spreadsheetId=spreadsheet_id,
                # Columns B (category) and C (observation), skipping header row 1
                range=f"'{tab_name}'!B2:C",
            )
            .execute()
        )
        return {
            (row[0].strip(), row[1].strip())
            for row in result.get("values", [])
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
) -> dict:
    """
    Append a single insight row to the Insights_Log tab.

    Deduplication: if an identical (category, observation) pair already exists
    in the tab the row is silently skipped and {"status": "duplicate"} is returned.
    This prevents Gemini's multi-turn analytics loop from logging the same anomaly
    repeatedly across separate runs.
    """
    # --- Deduplication check ---
    existing = _get_existing_insights(sheets_service, spreadsheet_id, tab_name)
    if (category.strip(), observation.strip()) in existing:
        print(f"[INSIGHTS] Duplicate skipped — [{category}]: {observation[:60]}")
        return {"status": "duplicate", "category": category, "observation": observation}

    # --- Append new insight ---
    timestamp = datetime.now().isoformat(timespec="seconds")
    row = [timestamp, category, observation, severity]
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


def fetch_historical_data_impl(
    sheets_service,
    drive_service,
    folder_id: str,
    years: list[int],
) -> dict:
    """
    Fetch aggregated monthly balance data for each requested year.
    Returns a dict keyed by year → month → list of balances.
    """
    result: dict[int, dict[str, list[float]]] = {}

    for year in years:
        sheet_title = f"Monthly_Finances_{year}"
        query = (
            f"name='{sheet_title}' "
            f"and mimeType='application/vnd.google-apps.spreadsheet' "
            f"and '{folder_id}' in parents "
            f"and trashed=false"
        )
        try:
            files = (
                drive_service.files()
                .list(q=query, spaces="drive", fields="files(id, name)", pageSize=1)
                .execute()
                .get("files", [])
            )
        except HttpError as exc:
            print(f"[HISTORY] Drive search for year {year} failed: {exc}")
            result[year] = {}
            continue

        if not files:
            print(f"[HISTORY] No spreadsheet found for year {year}.")
            result[year] = {}
            continue

        ss_id = files[0]["id"]
        year_data: dict[str, list[float]] = {}

        for month in MONTH_NAMES:
            try:
                values_result = (
                    sheets_service.spreadsheets()
                    .values()
                    .get(
                        spreadsheetId=ss_id,
                        range=f"'{month}'!E3:E",
                    )
                    .execute()
                )
                balances = []
                for row in values_result.get("values", []):
                    if row:
                        try:
                            balances.append(float(str(row[0]).replace(",", "").replace("$", "")))
                        except (ValueError, TypeError):
                            pass
                if balances:
                    year_data[month] = balances
            except HttpError:
                pass  # Tab may not exist for that month

        result[year] = year_data
        print(f"[HISTORY] Fetched data for year {year}: {len(year_data)} months.")

    return result


# ---------------------------------------------------------------------------
# Tool-Calling Analytics Loop
# ---------------------------------------------------------------------------

def run_analytics_loop(
    gemini_client: genai.Client,
    sheets_service,
    drive_service,
    spreadsheet_id: str,
    folder_id: str,
    existing_tabs: dict,
) -> None:
    """
    Prompt Gemini to analyse historical vs. current year data using tool calls.
    Gemini has access to:
      - fetch_historical_data(years): returns balance data per month per year
      - log_insight_to_sheet(category, observation, severity): logs insights
    """
    print("\n[ANALYTICS] Starting tool-calling analytics loop...")

    # Ensure Insights_Log tab exists
    insights_sheet_id = ensure_sheet_tab(
        sheets_service, spreadsheet_id, INSIGHTS_TAB, existing_tabs
    )
    setup_insights_tab(sheets_service, spreadsheet_id, insights_sheet_id, INSIGHTS_TAB)

    # --- Tool definitions ---
    fetch_tool = genai_types.Tool(
        function_declarations=[
            genai_types.FunctionDeclaration(
                name="fetch_historical_data",
                description=(
                    "Retrieve aggregated monthly credit card balance data for one or more years. "
                    "Returns a nested dict: year → month → list of float balances."
                ),
                parameters=genai_types.Schema(
                    type=genai_types.Type.OBJECT,
                    properties={
                        "years": genai_types.Schema(
                            type=genai_types.Type.ARRAY,
                            items=genai_types.Schema(type=genai_types.Type.INTEGER),
                            description="List of calendar years to retrieve, e.g. [2025, 2026].",
                        )
                    },
                    required=["years"],
                ),
            )
        ]
    )

    log_tool = genai_types.Tool(
        function_declarations=[
            genai_types.FunctionDeclaration(
                name="log_insight_to_sheet",
                description="Log a financial insight or anomaly to the Insights_Log tab.",
                parameters=genai_types.Schema(
                    type=genai_types.Type.OBJECT,
                    properties={
                        "category": genai_types.Schema(
                            type=genai_types.Type.STRING,
                            description=(
                                "Insight category. One of: 'SpendingSpike', 'DebtCreep', "
                                "'MissingStatement', 'General'."
                            ),
                        ),
                        "observation": genai_types.Schema(
                            type=genai_types.Type.STRING,
                            description="Human-readable description of the anomaly or insight.",
                        ),
                        "severity": genai_types.Schema(
                            type=genai_types.Type.STRING,
                            description="Severity level: 'Low', 'Medium', or 'High'.",
                        ),
                    },
                    required=["category", "observation", "severity"],
                ),
            )
        ]
    )

    prev_year = CURRENT_YEAR - 1
    system_prompt = (
        "You are a senior financial analyst AI. Your task is to analyse credit card spending data "
        "and identify anomalies. You have two tools available:\n"
        "1. fetch_historical_data(years): retrieves monthly balance data.\n"
        "2. log_insight_to_sheet(category, observation, severity): logs insights.\n\n"
        "Perform the following analysis:\n"
        f"a) Fetch data for years [{prev_year}, {CURRENT_YEAR}].\n"
        f"b) Compare month-by-month total balances between {prev_year} and {CURRENT_YEAR}.\n"
        "c) Identify spending spikes (>20% month-over-month or year-over-year increase).\n"
        "d) Identify debt creep (consistent upward trend across 3+ consecutive months).\n"
        "e) Identify missing statements (months with no data when prior year had data).\n"
        "f) Log ALL identified issues using log_insight_to_sheet. Be specific with amounts and percentages.\n"
        "g) Log a 'General' summary insight when done.\n"
        "Use multiple tool calls as needed. Reason carefully before each log."
    )

    contents: list[genai_types.Content] = [
        genai_types.Content(
            role="user",
            parts=[genai_types.Part(text=system_prompt)],
        )
    ]

    max_iterations = 20
    iteration = 0

    while iteration < max_iterations:
        iteration += 1
        print(f"[ANALYTICS] Gemini turn {iteration}...")

        try:
            response = gemini_client.models.generate_content(
                model=GEMINI_MODEL,
                contents=contents,
                config=genai_types.GenerateContentConfig(
                    tools=[fetch_tool, log_tool],
                    tool_config=genai_types.ToolConfig(
                        function_calling_config=genai_types.FunctionCallingConfig(
                            mode=genai_types.FunctionCallingConfigMode.AUTO,
                        )
                    ),
                    temperature=0.2,
                ),
            )
        except Exception as exc:
            print(f"[ANALYTICS] Gemini API error: {exc}")
            break

        # Append model response to history
        contents.append(
            genai_types.Content(role="model", parts=response.candidates[0].content.parts)
        )

        # Check for function calls
        function_calls = [
            part.function_call
            for part in response.candidates[0].content.parts
            if hasattr(part, "function_call") and part.function_call
        ]

        if not function_calls:
            # Model finished without requesting tools
            finish_reason = response.candidates[0].finish_reason
            print(f"[ANALYTICS] Gemini finished. Reason: {finish_reason}")
            if response.text:
                print(f"[ANALYTICS] Final summary:\n{response.text}")
            break

        # Execute each tool call and collect results
        tool_response_parts: list[genai_types.Part] = []

        for fc in function_calls:
            fn_name = fc.name
            fn_args = dict(fc.args) if fc.args else {}
            print(f"[ANALYTICS] Tool call → {fn_name}({fn_args})")

            if fn_name == "fetch_historical_data":
                years_arg = fn_args.get("years", [CURRENT_YEAR])
                tool_result = fetch_historical_data_impl(
                    sheets_service, drive_service, folder_id, years_arg
                )

            elif fn_name == "log_insight_to_sheet":
                tool_result = log_insight_to_sheet_impl(
                    sheets_service,
                    spreadsheet_id,
                    INSIGHTS_TAB,
                    fn_args.get("category", "General"),
                    fn_args.get("observation", ""),
                    fn_args.get("severity", "Low"),
                )

            else:
                tool_result = {"error": f"Unknown tool '{fn_name}'"}

            tool_response_parts.append(
                genai_types.Part(
                    function_response=genai_types.FunctionResponse(
                        name=fn_name,
                        response={"result": tool_result},
                    )
                )
            )

        contents.append(
            genai_types.Content(role="user", parts=tool_response_parts)
        )

        time.sleep(0.5)  # Respect rate limits

    if iteration >= max_iterations:
        print("[ANALYTICS] Max iterations reached; analytics loop terminated.")

    print("[ANALYTICS] Analytics loop complete.")


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

async def main() -> None:
    print("=" * 60)
    print("  Agentic Credit Card Finance Monitor")
    print(f"  Year: {CURRENT_YEAR}")
    print("=" * 60)

    # --- Auth ---
    print("\n[INIT] Authenticating with Google...")
    creds = get_credentials()

    gmail_service = build("gmail", "v1", credentials=creds)
    drive_service = build("drive", "v3", credentials=creds)
    sheets_service = build("sheets", "v4", credentials=creds)

    # --- Gemini client ---
    gemini_api_key = os.environ.get("GEMINI_API_KEY", "")
    if not gemini_api_key:
        raise EnvironmentError(
            "GEMINI_API_KEY environment variable not set. "
            "Export it before running: export GEMINI_API_KEY='your_key'"
        )
    gemini_client = genai.Client(api_key=gemini_api_key)
    print("[INIT] Gemini client ready.")

    # --- Drive: ensure folder ---
    print("\n[DRIVE] Locating/creating monitor folder...")
    folder_id = get_or_create_folder(drive_service, FOLDER_NAME)

    # --- Sheets: ensure spreadsheet ---
    print(f"\n[SHEETS] Locating/creating spreadsheet '{SHEET_NAME}'...")
    spreadsheet_id = get_or_create_spreadsheet(
        drive_service, sheets_service, SHEET_NAME, folder_id
    )

    # Load tab metadata
    existing_tabs = get_sheet_metadata(sheets_service, spreadsheet_id)

    # --- Fetch emails ---
    print("\n[GMAIL] Fetching unread Project-Statements emails...")
    emails = await fetch_emails_via_mcp(gmail_service, creds)

    if not emails:
        print("[GMAIL] No unread emails found. Proceeding to analytics.")
    else:
        print(f"[GMAIL] Processing {len(emails)} email(s)...")

    # --- Process each email ---
    new_rows = 0
    for email in emails:
        msg_id = email["message_id"]
        subject = email["subject"]
        body = email["body"]

        if not body.strip():
            print(f"[SKIP] Empty body for message '{subject}' ({msg_id})")
            continue

        print(f"\n[PROCESS] Subject: {subject[:80]}")

        # Gemini extraction
        record = extract_statement_with_gemini(gemini_client, subject, body)
        if record is None:
            print(f"[SKIP] Could not extract statement from email ({msg_id})")
            continue

        # Determine month tab from due_date
        try:
            due_dt = datetime.strptime(record.due_date, "%Y-%m-%d")
            month_tab = MONTH_NAMES[due_dt.month - 1]
        except ValueError:
            print(f"[SKIP] Invalid due_date '{record.due_date}'; cannot route to month tab.")
            continue

        # Ensure month tab exists and is initialised
        tab_sheet_id = ensure_sheet_tab(
            sheets_service, spreadsheet_id, month_tab, existing_tabs
        )
        setup_frozen_header(
            sheets_service, spreadsheet_id, tab_sheet_id, month_tab, HEADER_ROW
        )

        # Deduplication check
        seen_ids = get_existing_message_ids(sheets_service, spreadsheet_id, month_tab)
        if msg_id in seen_ids:
            print(f"[DEDUP] Message {msg_id} already recorded in '{month_tab}'; skipping.")
            continue

        # Append row
        append_row_to_sheet(sheets_service, spreadsheet_id, month_tab, record, msg_id)
        new_rows += 1

        # Sort tab by due date
        sort_tab_by_due_date(sheets_service, spreadsheet_id, tab_sheet_id)

    print(f"\n[SUMMARY] Inserted {new_rows} new statement row(s) into '{SHEET_NAME}'.")

    # --- Analytics Loop ---
    run_analytics_loop(
        gemini_client,
        sheets_service,
        drive_service,
        spreadsheet_id,
        folder_id,
        existing_tabs,
    )

    print("\n[DONE] Finance Monitor run complete.")
    print(
        f"[DONE] Spreadsheet: https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit"
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import asyncio

    asyncio.run(main())

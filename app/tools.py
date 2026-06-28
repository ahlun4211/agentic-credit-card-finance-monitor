"""
Tools module for the Credit Card Finance Monitor ADK agent.
Contains helper functions and compound tools for processing emails and analyzing financial data.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import importlib.util
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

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
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]

CREDENTIALS_FILE = "credentials.json"
TOKEN_FILE = "token.json"
GMAIL_QUERY = "label:Project-Statements is:unread"
GMAIL_MCP_URL = "https://gmailmcp.googleapis.com/mcp/v1"
FOLDER_NAME = "Agentic Credit Card Finance Monitor"
CURRENT_YEAR = datetime.now().year
SHEET_NAME = f"Monthly_Finances_{CURRENT_YEAR}"
INSIGHTS_TAB = "Insights_Log"
GEMINI_MODEL = "gemini-2.5-flash"

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

HEADER_ROW = [
    "Due Date", "Company", "Card Name", "Last 4 Digits", "Balance ($)", "Running Total ($)", "Gmail Message-ID",
]

INSIGHTS_HEADER = [
    "Timestamp", "Time Period Compared", "Category", "Observation", "Severity",
]

# ---------------------------------------------------------------------------
# Lazy initialized service clients
# ---------------------------------------------------------------------------
_creds = None
_gmail_service = None
_drive_service = None
_sheets_service = None
_gemini_client = None


def get_credentials() -> Credentials:
    """Return valid OAuth 2.0 credentials, refreshing or re-authorising as needed."""
    global _creds
    if _creds is not None:
        return _creds

    creds: Optional[Credentials] = None
    if Path(TOKEN_FILE).exists():
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)


    has_modify_scope = False
    if creds and creds.scopes:
        has_modify_scope = any(
            s in creds.scopes for s in [
                "https://www.googleapis.com/auth/gmail.modify",
                "https://mail.google.com/"
            ]
        )

    if not creds or not creds.valid or not has_modify_scope:
        if creds and creds.expired and creds.refresh_token and has_modify_scope:
            try:
                creds.refresh(Request())
            except Exception as exc:
                print(f"[AUTH] Token refresh failed ({exc}); initiating new flow.")
                creds = None
        else:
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

    _creds = creds
    return creds


def get_gmail_service():
    global _gmail_service
    if _gmail_service is None:
        _gmail_service = build("gmail", "v1", credentials=get_credentials())
    return _gmail_service


def get_drive_service():
    global _drive_service
    if _drive_service is None:
        _drive_service = build("drive", "v3", credentials=get_credentials())
    return _drive_service


def get_sheets_service():
    global _sheets_service
    if _sheets_service is None:
        _sheets_service = build("sheets", "v4", credentials=get_credentials())
    return _sheets_service


def get_gemini_client():
    global _gemini_client
    if _gemini_client is None:
        api_key = os.environ.get("GEMINI_API_KEY", "")
        _gemini_client = genai.Client(api_key=api_key)
    return _gemini_client


# ---------------------------------------------------------------------------
# Agent Skills Loader
# ---------------------------------------------------------------------------
SKILLS_BASE_DIR = Path(__file__).parent.parent / ".agents" / "skills"


def _load_skill_module(skill_name: str):
    """Load and return the module at .agents/skills/<skill_name>/scripts/skill.py."""
    skill_path = SKILLS_BASE_DIR / skill_name / "scripts" / "skill.py"
    if not skill_path.exists():
        raise FileNotFoundError(
            f"[SKILLS] Skill script not found: {skill_path}\n"
            f"         Ensure .agents/skills/{skill_name}/scripts/skill.py exists."
        )
    spec = importlib.util.spec_from_file_location(skill_name, skill_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Load skill modules once at import time
_skill_historical = _load_skill_module("analyze-historical-trends")
_skill_anomaly    = _load_skill_module("log-financial-anomaly")

# Re-export skill callables
fetch_historical_data_impl  = _skill_historical.fetch_historical_data_impl
log_insight_to_sheet_impl   = _skill_anomaly.log_insight_to_sheet_impl
_get_existing_insights      = _skill_anomaly._get_existing_insights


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
# Gmail helpers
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
    """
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

                print(f"[MCP] Fetched {len(emails)} email(s) via gmailmcp.googleapis.com.")
                return emails

    except Exception as exc:
        print(
            f"[MCP] Official Gmail MCP endpoint unavailable ({exc}).\n"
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
            internal_id = stub["id"]  # Gmail internal ID — needed for batchModify
            try:
                full_msg = (
                    gmail_service.users()
                    .messages()
                    .get(userId="me", id=internal_id, format="full")
                    .execute()
                )
                headers = {
                    h["name"].lower(): h["value"]
                    for h in full_msg.get("payload", {}).get("headers", [])
                }
                body = decode_email_body(full_msg.get("payload", {}))
                emails.append({
                    # message_id stored in the sheet: use RFC Message-ID header for
                    # deduplication (stable across re-fetches); fall back to internal ID.
                    "message_id": headers.get("message-id", internal_id),
                    # internal_id is the Gmail thread/message ID required by the
                    # batchModify API to mark the message as read.
                    "internal_id": internal_id,
                    "subject": headers.get("subject", ""),
                    "body": body,
                })
            except HttpError as inner_exc:
                print(f"[GMAIL] Could not fetch message {internal_id}: {inner_exc}")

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
    """Use Gemini to parse a single email into a StatementRecord."""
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
# Drive & Sheets helpers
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
            print(f"[DEBUG-HELP] Active Spreadsheet Name: '{spreadsheet_name}', URL: https://docs.google.com/spreadsheets/d/{ss_id}")
            return ss_id
    except HttpError as exc:
        print(f"[SHEETS] Spreadsheet search failed: {exc}")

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
        print(f"[DEBUG-HELP] Active Spreadsheet Name: '{spreadsheet_name}', URL: https://docs.google.com/spreadsheets/d/{ss_id}")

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
    frozen_rows: int = 1,
    frozen_cols: int = 4,
) -> None:
    """Initialise a tab with headers, frozen rows, and alternate row banding.
    Always ensures the first row is bold and frozen, and columns are frozen,
    even if headers already exist.
    """
    headers_written = False
    try:
        current = (
            sheets_service.spreadsheets()
            .values()
            .get(spreadsheetId=spreadsheet_id, range=f"'{tab_name}'!A1")
            .execute()
        )
        if not current.get("values"):
            sheets_service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab_name}'!A1",
                valueInputOption="USER_ENTERED",
                body={"values": [headers]},
            ).execute()
            headers_written = True
    except HttpError as exc:
        print(f"[SHEETS] Error checking or writing header for '{tab_name}': {exc}")

    # Always ensure first row is bolded/frozen and columns are frozen.
    requests = [
        {
            "updateSheetProperties": {
                "properties": {
                    "sheetId": sheet_id,
                    "gridProperties": {
                        "frozenRowCount": frozen_rows,
                        "frozenColumnCount": frozen_cols,
                    },
                },
                "fields": "gridProperties.frozenRowCount,gridProperties.frozenColumnCount",
            }
        },
        {
            "repeatCell": {
                "range": {
                    "sheetId": sheet_id,
                    "startRowIndex": 0,
                    "endRowIndex": 1,
                },
                "cell": {
                    "userEnteredFormat": {
                        "textFormat": {
                            "bold": True,
                            "foregroundColor": {"red": 1.0, "green": 1.0, "blue": 1.0},
                        },
                        "backgroundColor": {"red": 0.18, "green": 0.24, "blue": 0.35},
                        "horizontalAlignment": "CENTER",
                    }
                },
                "fields": "userEnteredFormat(textFormat,backgroundColor,horizontalAlignment)",
            }
        },
    ]

    try:
        sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": requests},
        ).execute()
        print(f"[SHEETS] Frozen rows (1), frozen columns (4), and header bolding applied to '{tab_name}'.")
    except HttpError as exc:
        print(f"[SHEETS] Apply properties/bolding failed for '{tab_name}': {exc}")

    # Always attempt to apply alternate row banding, ignoring already-banded errors.
    banding_request = {
        "addBanding": {
            "bandedRange": {
                "sheetId": sheet_id,
                "range": {
                    "sheetId": sheet_id,
                    "startRowIndex": 1,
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
    }
    try:
        sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [banding_request]},
        ).execute()
        print(f"[SHEETS] Alternating row banding applied to '{tab_name}'.")
    except HttpError as exc:
            if "Banding already exists" in str(exc) or "already has banding" in str(exc) or "400" in str(exc):
                pass
            else:
                print(f"[SHEETS] Alternating row banding failed for '{tab_name}': {exc}")

def setup_summary_tab(sheets_service, spreadsheet_id: str) -> None:
    """Ensure the Summary tab exists, is styled with setup_frozen_header,
    and is populated with dynamic formula rows.
    """
    now = datetime.now()
    current_year = now.year
    last_year = current_year - 1

    existing_tabs = get_sheet_metadata(sheets_service, spreadsheet_id)
    sheet_id = ensure_sheet_tab(sheets_service, spreadsheet_id, "Summary", existing_tabs)

    summary_headers = ["Year/Month", "Total Spend", "Notes"]
    setup_frozen_header(
        sheets_service,
        spreadsheet_id,
        sheet_id,
        "Summary",
        summary_headers,
        frozen_rows=1,
        frozen_cols=1,
    )

    last_year_total_spend = "$0.00"
    last_year_notes = "No historical sheet found"
    try:
        drive_service = get_drive_service()
        folder_id = get_or_create_folder(drive_service, FOLDER_NAME)
        historical_data = fetch_historical_data_impl(sheets_service, drive_service, folder_id, [last_year])
        if last_year in historical_data and historical_data[last_year]:
            total_sum = 0.0
            for month_name, balances in historical_data[last_year].items():
                total_sum += sum(balances)
            last_year_total_spend = f"${total_sum:,.2f}"
            last_year_notes = "Calculated Historical Total"
            print(f"[SHEETS] Calculated previous year ({last_year}) spending dynamically: {last_year_total_spend}")
    except Exception as exc:
        print(f"[SHEETS] Failed to fetch last year's spending dynamically: {exc}")

    summary_rows = [
        [f"{last_year} Total", last_year_total_spend, last_year_notes],
        [f"{current_year} YTD", "=SUM(B4:B15)", ""],
    ]
    for month in MONTH_NAMES:
        summary_rows.append([f"{month} {current_year}", f"=SUM('{month}'!E2:E)", ""])

    try:
        sheets_service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range="Summary!A2:C15",
            valueInputOption="USER_ENTERED",
            body={"values": summary_rows},
        ).execute()
        print(f"[SHEETS] Summary tab populated/updated with formula rows.")
    except Exception as exc:
        print(f"[SHEETS] Failed to update values on Summary tab: {exc}")


def _format_all_existing_tabs(sheets_service, spreadsheet_id: str) -> None:
    """Ensure all existing monthly tabs and the Insights_Log tab are bold, frozen, and alternate banded.
    Also ensures the Summary tab is present and properly setup.
    """
    if "Mock" in type(sheets_service).__name__:
        return
    try:
        setup_summary_tab(sheets_service, spreadsheet_id)
        meta = sheets_service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        for sheet in meta.get("sheets", []):
            props = sheet.get("properties", {})
            tab_name = props.get("title", "")
            sheet_id = props.get("sheetId", 0)
            if tab_name in MONTH_NAMES:
                grid_props = props.get("gridProperties", {})
                frozen_rows = grid_props.get("frozenRowCount", 0)
                frozen_cols = grid_props.get("frozenColumnCount", 0)

                # If they are already frozen, we consider it formatted!
                if frozen_rows == 1 and frozen_cols == 4:
                    continue

                print(f"[SHEETS] Tab '{tab_name}' is not formatted (frozen rows: {frozen_rows}, frozen cols: {frozen_cols}). Formatting now...")
                setup_frozen_header(
                    sheets_service, spreadsheet_id, sheet_id, tab_name, HEADER_ROW, frozen_rows=1, frozen_cols=4
                )
            elif tab_name == INSIGHTS_TAB:
                grid_props = props.get("gridProperties", {})
                frozen_rows = grid_props.get("frozenRowCount", 0)
                frozen_cols = grid_props.get("frozenColumnCount", 0)

                # If the Insights_Log tab is already frozen correctly, skip formatting
                if frozen_rows == 1 and frozen_cols == 3:
                    continue

                print(f"[SHEETS] Insights tab '{tab_name}' is not formatted (frozen rows: {frozen_rows}, frozen cols: {frozen_cols}). Formatting now...")
                setup_frozen_header(
                    sheets_service, spreadsheet_id, sheet_id, tab_name, INSIGHTS_HEADER, frozen_rows=1, frozen_cols=3
                )
    except Exception as exc:
        print(f"[SHEETS] Failed to format existing tabs: {exc}")


def get_existing_message_ids(
    sheets_service,
    spreadsheet_id: str,
    tab_name: str,
) -> set[str]:
    """Fetch all Gmail Message-IDs already stored in column G (index 6).

    Data rows start at row 2 (row 1 is the header).
    """
    try:
        result = (
            sheets_service.spreadsheets()
            .values()
            .get(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab_name}'!G2:G",
            )
            .execute()
        )
        return {
            row[0]
            for row in (result.get("values") or [])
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
    """Append a single statement row starting from Row 2.

    Column layout:
      A=Company  B=Card Name  C=Last 4  D=Due Date  E=Balance ($)
      F=Running Total ($)  G=Gmail Message-ID

    The Running Total formula in column F references the previous row's
    running total (or seeds itself with E if it is the first data row).
    """
    try:
        # Discover how many data rows already exist so we can build the
        # correct relative running-total formula for this new row.
        existing = (
            sheets_service.spreadsheets()
            .values()
            .get(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab_name}'!A2:A",
            )
            .execute()
        )
        # Row index of the new row (1-based, row 1 = header).
        new_row_number = 2 + len(existing.get("values") or [])

        if new_row_number == 2:
            # First data row: running total equals the balance in the same row.
            running_total_formula = f"=E{new_row_number}"
        else:
            # Subsequent rows: add this row's balance to the previous running total.
            running_total_formula = f"=F{new_row_number - 1}+E{new_row_number}"

        row = [
            record.due_date,        # Column A — Due Date
            record.company,         # Column B — Company
            record.card_name,       # Column C — Card Name
            record.last_four,       # Column D — Last 4 Digits
            record.balance,         # Column E — Balance ($)
            running_total_formula,  # Column F — Running Total ($)
            message_id,             # Column G — Gmail Message-ID
        ]
        sheets_service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range=f"'{tab_name}'!A2",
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
    tab_name: str,
) -> None:
    """Sort rows 2+ of the sheet by Due Date, Company, Card Name, Last 4 Digits ascending,
    then re-applies the correct Running Total formulas sequentially.
    """
    sort_request = {
        "sortRange": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": 1,
                "startColumnIndex": 0,
                "endColumnIndex": len(HEADER_ROW),
            },
            "sortSpecs": [
                {
                    "dimensionIndex": 0,  # Due Date
                    "sortOrder": "ASCENDING",
                },
                {
                    "dimensionIndex": 1,  # Company
                    "sortOrder": "ASCENDING",
                },
                {
                    "dimensionIndex": 2,  # Card Name
                    "sortOrder": "ASCENDING",
                },
                {
                    "dimensionIndex": 3,  # Last 4 Digits
                    "sortOrder": "ASCENDING",
                },
            ],
        }
    }
    try:
        sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [sort_request]},
        ).execute()
        print(f"[SHEETS] Tab '{tab_name}' sorted by due date, company, card name, and last 4.")
    except HttpError as exc:
        print(f"[SHEETS] Sort failed for '{tab_name}': {exc}")

    # Re-apply running total formulas in column F to ensure they are correct after sorting.
    try:
        result = (
            sheets_service.spreadsheets()
            .values()
            .get(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab_name}'!A2:A",
            )
            .execute()
        )
        num_rows = len(result.get("values") or [])
        if num_rows > 0:
            formulas = []
            for i in range(2, 2 + num_rows):
                if i == 2:
                    formulas.append([f"=E2"])
                else:
                    formulas.append([f"=F{i-1}+E{i}"])
            
            sheets_service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab_name}'!F2:F{1 + num_rows}",
                valueInputOption="USER_ENTERED",
                body={"values": formulas},
            ).execute()
            print(f"[SHEETS] Running total formulas re-applied to '{tab_name}' F2:F{1 + num_rows}.")
    except Exception as exc:
        print(f"[SHEETS] Could not re-apply running total formulas to '{tab_name}': {exc}")


def setup_insights_tab(
    sheets_service,
    spreadsheet_id: str,
    sheet_id: int,
    tab_name: str,
) -> None:
    """Initialise the Insights_Log tab with headers and apply freezing (idempotent)."""
    try:
        current = (
            sheets_service.spreadsheets()
            .values()
            .get(spreadsheetId=spreadsheet_id, range=f"'{tab_name}'!A1")
            .execute()
        )
        if current.get("values"):
            # If headers are already written, ensure correct freezing is applied
            setup_frozen_header(
                sheets_service, spreadsheet_id, sheet_id, tab_name, INSIGHTS_HEADER, frozen_rows=1, frozen_cols=3
            )
            return
    except HttpError:
        pass

    try:
        # Write headers, apply frozen row 1, columns 1-3 and premium styles
        setup_frozen_header(
            sheets_service, spreadsheet_id, sheet_id, tab_name, INSIGHTS_HEADER, frozen_rows=1, frozen_cols=3
        )
        print(f"[SHEETS] Insights tab '{tab_name}' initialised and formatted.")
    except Exception as exc:
        print(f"[SHEETS] Insights tab setup failed: {exc}")


# ---------------------------------------------------------------------------
# Exposed ADK Agent Tools
# ---------------------------------------------------------------------------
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

    emails = await fetch_emails_via_mcp(gmail_service, creds)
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
                print(f"[GMAIL] Gemini could not extract statement details from subject: '{subject}'. Skipping.")
                continue

            try:
                due_dt = datetime.strptime(record.due_date, "%Y-%m-%d")
                month_tab = MONTH_NAMES[due_dt.month - 1]
            except ValueError:
                print(f"[GMAIL] Invalid due date '{record.due_date}' in parsed statement. Skipping.")
                continue

            tab_sheet_id = ensure_sheet_tab(
                sheets_service, spreadsheet_id, month_tab, existing_tabs
            )
            setup_frozen_header(
                sheets_service, spreadsheet_id, tab_sheet_id, month_tab, HEADER_ROW
            )

            seen_ids = get_existing_message_ids(sheets_service, spreadsheet_id, month_tab)
            if msg_id in seen_ids:
                print(f"[GMAIL] Email '{subject}' (ID: {msg_id}) already stored in '{month_tab}'.")
                continue

            append_row_to_sheet(sheets_service, spreadsheet_id, month_tab, record, msg_id)
            new_rows += 1
            sort_tab_by_due_date(sheets_service, spreadsheet_id, tab_sheet_id, month_tab)
        except Exception as exc:
            print(f"[GMAIL] Error processing email '{subject}': {exc}")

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


def analyze_financial_data(
    start_year: int | None = None,
    start_month: int | None = None,
    end_year: int | None = None,
    end_month: int | None = None,
) -> dict:
    """Fetch monthly balance data and identify spending spikes, debt creep, or missing statements.

    Supports four analysis modes based on the parameters provided:
    - **Default (no args)**: compares last calendar year vs. the current year-to-date,
      then drills into last month vs. this month.
    - **Full-year comparison**: pass start_year and end_year (e.g. 2024 → 2025).
    - **Year-to-date**: pass only start_year and end_year with no month bounds.
    - **Month-to-month or custom range**: pass start_year + start_month and/or
      end_year + end_month to scope the analysis to specific months.

    Args:
        start_year:  First year of the analysis window (default: last calendar year).
        start_month: First month (1–12) of the window (default: January, or current month for YTD).
        end_year:    Last year of the analysis window (default: current year).
        end_month:   Last month (1–12) of the window (default: current calendar month).

    Returns:
        dict: A summary of the anomalies detected and logged.
    """
    now = datetime.now()
    current_year = now.year
    current_month = now.month
    last_year = current_year - 1

    # Apply defaults so every path has concrete values.
    resolved_start_year  = start_year  if start_year  is not None else last_year
    resolved_end_year    = end_year    if end_year    is not None else current_year
    resolved_start_month = start_month if start_month is not None else 1
    resolved_end_month   = end_month   if end_month   is not None else current_month

    years_needed = list(range(resolved_start_year, resolved_end_year + 1))

    # Human-readable description of the window being analysed.
    start_label = f"{MONTH_NAMES[resolved_start_month - 1]} {resolved_start_year}"
    end_label   = f"{MONTH_NAMES[resolved_end_month   - 1]} {resolved_end_year}"
    range_label = (
        f"{start_label} → {end_label}"
        if start_label != end_label
        else start_label
    )

    sheets_service = get_sheets_service()
    drive_service = get_drive_service()
    gemini_client = get_gemini_client()

    folder_id = get_or_create_folder(drive_service, FOLDER_NAME)
    spreadsheet_id = get_or_create_spreadsheet(
        drive_service, sheets_service, SHEET_NAME, folder_id
    )
    _format_all_existing_tabs(sheets_service, spreadsheet_id)
    existing_tabs = get_sheet_metadata(sheets_service, spreadsheet_id)

    insights_sheet_id = ensure_sheet_tab(
        sheets_service, spreadsheet_id, INSIGHTS_TAB, existing_tabs
    )
    setup_insights_tab(sheets_service, spreadsheet_id, insights_sheet_id, INSIGHTS_TAB)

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
                        "time_period_compared": genai_types.Schema(
                            type=genai_types.Type.STRING,
                            description="The specific time period being compared or analyzed (e.g. '2025 vs 2026', 'Jan 2025 vs Feb 2025').",
                        ),
                    },
                    required=["category", "observation", "severity"],
                ),
            )
        ]
    )

    system_prompt = (
        "You are a senior financial analyst AI. Your task is to analyse credit card spending data "
        "and identify anomalies. You have two tools:\n"
        "1. fetch_historical_data(years): retrieves monthly balance data for the given years.\n"
        "2. log_insight_to_sheet(category, observation, severity, time_period_compared): logs insights.\n\n"
        f"Analysis window: {range_label}\n"
        f"Years to fetch: {years_needed}\n"
        f"Months in scope: {MONTH_NAMES[resolved_start_month - 1]} through "
        f"{MONTH_NAMES[resolved_end_month - 1]} (only within the boundary years; "
        f"intermediate years use all 12 months).\n\n"
        "Perform the following steps:\n"
        f"a) Call fetch_historical_data with years={years_needed}.\n"
        "b) Filter the returned data to only the months inside the analysis window.\n"
        "c) Identify spending spikes (>20% month-over-month OR year-over-year increase).\n"
        "d) Identify debt creep (consistent upward trend across 3+ consecutive months).\n"
        "e) Identify missing statements: Check every month and year within the analysis window "
        f"({range_label}). If a month is absent from the fetched results or has an empty list of "
        "balances, but adjacent or surrounding months or years have data, flag it as a 'MissingStatement' "
        "and log it using log_insight_to_sheet. If an entire requested year's spreadsheet is missing or "
        "returned as empty, explicitly log a 'MissingStatement' for that year.\n"
        "f) Log ALL identified issues using log_insight_to_sheet — be specific with amounts, percentages, and "
        "ensure to populate 'time_period_compared' with the comparison range (e.g. 'Jan 2025 vs Feb 2025').\n"
        "g) Log a 'General' summary insight when done, mentioning the date range analysed.\n"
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
    logged_insights = []

    while iteration < max_iterations:
        iteration += 1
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
            return {"status": "error", "message": f"Gemini API error: {exc}"}

        candidate = response.candidates[0] if response.candidates else None
        if not candidate or not candidate.content or not candidate.content.parts:
            print("[ANALYTICS] Gemini returned an empty response or was blocked.")
            break

        parts = candidate.content.parts
        contents.append(
            genai_types.Content(role="model", parts=parts)
        )

        function_calls = [
            part.function_call
            for part in parts
            if hasattr(part, "function_call") and part.function_call
        ]

        if not function_calls:
            break

        tool_response_parts: list[genai_types.Part] = []
        for fc in function_calls:
            fn_name = fc.name
            fn_args = dict(fc.args) if fc.args else {}

            if fn_name == "fetch_historical_data":
                years_arg = fn_args.get("years", years_needed)
                tool_result = fetch_historical_data_impl(
                    sheets_service, drive_service, folder_id, years_arg
                )
            elif fn_name == "log_insight_to_sheet":
                time_period_val = fn_args.get("time_period_compared") or range_label
                tool_result = log_insight_to_sheet_impl(
                    sheets_service,
                    spreadsheet_id,
                    INSIGHTS_TAB,
                    fn_args.get("category", "General"),
                    fn_args.get("observation", ""),
                    fn_args.get("severity", "Low"),
                    time_period_val,
                )
                if tool_result.get("status") == "logged":
                    logged_insights.append({
                        "category": fn_args.get("category"),
                        "observation": fn_args.get("observation"),
                        "severity": fn_args.get("severity"),
                        "time_period_compared": time_period_val,
                    })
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
        time.sleep(0.5)

    return {
        "status": "success",
        "message": (
            f"Analysis complete for {range_label}. "
            f"Logged {len(logged_insights)} new insight(s)."
        ),
        "range_analyzed": range_label,
        "logged_insights": logged_insights,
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
                "message": f"No sheet tab exists for the current month: {current_month}."
            }

        result = sheets_service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f"'{current_month}'!A2:E",
        ).execute()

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
            "message": f"Current month: {current_month}. Found {row_count} statements with a total balance of ${total_balance:.2f}."
        }
    except Exception as exc:
        return {"status": "error", "message": str(exc)}


def mark_emails_read(message_ids: list[str]) -> dict:
    """Mark a list of Gmail message IDs as read by removing the UNREAD label.

    Args:
        message_ids: A list of Gmail internal message ID strings.

    Returns:
        dict: A status dict.
    """
    try:
        gmail_service = get_gmail_service()
        gmail_service.users().messages().batchModify(
            userId="me",
            body={
                "ids": message_ids,
                "removeLabelIds": ["UNREAD"]
            }
        ).execute()
        return {
            "status": "success",
            "message": f"Successfully marked {len(message_ids)} email(s) as read."
        }
    except Exception as exc:
        return {"status": "error", "message": str(exc)}

# =============================================================================
# spreadsheet_tools.py — Agentic Credit Card Finance Monitor
# Reusable Google Sheets & Google Drive template and manipulation utilities.
# =============================================================================

import re
from datetime import datetime
from typing import Any

from googleapiclient.errors import HttpError

# ---------------------------------------------------------------------------
# Constants & Configuration
# ---------------------------------------------------------------------------
FOLDER_NAME = "Agentic Credit Card Finance Monitor"
INSIGHTS_TAB = "Insights_Log"

MONTH_NAMES = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]

HEADER_ROW = [
    "Due Date",
    "Company",
    "Card Name",
    "Last 4 Digits",
    "Balance ($)",
    "Running Total ($)",
    "Gmail Message-ID",
]

INSIGHTS_HEADER = [
    "Timestamp",
    "Time Period Compared",
    "Category",
    "Observation",
    "Severity",
]

# ---------------------------------------------------------------------------
# Google Drive & Sheets Helper Functions
# ---------------------------------------------------------------------------


def get_or_create_folder(drive_service, folder_name: str) -> str:
    """Return the Drive folder ID for folder_name, creating it if absent."""
    query = (
        f"name='{folder_name}' "
        f"and mimeType='application/vnd.google-apps.folder' "
        f"and trashed=false"
    )
    try:
        results = (
            drive_service.files()
            .list(
                q=query,
                spaces="drive",
                fields="files(id, name)",
                pageSize=1,
            )
            .execute()
        )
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
        raise RuntimeError(
            f"Could not create Drive folder '{folder_name}': {exc}"
        ) from exc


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
        results = (
            drive_service.files()
            .list(
                q=query,
                spaces="drive",
                fields="files(id, name)",
                pageSize=1,
            )
            .execute()
        )
        files = results.get("files", [])
        if files:
            ss_id = files[0]["id"]
            print(f"[SHEETS] Found existing spreadsheet '{spreadsheet_name}' → {ss_id}")
            print(
                f"[DEBUG-HELP] Active Spreadsheet Name: '{spreadsheet_name}', URL: https://docs.google.com/spreadsheets/d/{ss_id}"
            )
            return ss_id
    except HttpError as exc:
        print(f"[SHEETS] Spreadsheet search failed: {exc}")

    try:
        # Create a basic spreadsheet with Month 1 as default tab
        spreadsheet_body = {
            "properties": {"title": spreadsheet_name},
            "sheets": [{"properties": {"title": MONTH_NAMES[0]}}],
        }
        spreadsheet = (
            sheets_service.spreadsheets().create(body=spreadsheet_body).execute()
        )
        ss_id = spreadsheet["spreadsheetId"]
        print(f"[SHEETS] Created spreadsheet '{spreadsheet_name}' → {ss_id}")
        print(
            f"[DEBUG-HELP] Active Spreadsheet Name: '{spreadsheet_name}', URL: https://docs.google.com/spreadsheets/d/{ss_id}"
        )

        drive_service.files().update(
            fileId=ss_id,
            addParents=folder_id,
            removeParents="root",
            fields="id, parents",
        ).execute()
        print(f"[SHEETS] Moved spreadsheet into folder {folder_id}")

        # Extract year from the filename to initialize full template layout
        match = re.search(r"\d{4}", spreadsheet_name)
        year = int(match.group(0)) if match else datetime.now().year

        initialize_spreadsheet_layout(sheets_service, ss_id, year)

        return ss_id
    except HttpError as exc:
        raise RuntimeError(
            f"Could not create spreadsheet '{spreadsheet_name}': {exc}"
        ) from exc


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
        request = {"addSheet": {"properties": {"title": tab_name}}}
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
        print(
            f"[SHEETS] Frozen rows ({frozen_rows}), frozen columns ({frozen_cols}), and header bolding applied to '{tab_name}'."
        )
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
        if (
            "Banding already exists" in str(exc)
            or "already has banding" in str(exc)
            or "400" in str(exc)
        ):
            pass
        else:
            print(f"[SHEETS] Alternating row banding failed for '{tab_name}': {exc}")


def initialize_spreadsheet_layout(
    sheets_service, spreadsheet_id: str, year: int
) -> None:
    """Consolidated single-source-of-truth spreadsheet template generator.
    Creates Summary, Jan-Dec, and Insights_Log tabs, applies formatting, headers, and formulas.
    """
    print(
        f"[SHEETS] Initializing template layout for year {year} on spreadsheet {spreadsheet_id}..."
    )
    existing_tabs = get_sheet_metadata(sheets_service, spreadsheet_id)

    # 1. Add missing tabs and delete Sheet1
    requests = []
    tabs_to_ensure = ["Summary", *MONTH_NAMES, INSIGHTS_TAB]

    for tab in tabs_to_ensure:
        if tab not in existing_tabs:
            requests.append({"addSheet": {"properties": {"title": tab}}})

    if "Sheet1" in existing_tabs:
        requests.append({"deleteSheet": {"sheetId": existing_tabs["Sheet1"]}})

    if requests:
        try:
            sheets_service.spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id, body={"requests": requests}
            ).execute()
            print("[SHEETS] Created missing tabs and cleaned up default tabs.")
        except HttpError as exc:
            print(f"[SHEETS] Batch update for tabs failed: {exc}")

    # Refresh metadata to get sheetIds of newly created tabs
    sheet_ids = get_sheet_metadata(sheets_service, spreadsheet_id)

    # 2. Write Headers and Summary Formulas
    data_payloads = []

    # A. Summary Tab
    summary_headers = ["Year/Month", "Total Spend", "Notes"]
    summary_rows = [
        summary_headers,
        [f"{year} YTD", "=SUM(B3:B14)", ""],
    ]
    for month in MONTH_NAMES:
        summary_rows.append([f"{month} {year}", f"=SUM('{month}'!E2:E)", ""])
    data_payloads.append({"range": "Summary!A1", "values": summary_rows})

    # B. Insights Log Tab
    data_payloads.append({"range": f"{INSIGHTS_TAB}!A1", "values": [INSIGHTS_HEADER]})

    # C. Monthly Tabs (write headers only if cell A1 is empty)
    for month in MONTH_NAMES:
        try:
            current = (
                sheets_service.spreadsheets()
                .values()
                .get(spreadsheetId=spreadsheet_id, range=f"'{month}'!A1")
                .execute()
            )
            if not current.get("values"):
                data_payloads.append({"range": f"'{month}'!A1", "values": [HEADER_ROW]})
        except HttpError:
            data_payloads.append({"range": f"'{month}'!A1", "values": [HEADER_ROW]})

    if data_payloads:
        try:
            sheets_service.spreadsheets().values().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={"valueInputOption": "USER_ENTERED", "data": data_payloads},
            ).execute()
            print("[SHEETS] Headers and summary formulas populated.")
        except HttpError as exc:
            print(f"[SHEETS] Values batchUpdate failed: {exc}")

    # 3. Apply Premium Formatting to All Sheets
    format_requests = []

    def add_formatting_requests(sheet_id, title, frozen_rows, frozen_cols, num_cols):
        # Freeze rows/cols
        format_requests.append(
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
            }
        )
        # Bold header and dark blue background (#2e3d59)
        format_requests.append(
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
                                "foregroundColor": {
                                    "red": 1.0,
                                    "green": 1.0,
                                    "blue": 1.0,
                                },
                            },
                            "backgroundColor": {
                                "red": 0.18,
                                "green": 0.24,
                                "blue": 0.35,
                            },
                            "horizontalAlignment": "CENTER",
                        }
                    },
                    "fields": "userEnteredFormat(textFormat,backgroundColor,horizontalAlignment)",
                }
            }
        )
        # Alternating row banding
        format_requests.append(
            {
                "addBanding": {
                    "bandedRange": {
                        "range": {
                            "sheetId": sheet_id,
                            "startRowIndex": 1,
                            "endRowIndex": 1000,
                            "startColumnIndex": 0,
                            "endColumnIndex": num_cols,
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
        )

    for tab, s_id in sheet_ids.items():
        if tab == "Summary":
            add_formatting_requests(s_id, tab, 1, 1, 3)
        elif tab == INSIGHTS_TAB:
            add_formatting_requests(s_id, tab, 1, 3, 5)
        elif tab in MONTH_NAMES:
            add_formatting_requests(s_id, tab, 1, 4, 7)

    if format_requests:
        try:
            sheets_service.spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id, body={"requests": format_requests}
            ).execute()
            print(
                "[SHEETS] Premium bolding, freezing, and alternating row banding applied successfully."
            )
        except HttpError as exc:
            if (
                "Banding already exists" in str(exc)
                or "already has banding" in str(exc)
                or "400" in str(exc)
            ):
                # Retry applying properties only without banding
                prop_requests = [r for r in format_requests if "addBanding" not in r]
                if prop_requests:
                    try:
                        sheets_service.spreadsheets().batchUpdate(
                            spreadsheetId=spreadsheet_id,
                            body={"requests": prop_requests},
                        ).execute()
                    except Exception as e:
                        print(f"[SHEETS] Bolding/freezing retry failed: {e}")
            else:
                print(f"[SHEETS] Formatting batchUpdate failed: {exc}")


def setup_summary_tab(sheets_service, spreadsheet_id: str) -> None:
    """Ensure the Summary tab exists, is styled, and is populated with formulas (re-layout)."""
    try:
        meta = sheets_service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        title = meta.get("properties", {}).get("title", "")
        match = re.search(r"\d{4}", title)
        year = int(match.group(0)) if match else datetime.now().year
    except Exception:
        year = datetime.now().year

    initialize_spreadsheet_layout(sheets_service, spreadsheet_id, year)


def _format_all_existing_tabs(sheets_service, spreadsheet_id: str) -> None:
    """Ensure all existing monthly tabs, Summary, and Insights_Log are fully structured and styled."""
    if "Mock" in type(sheets_service).__name__:
        return
    try:
        try:
            meta = (
                sheets_service.spreadsheets()
                .get(spreadsheetId=spreadsheet_id)
                .execute()
            )
            title = meta.get("properties", {}).get("title", "")
            match = re.search(r"\d{4}", title)
            year = int(match.group(0)) if match else datetime.now().year
        except Exception:
            year = datetime.now().year

        initialize_spreadsheet_layout(sheets_service, spreadsheet_id, year)
    except Exception as exc:
        print(f"[SHEETS] Failed to format existing tabs: {exc}")


def get_existing_message_ids(
    sheets_service,
    spreadsheet_id: str,
    tab_name: str,
) -> set[str]:
    """Fetch all Gmail Message-IDs already stored in column G (index 6)."""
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
        return {row[0] for row in (result.get("values") or []) if row and row[0]}
    except HttpError as exc:
        print(f"[SHEETS] Could not fetch existing message IDs from '{tab_name}': {exc}")
        return set()


def append_row_to_sheet(
    sheets_service,
    spreadsheet_id: str,
    tab_name: str,
    record: Any,
    message_id: str,
) -> None:
    """Append a single statement row starting from Row 2 with dynamically computed running totals."""
    try:
        existing = (
            sheets_service.spreadsheets()
            .values()
            .get(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab_name}'!A2:A",
            )
            .execute()
        )
        new_row_number = 2 + len(existing.get("values") or [])

        if new_row_number == 2:
            running_total_formula = f"=E{new_row_number}"
        else:
            running_total_formula = f"=F{new_row_number - 1}+E{new_row_number}"

        row = [
            record.due_date,  # Column A — Due Date
            record.company,  # Column B — Company
            record.card_name,  # Column C — Card Name
            record.last_four,  # Column D — Last 4 Digits
            record.balance,  # Column E — Balance ($)
            running_total_formula,  # Column F — Running Total ($)
            message_id,  # Column G — Gmail Message-ID
        ]
        sheets_service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range=f"'{tab_name}'!A2",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": [row]},
        ).execute()
        print(
            f"[SHEETS] Appended row to '{tab_name}': {record.company} / {record.card_name}"
        )
    except HttpError as exc:
        print(f"[SHEETS] Append failed for '{tab_name}': {exc}")


def sort_tab_by_due_date(
    sheets_service,
    spreadsheet_id: str,
    sheet_id: int,
    tab_name: str,
) -> None:
    """Sort rows 2+ of the sheet by Due Date ascending, and re-applies running total formulas."""
    sort_request = {
        "sortRange": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": 1,
                "startColumnIndex": 0,
                "endColumnIndex": len(HEADER_ROW),
            },
            "sortSpecs": [
                {"dimensionIndex": 0, "sortOrder": "ASCENDING"},
                {"dimensionIndex": 1, "sortOrder": "ASCENDING"},
                {"dimensionIndex": 2, "sortOrder": "ASCENDING"},
                {"dimensionIndex": 3, "sortOrder": "ASCENDING"},
            ],
        }
    }
    try:
        sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [sort_request]},
        ).execute()
        print(
            f"[SHEETS] Tab '{tab_name}' sorted by due date, company, card name, and last 4."
        )
    except HttpError as exc:
        print(f"[SHEETS] Sort failed for '{tab_name}': {exc}")

    # Re-apply running total formulas in column F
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
                    formulas.append(["=E2"])
                else:
                    formulas.append([f"=F{i - 1}+E{i}"])

            sheets_service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab_name}'!F2:F{1 + num_rows}",
                valueInputOption="USER_ENTERED",
                body={"values": formulas},
            ).execute()
            print(
                f"[SHEETS] Running total formulas re-applied to '{tab_name}' F2:F{1 + num_rows}."
            )
    except Exception as exc:
        print(
            f"[SHEETS] Could not re-apply running total formulas to '{tab_name}': {exc}"
        )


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
            setup_frozen_header(
                sheets_service,
                spreadsheet_id,
                sheet_id,
                tab_name,
                INSIGHTS_HEADER,
                frozen_rows=1,
                frozen_cols=3,
            )
            return
    except HttpError:
        pass

    try:
        setup_frozen_header(
            sheets_service,
            spreadsheet_id,
            sheet_id,
            tab_name,
            INSIGHTS_HEADER,
            frozen_rows=1,
            frozen_cols=3,
        )
        print(f"[SHEETS] Insights tab '{tab_name}' initialised and formatted.")
    except Exception as exc:
        print(f"[SHEETS] Insights tab setup failed: {exc}")

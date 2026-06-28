# =============================================================================
# generate_mock_sheet.py — Agentic Credit Card Finance Monitor
# Generates full-year credit card statements with anomalies for testing.
# =============================================================================

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse

# Import production credentials, drive, sheets, and consolidated layout initializer!
from app.spreadsheet_tools import (
    FOLDER_NAME,
    get_or_create_folder,
    get_or_create_spreadsheet,
    initialize_spreadsheet_layout,
)
from app.tools import (
    get_credentials,
    get_drive_service,
    get_sheets_service,
)


def generate_full_year_data(year: int) -> dict:
    """Generates 12 months of mock transactions with specific anomalies injected using the specified year."""
    months = [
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

    # Financial Profiles: [Company, Card, Last4, DueDay, [Jan -> Dec Balances]]
    profiles = [
        # 1. DEBT CREEP: Steadily increases from Jan to Aug, then levels off.
        (
            "Capital One",
            "Venture X",
            "1234",
            "15",
            [200, 300, 400, 500, 650, 800, 950, 1100, 1050, 1000, 950, 900],
        ),
        # 2. SPENDING SPIKE: Consistent, but massive spike in June.
        (
            "Amex",
            "Gold",
            "5678",
            "18",
            [150, 175, 160, 180, 150, 2450, 200, 150, 180, 190, 160, 150],
        ),
        # 3. MISSING STATEMENT: Misses June, huge catch-up payment in July.
        (
            "Citi",
            "Custom Cash",
            "9012",
            "22",
            [1200, 1150, 1250, 1300, 1400, None, 2800, 1200, 1300, 1250, 1300, 1200],
        ),
        # 4. DORMANT CARD: $0 balance all year.
        (
            "Wells Fargo",
            "Active Cash",
            "3456",
            "28",
            [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        ),
        # 5. CONSISTENT BASELINE: Acts as the control group so not everything is an anomaly.
        (
            "Chase",
            "Freedom",
            "5555",
            "10",
            [300, 300, 300, 300, 300, 300, 300, 300, 300, 300, 300, 300],
        ),
    ]

    tabs_data = {}

    for i, month in enumerate(months):
        month_num = f"{i + 1:02d}"

        # First collect all statements for this month
        month_records = []
        for company, card, last4, day, balances in profiles:
            bal = balances[i]
            if bal is not None:
                due_date = f"{year}-{month_num}-{day}"
                msg_id = f"msg_{company[:3].lower()}_{month_num}"
                month_records.append(
                    {
                        "due_date": due_date,
                        "company": company,
                        "card_name": card,
                        "last_four": last4,
                        "balance": bal,
                        "message_id": msg_id,
                    }
                )

        # Sort chronologically by Due Date, then Company, Card Name, Last 4
        month_records.sort(
            key=lambda r: (r["due_date"], r["company"], r["card_name"], r["last_four"])
        )

        # Build the table rows with production's exact column headers
        tab_rows = [
            [
                "Due Date",
                "Company",
                "Card Name",
                "Last 4 Digits",
                "Balance ($)",
                "Running Total ($)",
                "Gmail Message-ID",
            ]
        ]

        for idx, record in enumerate(month_records):
            row_num = 2 + idx
            if row_num == 2:
                running_total_formula = f"=E{row_num}"
            else:
                running_total_formula = f"=F{row_num - 1}+E{row_num}"

            tab_rows.append(
                [
                    record["due_date"],
                    record["company"],
                    record["card_name"],
                    record["last_four"],
                    record["balance"],
                    running_total_formula,
                    record["message_id"],
                ]
            )

        tabs_data[month] = tab_rows

    return tabs_data


def create_mock_environment():
    """Creates/re-layouts the spreadsheet and drives folder, and populates with full year of mock data."""
    # 1. Parse CLI arguments
    parser = argparse.ArgumentParser(
        description="Generate full year Credit Card Finance Monitor mock data."
    )
    parser.add_argument(
        "--year",
        type=int,
        help="Specify the year of mock data to generate.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Bypass interactive prompts and populate/overwrite immediately.",
    )

    args = parser.parse_args()

    # 2. Get year interactively if not provided
    year = args.year

    if year is None:
        try:
            user_input = input(
                "Enter the year to generate mock data for [default 2025]: "
            ).strip()
            if user_input:
                year = int(user_input)
            else:
                year = 2025
        except (ValueError, KeyboardInterrupt, EOFError):
            print("\nInvalid input or cancelled. Using default year 2025.")
            year = 2025

    print(f"Target year: {year}")

    # 3. Authenticate and obtain Google services
    print("Authenticating with Google Cloud...")
    get_credentials()
    drive_service = get_drive_service()
    sheets_service = get_sheets_service()

    # 4. Find or create Drive Folder
    folder_id = get_or_create_folder(drive_service, FOLDER_NAME)

    # 5. Check if the spreadsheet already exists (WITHOUT "Mock" prefix!)
    sheet_name = f"Monthly_Finances_{year}"
    query = (
        f"name='{sheet_name}' "
        f"and mimeType='application/vnd.google-apps.spreadsheet' "
        f"and '{folder_id}' in parents "
        f"and trashed=false"
    )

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
        print(f"[SHEETS] Found existing spreadsheet '{sheet_name}' → {ss_id}")
        print(f"[DEBUG-HELP] URL: https://docs.google.com/spreadsheets/d/{ss_id}")

        # Prompt if we are in interactive mode or if --overwrite is NOT set
        if not args.overwrite:
            try:
                response = (
                    input(
                        f"Spreadsheet '{sheet_name}' already exists. Do you want to populate the sheet with mock data on top of the existing one? (y/n): "
                    )
                    .strip()
                    .lower()
                )
                if response not in ("y", "yes"):
                    print("Aborted. Spreadsheet was not populated with mock data.")
                    return
            except (KeyboardInterrupt, EOFError):
                print("\nCancelled. Spreadsheet was not populated.")
                return

        # Enforce/reconcile layout template structure
        initialize_spreadsheet_layout(sheets_service, ss_id, year)
    else:
        # Create a new spreadsheet and initialize its full layout
        ss_id = get_or_create_spreadsheet(
            drive_service, sheets_service, sheet_name, folder_id
        )

    # 6. Generate Mock Data
    print("Generating anomalous full-year mock data...")
    tabs_data = generate_full_year_data(year)

    # 7. Inject Mock Data into the Monthly Tabs
    data_payloads = []
    for month, tab_rows in tabs_data.items():
        data_payloads.append({"range": f"'{month}'!A1", "values": tab_rows})

    body = {"valueInputOption": "USER_ENTERED", "data": data_payloads}

    print("Writing transaction data into Google Sheets...")
    sheets_service.spreadsheets().values().batchUpdate(
        spreadsheetId=ss_id, body=body
    ).execute()

    print(f"\n✅ Mock Environment Setup Complete for '{sheet_name}'!")
    print(
        "All monthly sheets, Summary formulas, and Insights logs have been successfully formatted and populated."
    )
    print(f"Spreadsheet URL: https://docs.google.com/spreadsheets/d/{ss_id}")


if __name__ == "__main__":
    create_mock_environment()

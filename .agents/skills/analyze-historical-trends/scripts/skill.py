"""
Skill: analyze-historical-trends
Entry point: fetch_historical_data_impl

Fetches aggregated monthly credit card balance data from one or more
Monthly_Finances_YYYY Google Sheets spreadsheets stored inside the
agent's designated Drive folder.
"""

from __future__ import annotations

from googleapiclient.errors import HttpError

MONTH_NAMES: list[str] = [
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


def fetch_historical_data_impl(
    sheets_service,
    drive_service,
    folder_id: str,
    years: list[int],
) -> dict:
    """
    Fetch aggregated monthly balance data for each requested year.
    Returns a dict keyed by year → month → list of balances.

    For each year the function:
    1. Searches Drive for a spreadsheet named Monthly_Finances_<year>
       inside folder_id.
    2. Reads column E (rows 3+) from each of the 12 monthly tabs.
    3. Skips non-numeric cells and missing tabs silently.

    Returns {} for a given year if no spreadsheet is found or the
    Drive search fails.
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
                        range=f"'{month}'!E2:E",
                    )
                    .execute()
                )
                balances = []
                for row in values_result.get("values") or []:
                    if row:
                        try:
                            balances.append(
                                float(str(row[0]).replace(",", "").replace("$", ""))
                            )
                        except (ValueError, TypeError):
                            pass
                if balances:
                    year_data[month] = balances
            except HttpError:
                pass  # Tab may not exist for that month yet

        result[year] = year_data
        print(f"[HISTORY] Fetched data for year {year}: {len(year_data)} months.")

    return result

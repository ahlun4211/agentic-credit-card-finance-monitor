import os.path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# If modifying these scopes, delete the file token.json.
SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive.file'
]

def generate_full_year_data(sheets_service=None, drive_service=None, folder_id=None):
    """Generates 12 months of data with specific anomalies injected, matching production layout."""
    months = ["January", "February", "March", "April", "May", "June", 
              "July", "August", "September", "October", "November", "December"]
    
    # Financial Profiles: [Company, Card, Last4, DueDay, [Jan -> Dec Balances]]
    profiles = [
        # 1. DEBT CREEP: Steadily increases from Jan to Aug, then levels off.
        ("Capital One", "Venture X", "1234", "15", 
         [200, 300, 400, 500, 650, 800, 950, 1100, 1050, 1000, 950, 900]), 
        
        # 2. SPENDING SPIKE: Consistent, but massive spike in June.
        ("Amex", "Gold", "5678", "18", 
         [150, 175, 160, 180, 150, 2450, 200, 150, 180, 190, 160, 150]), 
        
        # 3. MISSING STATEMENT: Misses June, huge catch-up payment in July.
        ("Citi", "Custom Cash", "9012", "22", 
         [1200, 1150, 1250, 1300, 1400, None, 2800, 1200, 1300, 1250, 1300, 1200]), 
        
        # 4. DORMANT CARD: $0 balance all year.
        ("Wells Fargo", "Active Cash", "3456", "28", 
         [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]), 
         
        # 5. CONSISTENT BASELINE: Acts as the control group so not everything is an anomaly.
        ("Chase", "Freedom", "5555", "10", 
         [300, 300, 300, 300, 300, 300, 300, 300, 300, 300, 300, 300]) 
    ]

    tabs_data = {}

    for i, month in enumerate(months):
        month_num = f"{i+1:02d}"
        
        # First collect all statements for this month
        month_records = []
        for company, card, last4, day, balances in profiles:
            bal = balances[i]
            if bal is not None:
                due_date = f"2025-{month_num}-{day}"
                msg_id = f"msg_{company[:3].lower()}_{month_num}"
                month_records.append({
                    "due_date": due_date,
                    "company": company,
                    "card_name": card,
                    "last_four": last4,
                    "balance": bal,
                    "message_id": msg_id
                })
        
        # Sort chronologically by Due Date, then Company, Card Name, Last 4
        month_records.sort(key=lambda r: (r["due_date"], r["company"], r["card_name"], r["last_four"]))
        
        # Build the table rows with production's exact column headers
        tab_rows = [
            ["Due Date", "Company", "Card Name", "Last 4 Digits", "Balance ($)", "Running Total ($)", "Gmail Message-ID"]
        ]
        
        for idx, record in enumerate(month_records):
            row_num = 2 + idx
            if row_num == 2:
                running_total_formula = f"=E{row_num}"
            else:
                running_total_formula = f"=F{row_num - 1}+E{row_num}"
                
            tab_rows.append([
                record["due_date"],
                record["company"],
                record["card_name"],
                record["last_four"],
                record["balance"],
                running_total_formula,
                record["message_id"]
            ])
            
        tabs_data[month] = tab_rows

    last_year_total_spend = "$0.00"
    last_year_notes = "No historical sheet found"

    if sheets_service and drive_service and folder_id:
        try:
            from app.tools import fetch_historical_data_impl
            historical_data = fetch_historical_data_impl(sheets_service, drive_service, folder_id, [2024])
            if 2024 in historical_data and historical_data[2024]:
                total_sum = 0.0
                for month_name, balances in historical_data[2024].items():
                    total_sum += sum(balances)
                last_year_total_spend = f"${total_sum:,.2f}"
                last_year_notes = "Calculated Historical Total"
                print(f"[MOCK] Calculated 2024 total spending dynamically: {last_year_total_spend}")
        except Exception as exc:
            print(f"[MOCK] Failed to dynamically look up 2024 data: {exc}")

    # Generate Summary Tab using formulas and linking to monthly tabs
    summary_data = [
        ["Year/Month", "Total Spend", "Notes"],
        ["2024 Total", last_year_total_spend, last_year_notes],
        ["2025 YTD", "=SUM(B4:B15)", ""]
    ]
    
    for month in months:
        summary_data.append([f"{month} 2025", f"=SUM('{month}'!E2:E)", ""])

    return tabs_data, summary_data

def authenticate():
    """Handles OAuth2 authentication and creates the token.json file."""
    creds = None
    if os.path.exists('token.json'):
        creds = Credentials.from_authorized_user_file('token.json', SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        with open('token.json', 'w') as token:
            token.write(creds.to_json())
    return creds

def create_mock_environment():
    """Creates the Drive folder and Sheets, populating them with anomaly data."""
    print("Starting Mock Environment Setup...")
    creds = authenticate()
    drive_service = build('drive', 'v3', credentials=creds)
    sheets_service = build('sheets', 'v4', credentials=creds)

    # 1. Create or Find the Drive Folder
    folder_name = "Agentic Credit Card Finance Monitor"
    query = f"name='{folder_name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
    results = drive_service.files().list(q=query, spaces='drive', fields='files(id, name)').execute()
    items = results.get('files', [])

    if not items:
        print(f"Creating folder: '{folder_name}'...")
        folder_metadata = {
            'name': folder_name,
            'mimeType': 'application/vnd.google-apps.folder'
        }
        folder = drive_service.files().create(body=folder_metadata, fields='id').execute()
        folder_id = folder.get('id')
    else:
        folder_id = items[0]['id']
        print(f"Found existing folder: '{folder_name}' (ID: {folder_id})")

    # 2. Create the Spreadsheet inside the folder
    sheet_name = "Mock_Monthly_Finances_2025"
    print(f"Creating spreadsheet: '{sheet_name}'...")
    file_metadata = {
        'name': sheet_name,
        'mimeType': 'application/vnd.google-apps.spreadsheet',
        'parents': [folder_id]
    }
    sheet_file = drive_service.files().create(body=file_metadata, fields='id').execute()
    spreadsheet_id = sheet_file.get('id')
    print(f"Spreadsheet created! URL: https://docs.google.com/spreadsheets/d/{spreadsheet_id}")

    # 3. Generate Data & Setup Tabs
    tabs_data, summary_data = generate_full_year_data(sheets_service, drive_service, folder_id)
    print("Configuring tabs for 12 months...")
    
    requests = [{'addSheet': {'properties': {'title': 'Summary'}}}]
    for month in tabs_data.keys():
        requests.append({'addSheet': {'properties': {'title': month}}})
    requests.append({'addSheet': {'properties': {'title': 'Insights_Log'}}})
    requests.append({'deleteSheet': {'sheetId': 0}}) # Delete default "Sheet1"

    response = sheets_service.spreadsheets().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={'requests': requests}
    ).execute()

    # Map sheet titles to sheetIds from the batchUpdate response
    replies = response.get('replies', [])
    sheet_ids = {}
    sheet_ids['Summary'] = replies[0]['addSheet']['properties']['sheetId']
    for idx, month in enumerate(tabs_data.keys()):
        sheet_ids[month] = replies[1 + idx]['addSheet']['properties']['sheetId']
    sheet_ids['Insights_Log'] = replies[13]['addSheet']['properties']['sheetId']

    # 4. Inject Mock Data into the Tabs
    print("Injecting anomalous full-year mock data...")
    data_payloads = [
        {'range': 'Summary!A1', 'values': summary_data},
        {'range': 'Insights_Log!A1', 'values': [["Timestamp", "Time Period Compared", "Category", "Observation", "Severity"]]}
    ]
    
    for month, tab_rows in tabs_data.items():
        data_payloads.append({'range': f'{month}!A1', 'values': tab_rows})
    
    body = {
        'valueInputOption': 'USER_ENTERED',
        'data': data_payloads
    }
    
    sheets_service.spreadsheets().values().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body=body
    ).execute()

    # 5. Apply Premium Formatting to All Sheets
    format_requests = []
    
    def add_sheet_formatting_requests(sheet_id, title, frozen_rows, frozen_cols, num_cols):
        # A. Freeze rows/cols
        format_requests.append({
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
        })
        # B. Bold header & dark blue background
        format_requests.append({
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
        })
        # C. Alternating row banding
        format_requests.append({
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
        })

    # Apply formatting requests to all sheets
    add_sheet_formatting_requests(sheet_ids['Summary'], 'Summary', 1, 1, 3)
    add_sheet_formatting_requests(sheet_ids['Insights_Log'], 'Insights_Log', 1, 3, 5)
    for month in tabs_data.keys():
        add_sheet_formatting_requests(sheet_ids[month], month, 1, 4, 7)
        
    print("Applying bolding, freezing, and alternating row banding to all sheets...")
    sheets_service.spreadsheets().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={'requests': format_requests}
    ).execute()

    print("\n✅ Mock Environment Setup Complete!")
    print("A full 12-month spreadsheet has been generated with hidden anomalies.")
    print("The Kaggle Grader can now run the main agent to analyze this live sheet.")

if __name__ == '__main__':
    create_mock_environment()
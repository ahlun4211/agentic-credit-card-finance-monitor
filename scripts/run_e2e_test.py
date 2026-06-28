#!/usr/bin/env python3
# ruff: noqa: E402
# =============================================================================
# run_e2e_test.py — Live End-to-End Integration Test Suite
# Automates environment resets, mock Gmail injection, agent execution,
# and programmatic Sheets-side verification with detailed visual reporting.
# =============================================================================

import sys
from pathlib import Path

# Insert project root into sys.path to resolve imports cleanly
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import base64
import subprocess
from datetime import datetime
from email.mime.text import MIMEText

from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app.agent import root_agent
from app.config import FOLDER_NAME, INSIGHTS_TAB
from app.spreadsheet_tools import get_or_create_folder
from app.tools import (
    get_credentials,
    get_drive_service,
    get_gmail_service,
    get_sheets_service,
)

# Visual/Color logging constants
C_BLUE = "\033[94m"
C_GREEN = "\033[92m"
C_YELLOW = "\033[93m"
C_RED = "\033[91m"
C_BOLD = "\033[1m"
C_RESET = "\033[0m"


def log_step(step_num: int, description: str):
    print(f"\n{C_BLUE}{C_BOLD}[STEP {step_num}/8] {description}{C_RESET}")


def log_success(message: str):
    print(f"{C_GREEN}✔ {message}{C_RESET}")


def log_warning(message: str):
    print(f"{C_YELLOW}⚠ {message}{C_RESET}")


def log_error(message: str):
    print(f"{C_RED}✘ {message}{C_RESET}")


def main():
    print(
        f"\n{C_BOLD}======================================================================{C_RESET}"
    )
    print(
        f"{C_BOLD}🚀 STARTING CREDIT CARD FINANCE MONITOR LIVE END-TO-END TEST{C_RESET}"
    )
    print(
        f"{C_BOLD}======================================================================{C_RESET}"
    )

    now = datetime.now()
    current_year = now.year
    prev_year = current_year - 1

    # Calculate next month's 15th
    if now.month == 12:
        next_month_year = now.year + 1
        next_month = 1
    else:
        next_month_year = now.year
        next_month = now.month + 1

    next_month_date = datetime(next_month_year, next_month, 15)
    next_month_name = next_month_date.strftime("%B")  # e.g., "July"
    due_date_str = next_month_date.strftime("%Y-%m-%d")  # e.g., "2026-07-15"

    # Display Warning Block to user
    print(
        f"{C_YELLOW}{C_BOLD}⚠️  WARNING: THIS LIVE INTEGRATION TEST WILL PERFORM MULTIPLE MUTATING OPERATIONS:{C_RESET}"
    )
    print(
        f"{C_YELLOW}- Configure and register the 'Project-Statements' label in your Gmail account.{C_RESET}"
    )
    print(
        f"{C_YELLOW}- Search for and mark ALL existing emails labeled 'Project-Statements' as UNREAD.{C_RESET}"
    )
    print(
        f"{C_YELLOW}- Inject/Ensure a mock statement email for '{next_month_name} {next_month_year}' exists in Gmail.{C_RESET}"
    )
    print(
        f"{C_YELLOW}- Delete/Trash any existing spreadsheets named 'Monthly_Finances_{prev_year}' and 'Monthly_Finances_{current_year}' in Drive.{C_RESET}"
    )
    print(
        f"{C_YELLOW}- Seed full year {prev_year} database with historical data to enable comparative spending trend analyses.{C_RESET}"
    )
    print(
        f"{C_YELLOW}- Programmatically trigger Gemini-powered ADK extraction and analytical agents.{C_RESET}"
    )
    print(
        f"{C_YELLOW}Ensure any real spreadsheets with these names are backed up before running the test.{C_RESET}"
    )
    print(
        f"{C_BOLD}======================================================================\n{C_RESET}"
    )

    start_time = datetime.now()

    # -------------------------------------------------------------------------
    # STEP 1: Service Initialization
    # -------------------------------------------------------------------------
    log_step(1, "Initializing Google API Service Clients")
    try:
        get_credentials()
        gmail_service = get_gmail_service()
        drive_service = get_drive_service()
        sheets_service = get_sheets_service()
        log_success("Gmail, Drive, and Sheets services initialized successfully.")
    except Exception as exc:
        log_error(f"Failed to initialize services: {exc}")
        sys.exit(1)

    # -------------------------------------------------------------------------
    # STEP 2: Configure Gmail Label and Reset Message Unread Status
    # -------------------------------------------------------------------------
    log_step(2, "Configuring 'Project-Statements' Gmail Label")
    try:
        # Find or create label
        labels_results = gmail_service.users().labels().list(userId="me").execute()
        labels = labels_results.get("labels", [])
        label_id = None
        for label in labels:
            if label["name"] == "Project-Statements":
                label_id = label["id"]
                break

        if not label_id:
            print("Label 'Project-Statements' not found. Creating it...")
            label_body = {
                "name": "Project-Statements",
                "labelListVisibility": "labelShow",
                "messageListVisibility": "show",
            }
            created_label = (
                gmail_service.users()
                .labels()
                .create(userId="me", body=label_body)
                .execute()
            )
            label_id = created_label["id"]
            log_success(
                f"Created new Gmail label 'Project-Statements' (ID: {label_id})"
            )
        else:
            log_success(
                f"Found existing Gmail label 'Project-Statements' (ID: {label_id})"
            )

        # Search for and mark all existing label messages as UNREAD
        q = "label:Project-Statements"
        messages_results = (
            gmail_service.users().messages().list(userId="me", q=q).execute()
        )
        messages = messages_results.get("messages", [])
        if messages:
            ids = [m["id"] for m in messages]
            print(
                f"Found {len(ids)} existing message(s) with label 'Project-Statements'. Marking all as UNREAD..."
            )
            gmail_service.users().messages().batchModify(
                userId="me",
                body={"ids": ids, "addLabelIds": ["UNREAD"]},
            ).execute()
            log_success(f"Marked {len(ids)} message(s) as UNREAD.")
        else:
            print("No existing messages found with label 'Project-Statements'.")

    except Exception as exc:
        log_error(f"Gmail label configuration failed: {exc}")
        sys.exit(1)

    log_step(
        3, f"Injecting Fresh Mock Statement Email ({next_month_name} {next_month_year})"
    )
    try:
        # Check if the mock email already exists in Gmail
        q_exists = f'label:Project-Statements subject:"American Express Gold Card Statement - {next_month_name} {next_month_year}"'
        existing_search = (
            gmail_service.users().messages().list(userId="me", q=q_exists).execute()
        )
        existing_msgs = existing_search.get("messages", [])

        if existing_msgs:
            log_success(
                f"Mock email for {next_month_name} {next_month_year} already exists in Gmail. Skipping injection."
            )
            # Make sure it is marked as UNREAD so the agent will process it
            msg_ids = [m["id"] for m in existing_msgs]
            gmail_service.users().messages().batchModify(
                userId="me",
                body={"ids": msg_ids, "addLabelIds": ["UNREAD"]},
            ).execute()
            log_success("Ensured existing mock email(s) are marked as UNREAD.")
        else:
            # Construct MIME email
            body_content = (
                "American Express Gold Card Statement\n"
                "Account ending in: 5678\n"
                f"Due Date: {due_date_str}\n"
                "Balance: $450.00\n"
            )
            msg = MIMEText(body_content)
            msg["to"] = "me"
            msg["from"] = "amex@americanexpress.com"
            msg["subject"] = (
                f"American Express Gold Card Statement - {next_month_name} {next_month_year}"
            )

            raw_message = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
            inserted_msg = (
                gmail_service.users()
                .messages()
                .insert(
                    userId="me",
                    body={"labelIds": ["UNREAD", label_id], "raw": raw_message},
                )
                .execute()
            )
            inserted_id = inserted_msg["id"]
            log_success(
                f"Successfully injected mock statement email (Gmail ID: {inserted_id})"
            )
    except Exception as exc:
        log_error(f"Mock email injection check/action failed: {exc}")
        sys.exit(1)

    # -------------------------------------------------------------------------
    # STEP 4: Drive Spreadsheet Cleaning
    # -------------------------------------------------------------------------
    log_step(4, "Cleaning Existing Spreadsheets from Drive")
    try:
        folder_id = get_or_create_folder(drive_service, FOLDER_NAME)
        print(f"Parent Folder '{FOLDER_NAME}' ID: {folder_id}")

        q = f"'{folder_id}' in parents and (name = 'Monthly_Finances_{prev_year}' or name = 'Monthly_Finances_{current_year}') and trashed = false"
        results = drive_service.files().list(q=q, fields="files(id, name)").execute()
        files = results.get("files", [])
        for f in files:
            print(f"Trashing existing spreadsheet '{f['name']}' (ID: {f['id']})...")
            drive_service.files().update(
                fileId=f["id"], body={"trashed": True}
            ).execute()
        log_success("Finished cleaning target spreadsheets from Drive.")
    except Exception as exc:
        log_error(f"Spreadsheet cleaning failed: {exc}")
        sys.exit(1)

    # STEP 5: Seed Historical Data via Subprocess
    # -------------------------------------------------------------------------
    log_step(5, f"Seeding {prev_year} Historical Data via Subprocess")
    try:
        cmd = [
            sys.executable,
            "scripts/generate_mock_sheet.py",
            "--year",
            str(prev_year),
            "--overwrite",
        ]
        print(f"Executing: {' '.join(cmd)}")
        result = subprocess.run(cmd, check=True, capture_output=True, text=True)
        # Print a snippet of mock sheet generation output
        lines = result.stdout.splitlines()
        for line in lines[-5:]:
            print(f"   [MOCK-SHEET] {line}")
        log_success(
            f"Seeded full-year {prev_year} database with comparative anomalies."
        )
    except subprocess.CalledProcessError as exc:
        log_error(f"Failed to seed {prev_year} data: {exc.stderr}")
        sys.exit(1)

    # -------------------------------------------------------------------------
    # STEP 6: Execute Statement Extraction Agent
    # -------------------------------------------------------------------------
    log_step(6, "Executing Ingestion/Extraction Agent")
    try:
        session_service = InMemorySessionService()
        session = session_service.create_session_sync(
            user_id="e2e_test_user", app_name="e2e_test"
        )
        runner = Runner(
            agent=root_agent, session_service=session_service, app_name="e2e_test"
        )

        prompt = "Read my unread statement emails"
        print(f"Prompting Agent: '{prompt}'")

        message = types.Content(role="user", parts=[types.Part.from_text(text=prompt)])

        events = runner.run(
            new_message=message,
            user_id="e2e_test_user",
            session_id=session.id,
            run_config=RunConfig(streaming_mode=StreamingMode.SSE),
        )

        print("\n--- Agent Thinking/Output ---")
        for event in events:
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if getattr(part, "text", None):
                        print(part.text, end="", flush=True)
                    if getattr(part, "function_calls", None):
                        for fn in part.function_calls:
                            print(f"\n🔧 [Tool Call] {fn.name}({fn.args})")
                    elif getattr(part, "function_call", None):
                        fn = part.function_call
                        print(f"\n🔧 [Tool Call] {fn.name}({fn.args})")
        print("\n-----------------------------")
        log_success("Ingestion/extraction agent execution completed.")
    except Exception as exc:
        log_error(f"Extraction agent failed to run: {exc}")
        sys.exit(1)

    # -------------------------------------------------------------------------
    # STEP 7: Execute Analytical Agent (spending trends & YoY anomalies)
    # -------------------------------------------------------------------------
    log_step(7, "Executing Analytical Agent (YoY Spending Analysis)")
    try:
        session2 = session_service.create_session_sync(
            user_id="e2e_test_user", app_name="e2e_test"
        )
        prompt2 = f"Analyze my credit card spending for {prev_year} and {current_year}"
        print(f"Prompting Agent: '{prompt2}'")

        message2 = types.Content(
            role="user", parts=[types.Part.from_text(text=prompt2)]
        )

        events2 = runner.run(
            new_message=message2,
            user_id="e2e_test_user",
            session_id=session2.id,
            run_config=RunConfig(streaming_mode=StreamingMode.SSE),
        )

        print("\n--- Agent Thinking/Output ---")
        for event in events2:
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if getattr(part, "text", None):
                        print(part.text, end="", flush=True)
                    if getattr(part, "function_calls", None):
                        for fn in part.function_calls:
                            print(f"\n🔧 [Tool Call] {fn.name}({fn.args})")
                    elif getattr(part, "function_call", None):
                        fn = part.function_call
                        print(f"\n🔧 [Tool Call] {fn.name}({fn.args})")
        print("\n-----------------------------")
        log_success("Analytical agent execution completed.")
    except Exception as exc:
        log_error(f"Analytical agent failed to run: {exc}")
        sys.exit(1)

    # -------------------------------------------------------------------------
    # STEP 8: Programmatic Assertion & Verification
    # -------------------------------------------------------------------------
    log_step(8, "Verifying Spreadsheets & Database State")
    try:
        # Search for the created Monthly_Finances_<current_year> spreadsheet
        q_target = f"'{folder_id}' in parents and name = 'Monthly_Finances_{current_year}' and trashed = false"
        results_target = (
            drive_service.files().list(q=q_target, fields="files(id, name)").execute()
        )
        files_target = results_target.get("files", [])
        if not files_target:
            raise AssertionError(
                f"Spreadsheet 'Monthly_Finances_{current_year}' was not created by the agent!"
            )

        ss_target_id = files_target[0]["id"]
        print(f"Found 'Monthly_Finances_{current_year}' Spreadsheet ID: {ss_target_id}")

        # 1. Assert Amex Gold statement data is present in Monthly_Finances_<current_year> -> next_month_name tab
        print(
            f"Asserting {next_month_name} {next_month_year} transaction row details..."
        )
        try:
            target_tab_data = (
                sheets_service.spreadsheets()
                .values()
                .get(spreadsheetId=ss_target_id, range=f"'{next_month_name}'!A1:G10")
                .execute()
            )
            target_tab_rows = target_tab_data.get("values", [])
        except Exception as exc:
            raise AssertionError(
                f"Failed to fetch '{next_month_name}' tab data: {exc}"
            ) from exc

        found_record = False
        for row in target_tab_rows:
            if len(row) >= 5:
                due_date, company, card_name, last_four, balance = (
                    row[0],
                    row[1],
                    row[2],
                    row[3],
                    row[4],
                )
                if "5678" in last_four or "Amex" in company or "Gold" in card_name:
                    print(f"   👉 Verified row in {next_month_name} tab: {row}")
                    assert due_date_str in due_date, (
                        f"Expected due date {due_date_str}, found: {due_date}"
                    )
                    assert "5678" in last_four, (
                        f"Expected last 4 digits 5678, found: {last_four}"
                    )
                    clean_bal = balance.replace("$", "").replace(",", "").strip()
                    assert float(clean_bal) == 450.00, (
                        f"Expected balance 450.00, found: {balance}"
                    )
                    found_record = True
                    break

        if not found_record:
            raise AssertionError(
                f"Mock Amex Gold statement transaction record was not written to '{next_month_name}' tab of 'Monthly_Finances_{current_year}'!"
            )
        log_success(
            f"{next_month_name} {next_month_year} transaction written and formatted correctly."
        )

        # 2. Assert YoY spending analysis successfully inserted anomalies into 'Insights_Log'
        print("Asserting YoY spending anomalies inside 'Insights_Log' tab...")
        try:
            insights_data = (
                sheets_service.spreadsheets()
                .values()
                .get(spreadsheetId=ss_target_id, range=f"'{INSIGHTS_TAB}'!A1:E20")
                .execute()
            )
            insights_rows = insights_data.get("values", [])
        except Exception as exc:
            raise AssertionError(
                f"Failed to fetch '{INSIGHTS_TAB}' data: {exc}"
            ) from exc

        print(
            f"   👉 Found {len(insights_rows) - 1} logged anomalies in {INSIGHTS_TAB}:"
        )
        for row in insights_rows[1:]:
            print(f"      - {row}")

        assert len(insights_rows) > 1, f"No anomalies logged in {INSIGHTS_TAB}!"
        log_success(
            "Analytical trends and anomalies written into Insights_Log correctly."
        )

    except Exception as exc:
        log_error(f"Verification assertion failed: {exc}")
        sys.exit(1)

    # -------------------------------------------------------------------------
    # Final Visual Execution Report
    # -------------------------------------------------------------------------
    elapsed_time = (datetime.now() - start_time).total_seconds()
    print(
        f"\n{C_BOLD}======================================================================{C_RESET}"
    )
    print(
        f"{C_GREEN}{C_BOLD}🏆 ALL END-TO-END INTEGRATION TESTS PASSED SUCCESSFULLY!{C_RESET}"
    )
    print(
        f"{C_BOLD}======================================================================{C_RESET}"
    )
    print(f"⏱  Total Elapsed Time: {elapsed_time:.2f} seconds")
    print(f"📂 Spreadsheet Location: '{FOLDER_NAME}' folder in Google Drive")
    print(
        f"🔗 {current_year} Spreadsheet Link: https://docs.google.com/spreadsheets/d/{ss_target_id}"
    )
    print(
        f"{C_BOLD}======================================================================\n{C_RESET}"
    )


if __name__ == "__main__":
    main()

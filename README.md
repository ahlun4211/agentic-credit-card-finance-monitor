# Agentic Credit Card Finance Monitor

## Project Overview

The Agentic Credit Card Finance Agent is a secure, locally-executed Model Context Protocol (MCP) pipeline designed to act as a deterministic financial concierge. It autonomously reads monthly credit card statements from a user's Gmail inbox, extracts granular financial data using an LLM, chronologically catalogs the balances into a dynamically managed Google Spreadsheet, and features an **autonomous Analytical Engine driven by LLM Tool Calling** to detect historical financial anomalies.

Built for the Google GenAI Kaggle Capstone, this project prioritizes **Data Governance, Idempotency, and Strict Token Efficiency** by decoupling the LLM's reasoning capabilities from the deterministic database execution loop, while strictly utilizing Function Calling for data analysis.

## Architecture & Design Pattern

This agent employs a hybrid architecture, combining a deterministic extraction workflow with an autonomous, tool-driven analysis loop.

* **The Extraction Brain (LLM - Deterministic Loop):** The `google-genai` model is strictly confined to parsing unstructured HTML email bodies into a typed Pydantic schema (`Company`, `Card Name`, `Last 4`, `Due Date`, `Statement Balance`).

* **The Analytics Brain (LLM - Agentic Tool Calling):** After the spreadsheet is updated, a secondary Agentic Loop is triggered. The LLM is provided with custom Python Tools (Skills). It autonomously calls:
  * `fetch_historical_data(years)`: To pull prior year and current year summaries via the Sheets API.
  * `log_insight_to_sheet(category, observation, severity)`: To write YoY/MoM spending spikes, debt creep warnings, and missing statement alerts directly into a dedicated **"Insights_Log"** tab. The tool contains deduplication logic to ensure anomalies are summarized and not repeatedly logged.

* **The Hands (Python):** Deterministic Python logic handles state management, checking for duplicates via Gmail `Message-ID`s, managing Google Drive folders, and executing safe appends to Google Sheets.

### The "Frozen Top" Spreadsheet Architecture

To prevent the LLM from accidentally corrupting aggregation formulas, the agent utilizes a "Frozen Top" layout in Google Sheets. Rows 1 and 2 are frozen headers containing a static `=SUM(E:E)` formula. The agent safely executes stateless appends from Row 3 downward and triggers a native Google Sheets `SortRangeRequest` to maintain chronological order.

## 🏆 Kaggle Capstone Criteria Met

1. **MCP Server Integration:** The agent connects to Google's official remote Gmail MCP server (`gmailmcp.googleapis.com`) using the `streamable-HTTP` transport. The user's existing OAuth 2.0 bearer token is injected directly into the `Authorization` header — no separate login step. If the endpoint is unreachable (e.g. the API is not enabled in the GCP project), the agent automatically falls back to the Gmail REST API.

2. **Custom Agent Skills & Function Calling:** Directly addresses the rubric requirement for custom tools. The agent uses the `google-genai` Function Calling API to autonomously invoke `fetch_historical_data` and `log_insight_to_sheet` during its reasoning loop.

3. **Security Features:** * **Local Execution:** Data moves directly from Google to the local machine, and back to Google Drive. No third-party databases are used.
   * **Least Privilege:** Uses strict, limited OAuth scopes (`https://www.googleapis.com/auth/gmail.readonly`, `https://www.googleapis.com/auth/spreadsheets`, and `https://www.googleapis.com/auth/drive.file`).

4. **Deployability & Documentation:** Includes an automated setup script, a live mock-data generator, and an offline test suite for frictionless grader evaluation.

## Grader Quickstart Guide

### 1. Environment Setup (`setup_gcp.sh`)

To simplify evaluation, run the included setup script to configure your Google Cloud Project:

```bash
chmod +x setup_gcp.sh
./setup_gcp.sh
```

*This script will prompt for your `PROJECT_ID`, enable the Gmail, Google Sheets, and Google Drive APIs, and provide the exact URL to configure your Desktop OAuth Consent Screen.*

### 2. Authentication

1. Download your `credentials.json` file from the Google Cloud Console.
2. Place `credentials.json` in the root directory of this project.

### 3. Staging the Environment (Mock Data)

To test the LLM's analytical capabilities without using real financial data, run the mock generator. This script autonomously builds a Google Drive folder and creates a live, multi-tab spreadsheet populated with 12 months of carefully engineered financial data (including month-over-month debt creep, spending spikes, and missing statements).

```bash
python generate_mock_sheet.py
```

### 4. Installation & Execution

Create a virtual environment, install dependencies, and run the main agent. It will connect to the Google Sheets API, process the mock data, use its custom tools, and log anomalies into the Insights tab!

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Set your Gemini API key (required before running the agent)
export GEMINI_API_KEY='your_gemini_api_key_here'

# Run the agent (A browser window will open on the first run for OAuth consent)
python finance_monitor.py
```

### 5. Running the Air-Gapped Test Suite

This project includes a mock-driven evaluation suite to prove the extraction, tool calling, and assertion logic work without making live API calls.

```bash
# Run tests offline to ensure no live API mutations occur during evaluation
GEMINI_API_KEY="" GOOGLE_APPLICATION_CREDENTIALS="" pytest test_finance_monitor.py -v
```
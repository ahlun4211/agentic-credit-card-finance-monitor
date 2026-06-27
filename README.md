# Agentic Credit Card Finance Monitor

## Project Overview

The Agentic Credit Card Finance Agent is a secure, locally-executed Model Context Protocol (MCP) pipeline designed to act as a deterministic financial concierge. It autonomously reads monthly credit card statements from a user's Gmail inbox, extracts granular financial data using an LLM, and chronologically catalogs the balances into a dynamically managed Google Spreadsheet. 

Crucially, it features an **autonomous Analytical Engine driven by the open Agent Skills standard (agentskills.io)** to detect historical financial anomalies without suffering from context rot.

Built for the Google GenAI Kaggle Capstone, this project prioritizes **Data Governance, Idempotency, and Strict Token Efficiency** by decoupling the LLM's reasoning capabilities from the deterministic database execution loop.

## Architecture & Design Pattern

This agent employs a hybrid architecture, combining a deterministic extraction workflow with an autonomous, tool-driven analysis loop.

* **The Extraction Brain (LLM - Deterministic Loop):** The `google-genai` model is strictly confined to parsing unstructured HTML email bodies into a typed Pydantic schema (`Company`, `Card Name`, `Last 4`, `Due Date`, `Statement Balance`).

* **The Analytics Brain (Agent Skills & Progressive Disclosure):** To avoid the "Context Rot" trap — a known failure mode in long agentic loops where irrelevant history degrades output quality — this project utilises isolated Agent Skills rather than massive system prompts. The agent loads skill metadata into its routing layer and only executes the full `SKILL.md` and associated Python scripts when triggered:
  * `analyze-historical-trends`: A skill folder containing the prompt instructions and Python scripts to pull prior year and current year summaries via the Sheets API.
  * `log-financial-anomaly`: A skill folder containing the exact taxonomy for logging YoY/MoM spending spikes, debt creep warnings, and missing statement alerts directly into a dedicated **"Insights_Log"** tab. Includes a built-in deduplication check (`_get_existing_insights`) that reads existing `(category, observation)` pairs before every write, preventing the same anomaly from being logged repeatedly across runs.

* **The Hands (Python & MCP):** Deterministic Python logic handles state management, checking for duplicates via Gmail `Message-ID`s, managing Google Drive folders, and executing safe appends to Google Sheets.

### The "Frozen Top" Spreadsheet Architecture

To prevent the LLM from accidentally corrupting aggregation formulas, the agent utilizes a "Frozen Top" layout in Google Sheets. Rows 1 and 2 are frozen headers containing a static `=SUM(E:E)` formula. The agent safely executes stateless appends from Row 3 downward and triggers a native Google Sheets `SortRangeRequest` to maintain chronological order.

## 🏆 Kaggle Capstone Criteria Met

1. **MCP Server Integration:** The agent connects to Google's official remote Gmail MCP server (`gmailmcp.googleapis.com`) using the `streamable-HTTP` transport. The user's existing OAuth 2.0 bearer token is injected directly into the `Authorization` header — no separate login step. If the endpoint is unreachable, the agent automatically falls back to the Gmail REST API.

2. **Custom Agent Skills (.agents/skills/):** Directly addresses the rubric requirement for custom tools by implementing the Agent Skills format. The repository contains a `.agents/skills/` directory with discrete `SKILL.md` files that package our custom Python execution scripts (`fetch_historical_data_impl` and `log_insight_to_sheet_impl`), providing the LLM with procedural memory while strictly managing the active token budget.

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

*This script will prompt for your `PROJECT_ID`, enable the Gmail (`gmail.googleapis.com`), Gmail MCP (`gmailmcp.googleapis.com`), Google Sheets, and Google Drive APIs, and provide the exact URL to configure your Desktop OAuth Consent Screen.*

### 2. Authentication (OAuth Credentials)

Because this app accesses private Gmail data, you must generate a Desktop OAuth Client ID to run it locally.

1. Go to the [Google Cloud Credentials Page](https://console.cloud.google.com/apis/credentials).
2. Click **+ CREATE CREDENTIALS** > **OAuth client ID**.
3. Select **Desktop app** as the Application type, give it a name (e.g., "Finance Agent"), and click **Create**.
4. Click the **Download JSON** button on the resulting pop-up.
5. Rename the downloaded file to `credentials.json` and place it in the root directory of this project.

> **⚠️ Required: Add yourself as a Test User**
>
> While your app's OAuth consent screen is in **Testing** mode (the default for new projects), Google will block sign-in for any Google account that hasn't been explicitly allowlisted — even your own.
>
> 1. Go to **APIs & Services > [Google Auth Platform](https://console.cloud.google.com/auth/audience)** in the Cloud Console.
> 2. Click the **Audience** tab (sometimes labelled **Test Users**).
> 3. Under **Test users**, click **+ ADD USERS**.
> 4. Enter the Gmail address you will use to authenticate and click **Save**.
> 5. Wait **1–2 minutes** for the change to propagate before running the agent for the first time.
>
> If you skip this step you will see an **"Access blocked"** error in the browser OAuth flow.


### 3. Testing with Live Data (Gmail Setup)

*(Note: If you prefer to evaluate the agent using pre-configured mock data instead of your real inbox, you can skip this step and proceed directly to **Step 4: Staging the Environment**).*

To test the extraction pipeline using your actual Gmail inbox, follow these steps to stage a live email:

**1. Create the Label:**
Create a new label in your Gmail account named exactly **`Project-Statements`**.

**2. Stage an Email:**
The agent exclusively searches for emails that have the `Project-Statements` label AND are marked as **Unread**. You can apply this label to a real credit card statement, or simply send an email to yourself to test the LLM extraction.

*Example Mock Email Body to send yourself:*
> "Hello, your Chase Freedom card ending in 5555 has a statement balance of $450.00. Your minimum payment is due on 2026-07-15."

*(Note: Apply the `Project-Statements` label to this email in your inbox and ensure it remains marked as Unread before running the agent).*

**3. Automate for the Future (Optional):**
To make the agent fully autonomous for your personal finances, set up a Gmail filter to auto-label incoming statements:
* Go to Gmail Settings > **Filters and Blocked Addresses** > **Create a new filter**.
* In the "From" field, enter your bank's notification email (e.g., `alerts@chase.com`) OR in the "Has the words" field, enter `statement balance`.
* Click **Create filter**.
* Check the box for **Apply the label** and choose `Project-Statements`.

### 4. Staging the Environment (Mock Data)

To test the LLM's analytical capabilities without using real financial data, run the mock generator. This script autonomously builds a Google Drive folder and creates a live, multi-tab spreadsheet populated with 12 months of carefully engineered financial data (including month-over-month debt creep, spending spikes, and missing statements).

```bash
python generate_mock_sheet.py
```

### 5. Installation & Execution

Create a virtual environment, install dependencies, and run the agent. It will connect to the Google Sheets API, process the mock data (or live data), invoke the Agent Skills workflows, and log anomalies into the Insights tab!

```bash
python -m venv venv
source venv/bin/activate  # On Windows use: venv\Scripts\activate

# Install the project and ADK dependencies
agents-cli install
```

#### Authenticating with Gemini

You have two options — pick whichever suits your setup:

**Option A — Google AI Studio API key** *(simplest, no GCP project required)*
```bash
export GEMINI_API_KEY='your_gemini_api_key_here'
```
Get a free key at [aistudio.google.com](https://aistudio.google.com/apikey).

**Option B — Google Cloud Application Default Credentials** *(uses your existing GCP project, no API key needed)*
```bash
gcloud auth application-default login
```
This authenticates via your Google account and routes requests through Vertex AI using the project configured in Step 1. No environment variable is required — the agent detects the credentials automatically.

---

```bash
# Start the interactive playground (opens a browser window for OAuth consent on first run)
agents-cli playground
```

#### Example conversation prompts:
* *"Read my unread statement emails"* (fetches Gmail statements via MCP, parses details with Gemini, appends to month tabs, and sorts by due date)
* *"Analyze my credit card spending for 2025 and 2026"* (fetches historical sheet data and logs anomalies/insights to Insights_Log)
* *"Show my current spreadsheet status"* (provides the current month's row count and balance totals)


### 6. Running the Air-Gapped Test Suite

This project includes a mock-driven evaluation suite to prove the extraction, tool calling, and assertion logic work without making live API calls.

```bash
# Run tests offline to ensure no live API mutations occur during evaluation
GEMINI_API_KEY="" GOOGLE_APPLICATION_CREDENTIALS="" pytest test_finance_monitor.py -v
```
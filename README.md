# Agentic Credit Card Finance Monitor

Welcome! The **Agentic Credit Card Finance Monitor** is a secure, locally-executed Model Context Protocol (MCP) pipeline designed to act as a deterministic financial concierge. It autonomously reads monthly credit card statements from a user's Gmail inbox, extracts granular financial data using an LLM, and chronologically catalogs balances into a dynamically managed Google Spreadsheet. It also features an **autonomous Analytical Engine** driven by the open Agent Skills standard to detect historical financial anomalies.

---

## 📋 Quick Navigation & Guide Map

No need to read everything at once! This repository is organized into distinct, modular layers. Use the shortcuts below to jump directly to your current goal:

| Section | Target Audience | Purpose |
|---|---|---|
| **[🔍 Project Overview & Architecture](#-project-overview--architecture)** | Graders & Developers | Understand the system design, the hybrid LLM pattern, the "Frozen Top" sheets layout, and rubric criteria met. |
| **[🚀 Part 1: Getting Started (Local Setup)](#-part-1-getting-started-local-setup)** | First-Time Users / Graders | Step-by-step instructions to configure GCP APIs, desktop OAuth credentials, install dependencies, and run the interactive agent. |
| **[🧪 Part 2: Testing, Simulation & E2E Validation](#-part-2-testing-simulation--e2e-validation)** | Evaluators & Testers | Populate mock data, run air-gapped unit tests, or execute the fully automated, multi-stage live E2E integration suite. |
| **[☁️ Part 3: Production Deployment (GCP Serverless)](#-part-3-production-deployment-gcp-serverless)** | Devops & Admins | Containerize and host the agent as an automated daily Cloud Run Job securely mounted to Secret Manager and Vertex AI. |

---

## 🔍 Project Overview & Architecture

This agent employs a hybrid architecture, combining a deterministic extraction workflow with an autonomous, tool-driven analysis loop.

### Core Processing Engines
* **The Extraction Brain (LLM - Deterministic Loop):** The `google-genai` model is strictly confined to parsing unstructured HTML email bodies into a typed Pydantic schema (`Company`, `Card Name`, `Last 4`, `Due Date`, `Statement Balance`).
* **The Analytics Brain (Agent Skills & Progressive Disclosure):** To avoid the "Context Rot" trap — a known failure mode in long agentic loops where irrelevant history degrades output quality — this project utilizes isolated Agent Skills rather than massive system prompts. The agent loads skill metadata into its routing layer and only executes the full `SKILL.md` and associated Python scripts when triggered:
  * `analyze-historical-trends`: A skill folder containing prompt instructions and Python scripts to pull prior year and current year summaries via the Sheets API.
  * `log-financial-anomaly`: A skill folder containing the exact taxonomy for logging YoY/MoM spending spikes, debt creep warnings, and missing statement alerts directly into a dedicated **"Insights_Log"** tab. Includes a built-in deduplication check (`_get_existing_insights`) that reads existing `(category, observation)` pairs before every write, preventing duplicate logs.
* **The Hands (Python & MCP):** Deterministic Python logic handles state management, checking for duplicates via Gmail `Message-ID`s, managing Google Drive folders, and executing safe appends to Google Sheets.

### The "Frozen Top" Spreadsheet Architecture
To prevent the LLM from accidentally corrupting aggregation formulas, the agent utilizes a "Frozen Top" layout in Google Sheets. Rows 1 and 2 are frozen headers containing a static `=SUM(E:E)` formula. The agent safely executes stateless appends from Row 3 downward and triggers a native Google Sheets `SortRangeRequest` to maintain chronological order.

### 🏆 Kaggle Capstone Criteria Met

1. **MCP Server Integration:** The agent connects to Google's official remote Gmail MCP server (`gmailmcp.googleapis.com`) using the `streamable-HTTP` transport. The user's existing OAuth 2.0 bearer token is injected directly into the `Authorization` header. If the endpoint is unreachable, the agent automatically falls back to the Gmail REST API.
2. **Custom Agent Skills (.agents/skills/):** Directly addresses the rubric requirement for custom tools by implementing the Agent Skills format. The repository contains a `.agents/skills/` directory with discrete `SKILL.md` files that package our custom Python execution scripts (`fetch_historical_data_impl` and `log_insight_to_sheet_impl`), providing the LLM with procedural memory while strictly managing the active token budget.
3. **Security Features (Least Privilege):** 
   * **Local Execution:** Data moves directly from Google to the local machine, and back to Google Drive. No third-party databases are used.
   * **Scope Restorations:** Uses strict, limited OAuth scopes (`https://www.googleapis.com/auth/gmail.modify`, `https://www.googleapis.com/auth/spreadsheets`, and `https://www.googleapis.com/auth/drive.file`).
4. **Deployability & Documentation:** Includes an automated setup script, a live mock-data generator, an offline test suite, and a automated GCP deployment script.

---

## 🚀 Part 1: Getting Started (Local Setup)

Follow these steps to run the agent locally for interactive testing and exploration.

### 1. Enable Google Cloud APIs
To simplify API provisioning, run the included interactive setup script to configure your Google Cloud Project:
```bash
chmod +x scripts/setup_gcp.sh
./scripts/setup_gcp.sh
```
*This script will prompt for your `PROJECT_ID`, enable Gmail, Gmail MCP, Google Sheets, Google Drive, and Vertex AI APIs, and provide the exact URL to configure your Desktop OAuth Consent Screen.*

### 2. Configure Desktop OAuth Credentials
Because this app accesses private Gmail data, you must generate a Desktop OAuth Client ID to run it locally.

1. Go to the [Google Cloud Credentials Page](https://console.cloud.google.com/apis/credentials).
2. Click **+ CREATE CREDENTIALS** > **OAuth client ID**.
3. Select **Desktop app** as the Application type, name it (e.g., "Finance Agent"), and click **Create**.
4. Click the **Download JSON** button on the resulting pop-up.
5. Rename the downloaded file to `credentials.json` and place it in the root directory of this project.

> [!IMPORTANT]
> **Required: Add Yourself as a Test User**
> While your OAuth consent screen is in **Testing** mode (the default), Google will block sign-in for any account that hasn't been explicitly allowlisted.
> 1. Go to **APIs & Services > [Google Auth Platform](https://console.cloud.google.com/auth/audience)** in the Cloud Console.
> 2. Click the **Audience** tab.
> 3. Under **Test users**, click **+ ADD USERS**.
> 4. Enter the Gmail address you will use to authenticate and click **Save**.
> 5. Wait **1–2 minutes** for the change to propagate. If you skip this, you will get an "Access blocked" error.

### 3. Local Installation
Create a virtual environment and install the required dependencies (this must be completed before running any helper scripts or launching the agent):
```bash
python -m venv venv
source venv/bin/activate  # On Windows use: venv\Scripts\activate

# Install the project and ADK dependencies
agents-cli install
```

### 4. Authenticate with Gemini
Select one of the options below to configure your Gemini access:

#### Option A: Google AI Studio API Key (Simplest local setup)
Set the `GEMINI_API_KEY` environment variable:
```bash
export GEMINI_API_KEY='your_gemini_api_key_here'
```
*(Get a free key at [aistudio.google.com](https://aistudio.google.com/apikey))*

#### Option B: Vertex AI with Application Default Credentials
If you have run the GCP setup script and want to route calls through Vertex AI:
```bash
gcloud auth application-default login
```
The agent automatically detects your active gcloud credentials and routes queries to Vertex AI. No environment variable is needed.

### 5. Launch the Local Agent
Start the interactive playground (this opens a browser window for OAuth consent on the first run to authorize the Gmail/Sheets tool):
```bash
agents-cli playground
```

#### Try These Conversation Prompts:
* *"Read my unread statement emails"* (Fetches Gmail statements via MCP, parses details with Gemini, appends to monthly tabs, and sorts by due date)
* *"Analyze my credit card spending for the current and previous year"* (Fetches historical sheet data and logs anomalies/insights to Insights_Log)
* *"Show my current spreadsheet status"* (Provides the current month's row count and balance totals)

---

## 🧪 Part 2: Testing, Simulation & E2E Validation

We provide three robust verification mechanisms depending on whether you want simulated mock data, air-gapped unit tests, or a complete live end-to-end integration test.

### 1. Simulated Mock Data Seeding (No wait for billing cycles)
To evaluate the Analytics Engine's historical trend detection without waiting for months of real bank statements, you can seed mock data:
```bash
# Run interactively (prompts for the target year and whether to overwrite an existing sheet)
python scripts/generate_mock_sheet.py

# Or run with CLI parameters (e.g., for year 2026, overwriting/seeding data immediately)
python scripts/generate_mock_sheet.py --year 2026 --overwrite
```
*Note: This connects to your Google Drive and creates a spreadsheet populated with 12 months of financial data containing designed comparative anomalies (e.g. debt creep, spending spikes, missing statements).*

### 2. Testing with Live Gmail Statements
To test the live ingestion pipeline, you can manually stage a statement email in your mailbox:
1. **Create the Label**: Create a Gmail label named exactly **`Project-Statements`**.
2. **Stage an Email**: Send an email to yourself with a sample statement structure, and label it `Project-Statements`. Ensure it remains marked as **Unread**.
   *Example Mock Email Body:*
   > "Hello, your Chase Freedom card ending in 5555 has a statement balance of $450.00. Your minimum payment is due on 2026-07-15."
3. Run *"Read my unread statement emails"* in the local playground.

### 3. Run the Air-Gapped Unit Test Suite
To verify local routing, parsing logic, and spreadsheet templating without making live API requests or mutating Google Drive:
```bash
GEMINI_API_KEY="" GOOGLE_APPLICATION_CREDENTIALS="" pytest tests/unit/test_finance_monitor.py -v
```

### 4. Run the Live End-to-End Integration Test Suite
For a fully automated, comprehensive evaluation, run the self-contained live integration test:
```bash
uv run python scripts/run_e2e_test.py
```
This test performs a complete live system simulation in seconds:
1. **Gmail Configuration**: Automatically configures the `Project-Statements` Gmail label.
2. **Email Reset**: Automatically marks matching inbox emails as `UNREAD`.
3. **Mock Injection**: Injects a fresh unread test statement email directly into your inbox via Gmail API.
4. **Database Reset**: Deletes prior and current year spreadsheets (`Monthly_Finances_YYYY`) from Google Drive to guarantee a clean slate.
5. **Historical Seeding**: Seeds the previous-year comparative spreadsheet with historical transactions.
6. **Stateless Ingestion**: Executes the ingestion agent to parse the unread statement, appends/formats it in the current-year spreadsheet, and marks the statement email as read.
7. **YoY Spending Analysis**: Executes the analytical agent to run YoY comparisons and detect debt creep, spending spikes, and missing statements.
8. **Database Assertions**: Programmatically asserts that the transaction was written/formatted correctly, and that 9 distinct spending anomalies were correctly logged into the `Insights_Log` tab.

---

## ☁️ Part 3: Production Deployment (GCP Serverless)

The agent is fully engineered to run as a serverless containerized pipeline in Google Cloud Platform, completely automated by Cloud Scheduler.

### Production Architecture
* **Zero-Code Coexistence**: Setting up the cloud deployment will not break your local `agents-cli playground` or offline test suites. In production, Secret Manager secrets are securely mounted into separate clean subdirectories (`/secrets/credentials/credentials.json` and `/secrets/token/token.json`) to completely avoid directory collision, preserving local/remote flexibility perfectly.
* **Vertex AI with ADC (No API Key Required)**: When running in GCP Cloud Run, the agent automatically routes all LLM calls to **Vertex AI** via **Application Default Credentials (ADC)**, utilizing the Cloud Run container's Service Account identity with the **Vertex AI User** (`roles/aiplatform.user`) role. No API keys are stored or exposed.

```mermaid
graph TD
    A[Cloud Scheduler] -->|1. Triggers Job via POST| B[Cloud Run Job]
    B -->|2. Reads Mounted Secret Files| C[(Secret Manager)]
    B -->|3. Routes LLM Queries via ADC| D[Vertex AI API]
    B -->|4. Fetches Unread Statements| E[Gmail API / Gmail MCP]
    B -->|5. Catalogs & Analyzes| F[Google Sheets API]
    C -->|credentials.json & token.json| B
```

### Automated One-Command Deployment
We have packaged the entire deployment workflow into a robust, interactive shell script: **[`scripts/deploy_gcp.sh`](file:///Users/ahlun4211/agy2-projects/5-day-vibe-coding/capstone/scripts/deploy_gcp.sh)**.

This script automates the following steps:
1. **API Provisioning**: Enables Artifact Registry, Cloud Build, Secret Manager, Cloud Run, Cloud Scheduler, and Vertex AI APIs.
2. **Secrets Upload**: Safely uploads local `credentials.json` and `token.json` files to Secret Manager (`agent-credentials` and `agent-token`).
3. **IAM Policy Configuration**: Creates the runtime service account `finance-agent-sa` and grants minimal-privilege bindings (`roles/secretmanager.secretAccessor`, `roles/aiplatform.user`, and `roles/run.invoker`).
4. **Container Compilation**: Creates an Artifact Registry repository, runs Cloud Build to containerize the agent, and uploads it securely.
5. **Serverless Cloud Run Job**: Provisions/updates the serverless Cloud Run Job `finance-monitor-job` to run on the latest image, securely mounting secrets under separate volume subdirectories.
6. **Cloud Scheduler Automation**: Registers/updates a cron job `daily-finance-scan` on schedule `0 8 * * *` (every day at 8:00 AM) to trigger the container automatically.

#### Deploying the entire architecture:
Ensure you have run the agent locally once to produce the authorized `token.json`, then execute:
```bash
chmod +x scripts/deploy_gcp.sh
./scripts/deploy_gcp.sh
```

### Execution & Monitoring

* **Manual Job Trigger**: To manually wake up the deployed serverless agent and execute a scan right now:
  ```bash
  gcloud run jobs execute finance-monitor-job --region=us-central1
  ```
* **Real-time Logs**: Stream execution traces and LLM-driven analytical insights via Cloud Logging:
  ```bash
  gcloud logging read "resource.type=cloud_run_job AND resource.labels.job_name=finance-monitor-job" --limit=100
  ```
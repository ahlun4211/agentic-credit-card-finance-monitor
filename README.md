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
   * **Least Privilege:** Uses strict, limited OAuth scopes (`https://www.googleapis.com/auth/gmail.modify`, `https://www.googleapis.com/auth/spreadsheets`, and `https://www.googleapis.com/auth/drive.file`).

4. **Deployability & Documentation:** Includes an automated setup script, a live mock-data generator, and an offline test suite for frictionless grader evaluation.

## Grader Quickstart Guide

### 1. Environment Setup (`scripts/setup_gcp.sh`)

To simplify evaluation, run the included setup script to configure your Google Cloud Project:

```bash
chmod +x scripts/setup_gcp.sh
./scripts/setup_gcp.sh
```

*This script will prompt for your `PROJECT_ID`, enable Gmail (`gmail.googleapis.com`), Gmail MCP (`gmailmcp.googleapis.com`), Google Sheets, Google Drive, and Vertex AI (`aiplatform.googleapis.com`) APIs, and provide the exact URL to configure your Desktop OAuth Consent Screen.*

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


### 3. Installation & Environment Setup

Create a virtual environment and install the required dependencies (this must be completed before running any helper scripts or launching the agent):

```bash
python -m venv venv
source venv/bin/activate  # On Windows use: venv\Scripts\activate

# Install the project and ADK dependencies
agents-cli install
```

### 4. Staging the Environment (Optional Data Seeding)

You have two independent ways to test and evaluate the agent: with live statements or simulated mock data. Pick one or both:

#### Option A: Seed Simulated Mock Data (Recommended for full Analytical Engine evaluation)
To test the LLM's analytical capabilities without waiting for real billing cycles, run the mock generator script. This script connects to your Google Drive and creates a live, multi-tab spreadsheet populated with 12 months of financial data containing carefully designed anomalies (such as month-over-month debt creep, spending spikes, and missing statements).

Make sure your virtual environment is activated before running this command:

```bash
# Run interactively (will prompt you for the target year and whether to overwrite an existing sheet)
python scripts/generate_mock_sheet.py

# Or run with CLI parameters (e.g., for year 2026, overwriting/seeding data immediately)
python scripts/generate_mock_sheet.py --year 2026 --overwrite
```

*Note: The generated spreadsheet is named `Monthly_Finances_YYYY` (e.g., `Monthly_Finances_2025` or `Monthly_Finances_2026`) without any "Mock_" prefix, matching production behavior exactly.*


#### Option B: Test with Live Gmail Data
To test the extraction pipeline using your actual Gmail inbox, stage a live statement email:

1. **Create the Label**: Create a label in your Gmail account named exactly **`Project-Statements`**.
2. **Stage an Email**: Send an email to yourself or label a real statement email. The agent exclusively searches for emails that have the `Project-Statements` label AND are marked as **Unread**.
   *Example Mock Email Body to send yourself:*
   > "Hello, your Chase Freedom card ending in 5555 has a statement balance of $450.00. Your minimum payment is due on 2026-07-15."
   *(Ensure it remains marked as Unread).*
3. **Automate for the Future (Optional)**: Set up a Gmail filter to auto-label incoming bank statement notifications as `Project-Statements`.

### 5. Authenticating with Gemini

You have two options — pick whichever suits your preference:

#### Option A: Google AI Studio API Key (Simplest, no GCP Vertex Setup required)
Set the `GEMINI_API_KEY` environment variable:
```bash
export GEMINI_API_KEY='your_gemini_api_key_here'
```
*(Get a free key at [aistudio.google.com](https://aistudio.google.com/apikey))*

#### Option B: Google Cloud Application Default Credentials (Uses Vertex AI)
If you have run `scripts/setup_gcp.sh` and want to route calls through Google Cloud's Vertex AI:
```bash
gcloud auth application-default login
```
This authenticates via your Google account. The agent detects these credentials and Vertex AI automatically. No environment variable is needed.

### 6. Execution

Start the interactive playground (opens a browser window for OAuth consent on the first run of the Gmail/Sheets tool):

```bash
agents-cli playground
```

#### Example conversation prompts to try:
* *"Read my unread statement emails"* (fetches Gmail statements via MCP, parses details with Gemini, appends to month tabs, and sorts by due date)
* *"Analyze my credit card spending for 2025 and 2026"* (fetches historical sheet data and logs anomalies/insights to Insights_Log)
* *"Show my current spreadsheet status"* (provides the current month's row count and balance totals)

### 7. Running the Air-Gapped Test Suite

This project includes a mock-driven offline evaluation suite to verify tool calling, extraction, and sheets logic without mutating any live remote APIs:

```bash
# Run tests offline to ensure no live API mutations occur during evaluation
GEMINI_API_KEY="" GOOGLE_APPLICATION_CREDENTIALS="" pytest tests/unit/test_finance_monitor.py -v
```

## ☁️ Google Cloud Platform (GCP) Production Deployment

While this agent is fully operational locally via `agents-cli playground`, it is architected to transition seamlessly to a production Google Cloud environment. 

The recommended architecture runs the agent serverless using **Cloud Run Jobs** triggered on a cron schedule by **Cloud Scheduler**.

### 1. Architecture & Coexistence

* **Zero-Code Coexistence**: Setting up the cloud deployment will not break your local `agents-cli playground` or offline test suites. In our production Dockerfile, the working directory is set to `/code`. By mounting `credentials.json` and `token.json` as secrets at `/code/credentials.json` and `/code/token.json` at runtime, the relative paths match the local layout perfectly.
* **Vertex AI with ADC (No API Key Required)**: On GCP, the agent is configured to run without a `GEMINI_API_KEY`. When the key is absent, the centralization layer (`app/config.py`) automatically routes all LLM calls to **Vertex AI** via **Application Default Credentials (ADC)**, utilizing the Cloud Run container's Service Account identity with the **Vertex AI User** (`roles/aiplatform.user`) role.

```mermaid
graph TD
    A[Cloud Scheduler] -->|1. Triggers Job via POST| B[Cloud Run Job]
    B -->|2. Reads Mounted Secret Files| C[(Secret Manager)]
    B -->|3. Routes LLM Queries via ADC| D[Vertex AI API]
    B -->|4. Fetches Unread Statements| E[Gmail API / Gmail MCP]
    B -->|5. Catalogs & Analyzes| F[Google Sheets API]
    C -->|credentials.json & token.json| B
```

---

### 2. Automated One-Command Deployment

To minimize effort and human error, we have packaged the entire deployment workflow into a robust, interactive shell script: **[`scripts/deploy_gcp.sh`](file:///Users/ahlun4211/agy2-projects/5-day-vibe-coding/capstone/scripts/deploy_gcp.sh)**.

This deployment script automates:
1. **API Provisioning**: Automatically enables Artifact Registry, Cloud Build, Secret Manager, Cloud Run, Cloud Scheduler, and Vertex AI APIs.
2. **Secrets Uploading**: Safely creates/updates Google Secret Manager secrets `agent-credentials` and `agent-token` using your local `credentials.json` and `token.json` files.
3. **IAM Policy Configuration**: Creates the runtime service account `finance-agent-sa` and grants minimal-privilege bindings (`roles/secretmanager.secretAccessor`, `roles/aiplatform.user`, and `roles/run.invoker`).
4. **Container Compilation**: Creates a Docker Artifact Registry repository, runs Cloud Build to containerize the agent, and uploads it securely.
5. **Serverless Cloud Run Job**: Automatically provisions or updates the serverless Cloud Run Job `finance-monitor-job` to run on the latest image, mounting our secrets at `/code/credentials.json` and `/code/token.json`.
6. **Cloud Scheduler Automation**: Registers or updates a cron scheduler job `daily-finance-scan` on schedule `0 8 * * *` (every day at 8:00 AM) to automatically run our container.

#### To deploy the entire architecture:

Make sure you have run the agent locally once to produce `token.json` via user consent, then execute:

```bash
chmod +x scripts/deploy_gcp.sh
./scripts/deploy_gcp.sh
```

---

### 3. Execution & Monitoring

* **Manual Job Trigger**: To manually wake up the deployed serverless agent and execute a scan right now:
  ```bash
  gcloud run jobs execute finance-monitor-job --region=us-central1
  ```
* **Real-time Logs**: Stream execution traces and LLM-driven analytical insights via Cloud Logging:
  ```bash
  gcloud logging read "resource.type=cloud_run_job AND resource.labels.job_name=finance-monitor-job" --limit=30
  ```
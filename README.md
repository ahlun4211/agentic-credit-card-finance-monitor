# Agentic Credit Card Finance Monitor

Welcome! The **Agentic Credit Card Finance Monitor** is a secure, locally-executed Model Context Protocol (MCP) pipeline designed to act as a deterministic financial concierge. It autonomously reads monthly credit card statements from a user's Gmail inbox, extracts granular financial data using an LLM, and chronologically catalogs balances into a dynamically managed Google Spreadsheet. It also features an **autonomous Analytical Engine** driven by the open Agent Skills standard to detect historical financial anomalies.

---

## 📋 Quick Navigation & Guide Map

No need to read everything at once! This repository is organized into distinct, modular layers. Use the shortcuts below to jump directly to your current goal:

| Section | Focus Area | Purpose |
|---|---|---|
| **[🎯 Project Architecture & Value](#-project-architecture--strategic-value)** | Design & Key Features | Core concept, issues solved, Gmail MCP (with API backup), Antigravity skills, security, and deployability. |
| **[🚀 Part 1: Getting Started (Local Setup)](#-part-1-getting-started-local-setup)** | Local Environment Setup | Step-by-step setup for GCP APIs, OAuth desktop credentials, and running the local playground. |
| **[🧪 Part 2: Testing, Simulation & E2E Validation](#-part-2-testing-simulation--e2e-validation)** | Testing & Quality Assurance | Seeding mock data, running unit tests, and executing the full end-to-end integration suite. |
| **[☁️ Part 3: Production Deployment](#-part-3-production-deployment)** | Production Infrastructure | Securely deploying to either Target A (Vertex AI Reasoning Engine via `agents-cli`) or Target B (Serverless Cloud Run Job via `deploy_gcp.sh`). |
| **[🔮 Future Roadmap & Extensions](#-future-roadmap--extensions-what-wasnt-implemented)** | Future Scope | Details on Plaid integration, multi-user database storage, transaction line-item analytics, direct statement uploads, and bank balance checking. |

---

## 🎯 Project Architecture & Strategic Value

The **Agentic Credit Card Finance Monitor** is designed as an autonomous conversational assistant (e.g., *"Read my unread statement emails"* or *"Analyze my credit card spending"*), acting as a safe, intelligent personal financial concierge.

### 1. Solving Core Financial Pain Points
Managing statements across various bank providers is typically a fragmented and error-prone process. Missed statements, monthly spending spikes, and gradual multi-year debt creep often go unnoticed because individuals must manually aggregate statement data. This pipeline solves these issues by automatically running secure, authorized tool-calling sequences to ingest statements and perform cross-month and cross-year trend analysis.

### 2. The Agent as Central Orchestrator
Our agent acts as the primary brain of the pipeline:
* **Hybrid Processing Pattern:** Simple scripts break when email formats alter. Pure LLM loops fail on calculations due to hallucinations. The agent uses a hybrid approach: Gemini is confined strictly to parsing unstructured email text into strongly-validated Pydantic schemas, while deterministic Python handles spreadsheet appends, formula placement, and strict deduplication.
* **Context Awareness & Deduplication:** Before execution or writing, the agent reads existing records from the spreadsheet, ensuring no statement or analytical anomaly is ever repeatedly logged across runs.

### 3. Model Context Protocol (MCP) & Gmail API Backup
The agent interacts with Gmail securely using official MCP integration:
* **Native Gmail MCP:** Connects to the official remote Gmail MCP server (`gmailmcp.googleapis.com`) using streamable-HTTP protocol to fetch statements under authorized labels.
* **Resilient API Backup:** If the MCP endpoint is unreachable, the agent automatically falls back to standard Gmail REST API tool calls, ensuring the ingestion workflow is robust.

### 4. Antigravity IDE & Custom Agent Skills
To manage the active token budget and avoid **Context Rot** (where massive system prompts degrade reasoning quality in long-running agent loops), we isolate advanced logic into modular **Agent Skills** under `skills/`:
* `analyze-historical-trends`: Procedural memory and Python routines to pull historical summaries.
* `log-financial-anomaly`: Custom taxonomy to detect YoY spending spikes, debt creep, or missing statements, checking existing insights first to prevent duplicate logging.
* **Relocation for Vertex AI Compatibility:** During production packaging via `agents-cli deploy`, the tool automatically excludes hidden directories like `.agents/`. To make sure custom skills are deployed correctly, they are stored in a root-level `skills/` directory. For local development, we configure [skills.json](file:///Users/ahlun4211/agy2-projects/5-day-vibe-coding/capstone/.agents/skills.json) to point to `../skills`, allowing the Antigravity IDE custom agent skill loader to discover them cleanly with zero code duplication.

In addition to custom domain skills, this project is guided by the official global **ADK Toolchain Skills**:
* **`google-agents-cli-workflow`**: Dictates our prototype-first development cycle, local testing, and strict code preservation constraints.
* **`google-agents-cli-deploy`**: Governs our secure cloud deployment workflow (using dynamic Secret Manager integration to avoid bundling raw credentials in the code package) and Vertex AI deployment commands.
* **`google-agents-cli-scaffold` & `google-agents-cli-adk-code`**: Streamlines the initial repository layout and provides robust, standardized ADK Python API templates and tool implementation patterns.
* **`google-agents-cli-eval`**: Establishes the evaluation loop methodology using `agents-cli eval` datasets to continuously check regression errors and tune model prompts.

### 5. Robust Security (Least Privilege & Secret Mapping)
* **Least-Privilege Scopes:** Restricted OAuth permissions protect user privacy (`gmail.modify`, `spreadsheets`, and `drive.file` scopes only).
* **Local Sandboxing:** Moves data directly from Google servers to local memory and back to Google Drive—no third-party databases or untrusted endpoints.
* **Zero-File Deployed Packages:** To prevent raw credentials (`credentials.json` and `token.json`) from being stored in the static code package, we use Secret Manager. Secrets are dynamically decoded inside the writeable `/tmp/` directory at runtime.

### 6. Seamless Deployability & Verification
The codebase is engineered with high deployability in mind:
* **GCP Setup Script:** Interactive `scripts/setup_gcp.sh` configures GCP resources and APIs automatically.
* **Pre-Deployment Suite:** Green local testing with unit tests (`pytest tests/unit`) and a fully simulated, self-contained E2E live integration suite (`scripts/run_e2e_test.py`) that handles label prep, mock statement injection, and end-to-end database assertions.
* **Single-Command Deploy:** Easily deployed to **Agent Runtime (Vertex AI Reasoning Engine)** using `agents-cli deploy`.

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

## ☁️ Part 3: Production Deployment

The agent is fully engineered for dual deployment models depending on your target operational workflow.

### Target A: Agent Runtime (Vertex AI Reasoning Engine)

The primary managed deployment model runs on the **Agent Platform** within Google Cloud's **Agent Runtime (Vertex AI Reasoning Engine)** using the standard `agents-cli` deployment workflow.

### Production Architecture
* **Zero-File Code Packages (Option B)**: To avoid baking private OAuth credentials inside the static deployed code bundle (Option A), this deployment implements a secure **Option B** design. Raw credentials (`credentials.json` and `token.json`) are stored securely in Secret Manager. During deployment, they are passed as environment variables and mapped to `CREDENTIALS_CONTENT` and `TOKEN_CONTENT`. The agent's configuration layer dynamically loads, base64-decodes, and registers them directly in the writeable `/tmp/` directory at startup.
* **Native Vertex AI Orchestration**: Agent Runtime provisions a fully isolated Python sandbox and exposes a secure reasoning engine API. All core LLM queries route natively to Vertex AI without requiring manual API keys, utilizing the runtime platform identity.

```mermaid
graph TD
    A[agents-cli run / Client] -->|1. Invokes Agent Endpoint| B[Vertex AI Agent Runtime]
    B -->|2. Reads Injected Secrets| C[(Secret Manager)]
    B -->|3. Runs LLM Calls| D[Vertex AI Models]
    B -->|4. Fetches Statements| E[Gmail API / Gmail MCP]
    B -->|5. Logs Anomalies| F[Google Sheets API]
    C -->|CREDENTIALS_CONTENT & TOKEN_CONTENT| B
```

---

### Deployment Workflow
Ensure you have run the agent locally once to authorize your credentials and produce `token.json`, then run:

```bash
agents-cli deploy \
  --deployment-target agent_runtime \
  --secrets "CREDENTIALS_CONTENT=agent-credentials,TOKEN_CONTENT=agent-token" \
  --project=YOUR_PROJECT_ID \
  --region=YOUR_REGION \
  --no-confirm-project
```

*Note: This command generates a base64-encoded source package of your local files, registers it as a Vertex AI Reasoning Engine, and configures the Secret Manager environment-variable mappings automatically.*

---

### Execution & Monitoring

* **Query the Remote Agent**: Use the `agents-cli run` command to test the live deployed agent remotely. This handles authentication, sessions, and response streaming automatically:
  ```bash
  agents-cli run --url https://<region>-aiplatform.googleapis.com/v1/projects/<project-id>/locations/<region>/reasoningEngines/<engine-id> --mode adk "Show my current spreadsheet status"
  ```

* **Real-time Logs**: Stream execution traces and LLM-driven analytical insights via Cloud Logging:
  ```bash
  gcloud logging read "resource.type=aiplatform.googleapis.com/ReasoningEngine" --limit=100
  ```

---

### Target B: Serverless Cloud Run Job (Alternative)

For fully automated, cron-scheduled executions without active client queries, the agent can be deployed as a containerized **GCP Cloud Run Job** scheduled via **Cloud Scheduler**.

This entire process is automated using the interactive deployment script located at `scripts/deploy_gcp.sh`.

#### 1. Initial Deployment & Configuration
To package the app, provision resources, configure Google Secret Manager, build the Docker container using Cloud Build, and schedule daily scans:
```bash
chmod +x scripts/deploy_gcp.sh
./scripts/deploy_gcp.sh
```
*This script will safely prompt for your `PROJECT_ID`, configure service accounts with least-privilege roles, store your local `credentials.json` and `token.json` in Secret Manager, mount those secrets into a writeable `/secrets/` directory, and register a daily cron execution at 8:00 AM (`0 8 * * *`).*

#### 2. Idempotent Updates & Redeployments
When you make changes to the source code or local settings, you do not need to manually configure GCP resources again. Simply run the same script:
```bash
./scripts/deploy_gcp.sh
```
The script is fully idempotent: it detects existing configurations, uploads a new secret version to Secret Manager (if needed), rebuilds the Docker container via Cloud Build, and updates the Cloud Run Job using the `:latest` tag.

#### 3. Execution & Monitoring
* **Trigger Job Manually:** To immediately trigger a scan run:
  ```bash
  gcloud run jobs execute finance-monitor-job --region=us-central1
  ```
* **Real-time Logs:** Monitor the Cloud Run Job execution steps and LLM-driven logs in real-time:
  ```bash
  gcloud logging read "resource.type=cloud_run_job AND resource.labels.job_name=finance-monitor-job" --limit=50
  ```

---

## 🔮 Future Roadmap & Extensions (What Wasn't Implemented)

While the initial prototype successfully parses statement notifications from emails and logs them chronologically, a fully productionized, institutional-grade finance monitor would extend the current architecture with the following features:

### 1. Robust Plaid Integration (Direct Credit Card Connections)
* **Statement & Transaction Ingestion:** Instead of relying on unstructured email notifications which are prone to format drift, integrating with the **Plaid API** would allow the agent to connect directly to 12,000+ financial institutions. This would facilitate the automatic retrieval of actual, official monthly statement records and balances.
* **Granular Line-Item Analytics:** Plaid returns categorized, individual transaction-level data (individual merchant charges, dates, locations, categories). With access to raw line items rather than just overall statement aggregates, the agent’s analytical engine could provide far more sophisticated analysis, such as categorizing monthly spending categories, identifying recurring subscription fees, and analyzing lifestyle-inflation trends.

### 2. Multi-User Database & Credential Vault
* **Relational Database Backend:** Move away from a single-user local state to a multi-tenant cloud-hosted database (e.g., Cloud SQL or Cloud Spanner) to safely store and isolate user accounts, profile settings, and configuration details.
* **Secure Credential Storage:** Store user configurations—including Gmail OAuth tokens, Plaid Access Tokens, and personal financial preferences—in an encrypted credential vault or KMS-wrapped database table to guarantee multi-tenant security and strict access controls.

### 3. Multi-Modal Statement Uploads
* **File Upload Portal:** Implement a secure front-end portal allowing users to manually upload their monthly credit card statements in PDF, CSV, or HTML format.
* **Document Parsing Engine:** Equip the agent with a Document AI or Gemini Multi-modal PDF parsing pipeline to programmatically extract balances, dates, and line items directly from the user's uploaded documents.

### 4. Proactive Solvency & Bank Balance Verification
* **Pre-Payment Solvency Checks:** By tracking credit card payment due dates, the agent can proactively trigger a verification routine a few days prior to the deadline.
* **Bank Balance Ingestion:** The agent would query the user's connected checking or savings bank accounts (via Plaid or open banking APIs) to confirm whether sufficient liquid cash is available to cover the full statement balance or the minimum due.
* **Preventative Alerting:** If a potential shortfall is detected (e.g., statement balance is $2,500 but checking account holds $1,200), the agent would generate a preventative alert, helping users avoid overdraft fees, late penalties, or high credit utilization interest charges.
# Workspace Development Rules

These guidelines are automatically loaded by AI coding assistants working in this workspace. Always adhere to these preferences.

## 🚀 Primary Deployment Target
* **Rule**: Default to deploying ADK agents on the managed **Agent Runtime (Vertex AI Reasoning Engine)** using the `agents-cli` toolchain, matching the 5-Day Vibe Coding course standards (unless explicitly asked otherwise).

## 🔒 Secure Credential Management (Option B)
* **Rule**: Never bundle local credential files (like `credentials.json` or `token.json`) directly into the deployed code package. Always upload them as secrets to Google Secret Manager and map them dynamically at deploy time using the `--secrets` flag (e.g., `CREDENTIALS_CONTENT` and `TOKEN_CONTENT`). The code must dynamically load these environment variables, write them to writeable `/tmp/` paths, and gracefully handle read-only file constraints.

## 📝 Documentation Modularity & Digestibility
* **Rule**: Maintain human-readable and highly digestible `README.md` files. Always separate local Getting Started, Testing/Simulation, and GCP Deployment into distinct, modular parts. Include a **Quick Navigation & Guide Map** (markdown matrix) at the very top of the file so users and evaluators do not need to read the entire document at once.

## 🛠️ Code Resilience & Refactoring Standards

### 1. Dynamic GenAI Client (Vertex AI Integration)
* **Rule**: When `GEMINI_API_KEY` is absent, initialize the client using `genai.Client()` with **no arguments** (do NOT pass `api_key=""` or empty strings). This enables the Google GenAI SDK to automatically discover GCP Application Default Credentials (ADC) and route requests natively through Vertex AI.

### 2. Read-Only Volume Mount Protection
* **Rule**: Always wrap any token-saving or file-writing operations in a `try...except (OSError, PermissionError)` block. This protects the agent from crashing when running in read-only container runtimes (such as GCP Secret Manager volume mounts), allowing it to gracefully fall back to in-memory refreshed tokens.

### 3. Insights & Logging Deduplication
* **Rule**: When logging anomalies, spending spikes, or warnings to a database or spreadsheet (like the `Insights_Log` tab), the agent must first read the existing entries to prevent the same observation or warning from being written repeatedly across multiple execution runs.

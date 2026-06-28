#!/usr/bin/env bash
# =============================================================================
# deploy_gcp.sh — Agentic Credit Card Finance Monitor Deployment
# Automates the production GCP deployment of the Agent to Cloud Run Jobs.
# =============================================================================

set -euo pipefail

# ── Colours ──────────────────────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
RESET='\033[0m'

# ── Banner ────────────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}${CYAN}============================================================${RESET}"
echo -e "${BOLD}${CYAN}  Agentic Credit Card Finance Monitor — GCP Deployer${RESET}"
echo -e "${BOLD}${CYAN}============================================================${RESET}"
echo ""

# ── Preflight: check for required commands and files ──────────────────────────
if ! command -v gcloud &>/dev/null; then
  echo -e "${RED}[ERROR]${RESET} 'gcloud' CLI is required but not installed."
  echo "        Please install it from: https://cloud.google.com/sdk/docs/install"
  exit 1
fi

if [[ ! -f "credentials.json" ]]; then
  echo -e "${RED}[ERROR]${RESET} 'credentials.json' is missing from the project root."
  echo "        Generate it in the Google Cloud Console first."
  exit 1
fi

if [[ ! -f "token.json" ]]; then
  echo -e "${RED}[ERROR]${RESET} 'token.json' is missing from the project root."
  echo "        Run the agent locally once using 'agents-cli playground' to generate it."
  exit 1
fi

# ── Step 1: Resolve GCP Project ID ───────────────────────────────────────────
echo -e "${BOLD}Step 1 of 7 — Google Cloud Project${RESET}"
echo ""

CURRENT_PROJECT=$(gcloud config get-value project 2>/dev/null || true)
if [[ -n "${CURRENT_PROJECT}" ]]; then
  echo -e "  Detected active project: ${YELLOW}${CURRENT_PROJECT}${RESET}"
  read -rp "  Enter your PROJECT_ID [press Enter to use '${CURRENT_PROJECT}']: " USER_INPUT
  PROJECT_ID="${USER_INPUT:-${CURRENT_PROJECT}}"
else
  read -rp "  Enter your PROJECT_ID: " PROJECT_ID
fi

if [[ -z "${PROJECT_ID}" ]]; then
  echo -e "${RED}[ERROR]${RESET} PROJECT_ID cannot be empty. Exiting."
  exit 1
fi

echo ""
echo -e "  Using project: ${GREEN}${PROJECT_ID}${RESET}"
gcloud config set project "${PROJECT_ID}" --quiet >/dev/null
echo ""

# ── Step 2: Enable Required APIs ─────────────────────────────────────────────
echo -e "${BOLD}Step 2 of 7 — Enabling GCP APIs${RESET}"
echo ""

APIS=(
  "artifactregistry.googleapis.com"
  "cloudbuild.googleapis.com"
  "secretmanager.googleapis.com"
  "run.googleapis.com"
  "cloudscheduler.googleapis.com"
  "aiplatform.googleapis.com"
)

for API in "${APIS[@]}"; do
  echo -ne "  Enabling ${CYAN}${API}${RESET} ... "
  if gcloud services enable "${API}" --project="${PROJECT_ID}" --quiet 2>/dev/null; then
    echo -e "${GREEN}✓ done${RESET}"
  else
    echo -e "${RED}✗ FAILED${RESET}"
    echo -e "  ${YELLOW}[WARN]${RESET} Could not enable ${API}. Ensure your account has 'Service Usage Admin' permissions."
  fi
done
echo ""

# ── Step 3: Configure Google Secret Manager ──────────────────────────────────
echo -e "${BOLD}Step 3 of 7 — Configuring Secret Manager${RESET}"
echo ""

# Upload/Update credentials.json
if gcloud secrets describe agent-credentials --project="${PROJECT_ID}" &>/dev/null; then
  echo -e "  Secret ${CYAN}agent-credentials${RESET} already exists. Uploading new version..."
  gcloud secrets versions add agent-credentials --data-file="credentials.json" --project="${PROJECT_ID}" --quiet >/dev/null
else
  echo -e "  Creating secret ${CYAN}agent-credentials${RESET}..."
  gcloud secrets create agent-credentials --data-file="credentials.json" --project="${PROJECT_ID}" --quiet >/dev/null
fi

# Upload/Update token.json
if gcloud secrets describe agent-token --project="${PROJECT_ID}" &>/dev/null; then
  echo -e "  Secret ${CYAN}agent-token${RESET} already exists. Uploading new version..."
  gcloud secrets versions add agent-token --data-file="token.json" --project="${PROJECT_ID}" --quiet >/dev/null
else
  echo -e "  Creating secret ${CYAN}agent-token${RESET}..."
  gcloud secrets create agent-token --data-file="token.json" --project="${PROJECT_ID}" --quiet >/dev/null
fi

echo -e "  OAuth secrets stored ${GREEN}successfully${RESET}."
echo ""

# ── Step 4: Configure Service Account and Permissions ───────────────────────
echo -e "${BOLD}Step 4 of 7 — Configuring IAM Service Account${RESET}"
echo ""

SA_EMAIL="finance-agent-sa@${PROJECT_ID}.iam.gserviceaccount.com"

if gcloud iam service-accounts describe "${SA_EMAIL}" --project="${PROJECT_ID}" &>/dev/null; then
  echo -e "  Service account ${CYAN}finance-agent-sa${RESET} already exists."
else
  echo -e "  Creating service account ${CYAN}finance-agent-sa${RESET}..."
  gcloud iam service-accounts create finance-agent-sa \
      --description="Runtime identity for the CC Finance Monitor Job" \
      --display-name="Finance Agent Service Account" \
      --project="${PROJECT_ID}" --quiet >/dev/null
  echo -e "  Waiting 10 seconds for service account IAM propagation..."
  sleep 10
fi

echo -e "  Granting Secret Manager accessor permissions to Service Account..."
gcloud secrets add-iam-policy-binding agent-credentials \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="roles/secretmanager.secretAccessor" \
    --project="${PROJECT_ID}" --quiet >/dev/null

gcloud secrets add-iam-policy-binding agent-token \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="roles/secretmanager.secretAccessor" \
    --project="${PROJECT_ID}" --quiet >/dev/null

echo -e "  Granting Vertex AI execution permissions (ADC) to Service Account..."
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="roles/aiplatform.user" \
    --quiet >/dev/null

echo -e "  Granting Run Invoker permissions to Service Account (for scheduling)..."
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="roles/run.invoker" \
    --quiet >/dev/null

echo -e "  IAM bindings configured ${GREEN}successfully${RESET}."
echo ""

# ── Step 5: Build and Push Docker Container ───────────────────────────────
echo -e "${BOLD}Step 5 of 7 — Building Container Image via Cloud Build${RESET}"
echo ""

if gcloud artifacts repositories describe agent-repo --location=us-central1 --project="${PROJECT_ID}" &>/dev/null; then
  echo -e "  Artifact Registry repository ${CYAN}agent-repo${RESET} already exists."
else
  echo -e "  Creating Artifact Registry repository ${CYAN}agent-repo${RESET}..."
  gcloud artifacts repositories create agent-repo \
      --repository-format=docker \
      --location=us-central1 \
      --project="${PROJECT_ID}" --quiet >/dev/null
fi

IMAGE_URI="us-central1-docker.pkg.dev/${PROJECT_ID}/agent-repo/finance-agent:latest"

echo -e "  Triggering Cloud Build for ${YELLOW}${IMAGE_URI}${RESET}..."
gcloud builds submit --tag "${IMAGE_URI}" --project="${PROJECT_ID}"
echo ""

# ── Step 6: Deploy/Update Cloud Run Job ─────────────────────────────────────
echo -e "${BOLD}Step 6 of 7 — Deploying Cloud Run Job${RESET}"
echo ""

if gcloud run jobs describe finance-monitor-job --region=us-central1 --project="${PROJECT_ID}" &>/dev/null; then
  echo -e "  Updating Cloud Run Job ${CYAN}finance-monitor-job${RESET}..."
  gcloud run jobs update finance-monitor-job \
      --image "${IMAGE_URI}" \
      --region us-central1 \
      --service-account="${SA_EMAIL}" \
      --set-secrets="/secrets/credentials/credentials.json=agent-credentials:latest,/secrets/token/token.json=agent-token:latest" \
      --set-env-vars="CREDENTIALS_FILE=/secrets/credentials/credentials.json,TOKEN_FILE=/secrets/token/token.json" \
      --command="uv" \
      --args="run","python","-m","app.agent" \
      --project="${PROJECT_ID}" --quiet >/dev/null
else
  echo -e "  Creating Cloud Run Job ${CYAN}finance-monitor-job${RESET}..."
  gcloud run jobs create finance-monitor-job \
      --image "${IMAGE_URI}" \
      --region us-central1 \
      --service-account="${SA_EMAIL}" \
      --set-secrets="/secrets/credentials/credentials.json=agent-credentials:latest,/secrets/token/token.json=agent-token:latest" \
      --set-env-vars="CREDENTIALS_FILE=/secrets/credentials/credentials.json,TOKEN_FILE=/secrets/token/token.json" \
      --command="uv" \
      --args="run","python","-m","app.agent" \
      --project="${PROJECT_ID}" --quiet >/dev/null
fi

echo -e "  Cloud Run Job deployed ${GREEN}successfully${RESET}."
echo ""

# ── Step 7: Automate Daily Scans with Cloud Scheduler ───────────────────────
echo -e "${BOLD}Step 7 of 7 — Creating Cloud Scheduler Automation${RESET}"
echo ""

JOB_URI="https://us-central1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT_ID}/jobs/finance-monitor-job:run"

if gcloud scheduler jobs describe daily-finance-scan --location=us-central1 --project="${PROJECT_ID}" &>/dev/null; then
  echo -e "  Updating Cloud Scheduler job ${CYAN}daily-finance-scan${RESET}..."
  gcloud scheduler jobs update http daily-finance-scan \
      --location us-central1 \
      --schedule "0 8 * * *" \
      --uri "${JOB_URI}" \
      --http-method POST \
      --oauth-service-account-email "${SA_EMAIL}" \
      --project="${PROJECT_ID}" --quiet >/dev/null
else
  echo -e "  Creating Cloud Scheduler job ${CYAN}daily-finance-scan${RESET}..."
  gcloud scheduler jobs create http daily-finance-scan \
      --location us-central1 \
      --schedule "0 8 * * *" \
      --uri "${JOB_URI}" \
      --http-method POST \
      --oauth-service-account-email "${SA_EMAIL}" \
      --project="${PROJECT_ID}" --quiet >/dev/null
fi

echo -e "  Cloud Scheduler job scheduled ${GREEN}successfully${RESET}."
echo ""

# ── Summary ───────────────────────────────────────────────────────────────────
echo -e "${BOLD}${CYAN}============================================================${RESET}"
echo -e "${BOLD}${GREEN}  Deployment completed successfully!${RESET}"
echo -e "${BOLD}${CYAN}============================================================${RESET}"
echo ""
echo -e "  ${BOLD}Cloud Run Job:${RESET} finance-monitor-job"
echo -e "  ${BOLD}Region       :${RESET} us-central1"
echo -e "  ${BOLD}Cron Schedule:${RESET} 0 8 * * * (Daily at 8:00 AM)"
echo -e "  ${BOLD}Identity     :${RESET} ${SA_EMAIL}"
echo ""
echo -e "  ${BOLD}To trigger manually right now:${RESET}"
echo -e "    gcloud run jobs execute finance-monitor-job --region=us-central1"
echo ""
echo -e "  ${BOLD}To monitor logs in real-time:${RESET}"
echo -e "    gcloud logging read \"resource.type=cloud_run_job AND resource.labels.job_name=finance-monitor-job\" --limit=20"
echo ""

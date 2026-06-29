#!/usr/bin/env bash
# =============================================================================
# setup_deploy.sh — Deployment Prerequisites Setup
# Prepares your Google Cloud project for Vertex AI Agent Runtime deployment.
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
echo -e "${BOLD}${CYAN}  Agentic Credit Card Finance Monitor — Deploy Setup${RESET}"
echo -e "${BOLD}${CYAN}============================================================${RESET}"
echo ""

# ── Preflight: require gcloud ─────────────────────────────────────────────────
if ! command -v gcloud &>/dev/null; then
  echo -e "${RED}[ERROR]${RESET} 'gcloud' CLI is required but not installed."
  echo "        Please install it from: https://cloud.google.com/sdk/docs/install"
  exit 1
fi

# ── Preflight: check for local secrets ────────────────────────────────────────
if [[ ! -f "credentials.json" ]]; then
  echo -e "${RED}[ERROR]${RESET} 'credentials.json' is missing from the project root."
  echo "        Follow setup_gcp.sh steps to generate and download it first."
  exit 1
fi

if [[ ! -f "token.json" ]]; then
  echo -e "${RED}[ERROR]${RESET} 'token.json' is missing from the project root."
  echo "        Please run 'agents-cli playground' locally once to authorize your"
  echo "        Gmail/Sheets credentials and generate this token before deploying."
  exit 1
fi

# ── Step 1: Grab GCP Project configuration ───────────────────────────────────
echo -e "${BOLD}Step 1 of 4 — Resolving Google Cloud Project details${RESET}"
echo ""

PROJECT_ID=$(gcloud config get-value project 2>/dev/null || true)
if [[ -z "${PROJECT_ID}" ]]; then
  read -rp "  Enter your GCP PROJECT_ID: " PROJECT_ID
else
  echo -e "  Detected active project ID: ${YELLOW}${PROJECT_ID}${RESET}"
  read -rp "  Enter your PROJECT_ID [press Enter to use '${PROJECT_ID}']: " USER_INPUT
  PROJECT_ID="${USER_INPUT:-${PROJECT_ID}}"
fi

if [[ -z "${PROJECT_ID}" ]]; then
  echo -e "${RED}[ERROR]${RESET} PROJECT_ID cannot be empty. Exiting."
  exit 1
fi

# Fetch project number dynamically using gcloud
echo -n "  Retrieving project number ... "
PROJECT_NUMBER=$(gcloud projects list --filter="projectId=${PROJECT_ID}" --format="value(projectNumber)" 2>/dev/null || true)

if [[ -z "${PROJECT_NUMBER}" ]]; then
  echo -e "${RED}FAILED${RESET}"
  echo -e "  ${RED}[ERROR]${RESET} Could not retrieve the project number for project ID '${PROJECT_ID}'."
  echo "          Ensure your gcloud CLI is authenticated and has permission to view this project."
  exit 1
fi
echo -e "${GREEN}${PROJECT_NUMBER}${RESET}"
echo ""

# ── Step 2: Enable Secret Manager API ──────────────────────────────────────────
echo -e "${BOLD}Step 2 of 4 — Enabling Secret Manager API${RESET}"
echo ""

API="secretmanager.googleapis.com"
echo -ne "  Enabling ${CYAN}${API}${RESET} ... "
if gcloud services enable "${API}" --project="${PROJECT_ID}" --quiet &>/dev/null; then
  echo -e "${GREEN}✓ done${RESET}"
else
  echo -e "${RED}✗ FAILED${RESET}"
  echo -e "  ${YELLOW}[WARN]${RESET} Could not enable ${API}. Ensure you have 'Service Usage Admin' role."
  exit 1
fi
echo ""

# ── Step 3: Configure Secret Manager Secrets ──────────────────────────────────
echo -e "${BOLD}Step 3 of 4 — Uploading secrets to Google Secret Manager${RESET}"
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

echo -e "  OAuth secrets configured ${GREEN}successfully${RESET}."
echo ""

# ── Step 4: Grant Secret Manager permissions to Vertex AI ──────────────────────
echo -e "${BOLD}Step 4 of 4 — Binding Secret Access permissions to Vertex AI Agent Runtime${RESET}"
echo ""

SERVICE_AGENT="service-${PROJECT_NUMBER}@gcp-sa-aiplatform-re.iam.gserviceaccount.com"
echo -e "  Platform Vertex Service Account: ${YELLOW}${SERVICE_AGENT}${RESET}"
echo ""

echo -ne "  Granting read access on ${CYAN}agent-credentials${RESET} ... "
if gcloud secrets add-iam-policy-binding agent-credentials \
    --member="serviceAccount:${SERVICE_AGENT}" \
    --role="roles/secretmanager.secretAccessor" \
    --project="${PROJECT_ID}" --quiet &>/dev/null; then
  echo -e "${GREEN}✓ done${RESET}"
else
  echo -e "${RED}✗ FAILED${RESET}"
  echo -e "  ${YELLOW}[WARN]${RESET} Could not bind policy on agent-credentials."
fi

echo -ne "  Granting read access on ${CYAN}agent-token${RESET} ... "
if gcloud secrets add-iam-policy-binding agent-token \
    --member="serviceAccount:${SERVICE_AGENT}" \
    --role="roles/secretmanager.secretAccessor" \
    --project="${PROJECT_ID}" --quiet &>/dev/null; then
  echo -e "${GREEN}✓ done${RESET}"
else
  echo -e "${RED}✗ FAILED${RESET}"
  echo -e "  ${YELLOW}[WARN]${RESET} Could not bind policy on agent-token."
fi
echo ""

# ── Summary ───────────────────────────────────────────────────────────────────
echo -e "${BOLD}${CYAN}============================================================${RESET}"
echo -e "${BOLD}${GREEN}  Deployment Setup Completed Successfully!${RESET}"
echo -e "${BOLD}${CYAN}============================================================${RESET}"
echo ""
echo -e "  Your GCP Project is fully prepared for Agent Runtime deployment."
echo ""
echo -e "  ${BOLD}Run the following command to deploy your agent:${RESET}"
echo -e "  ${CYAN}agents-cli deploy \\"
echo -e "    --deployment-target agent_runtime \\"
echo -e "    --secrets \"CREDENTIALS_CONTENT=agent-credentials,TOKEN_CONTENT=agent-token\" \\"
echo -e "    --project=${PROJECT_ID} \\"
echo -e "    --region=us-central1 \\"
echo -e "    --no-confirm-project${RESET}"
echo ""

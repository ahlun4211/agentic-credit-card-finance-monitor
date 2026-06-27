#!/usr/bin/env bash
# =============================================================================
# setup_gcp.sh — Agentic Credit Card Finance Monitor
# Enables required Google Cloud APIs and guides OAuth Consent Screen setup.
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
echo -e "${BOLD}${CYAN}  Agentic Credit Card Finance Monitor — GCP Setup${RESET}"
echo -e "${BOLD}${CYAN}============================================================${RESET}"
echo ""

# ── Preflight: require gcloud ─────────────────────────────────────────────────
if ! command -v gcloud &>/dev/null; then
  echo -e "${RED}[ERROR]${RESET} 'gcloud' CLI not found."
  echo "        Install it from: https://cloud.google.com/sdk/docs/install"
  exit 1
fi

# ── Step 1: Prompt for PROJECT_ID ─────────────────────────────────────────────
echo -e "${BOLD}Step 1 of 3 — Google Cloud Project${RESET}"
echo ""

# Attempt to read the currently active project as a sensible default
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
echo ""

# Set the project for all subsequent gcloud commands in this shell session
gcloud config set project "${PROJECT_ID}" --quiet

# ── Step 2: Enable required APIs ─────────────────────────────────────────────
echo -e "${BOLD}Step 2 of 3 — Enabling Required APIs${RESET}"
echo ""

APIS=(
  "gmail.googleapis.com"
  "gmailmcp.googleapis.com"
  "sheets.googleapis.com"
  "drive.googleapis.com"
  "aiplatform.googleapis.com"
)

for API in "${APIS[@]}"; do
  echo -ne "  Enabling ${CYAN}${API}${RESET} ... "
  if gcloud services enable "${API}" --project="${PROJECT_ID}" --quiet 2>/dev/null; then
    echo -e "${GREEN}✓ done${RESET}"
  else
    echo -e "${RED}✗ FAILED${RESET}"
    echo -e "  ${YELLOW}[WARN]${RESET} Could not enable ${API}. Check that you have 'Service Usage Admin' role on project '${PROJECT_ID}'."
  fi
done

echo ""

# ── Step 3: OAuth Consent Screen URL ─────────────────────────────────────────
echo -e "${BOLD}Step 3 of 3 — Configure the Desktop OAuth Consent Screen${RESET}"
echo ""
echo -e "  ${YELLOW}[ACTION REQUIRED]${RESET} Open the URL below in your browser to"
echo -e "  configure the OAuth Consent Screen for your project."
echo ""
echo -e "  ${BOLD}${CYAN}https://console.cloud.google.com/apis/credentials/consent?project=${PROJECT_ID}${RESET}"
echo ""
echo -e "  Follow these steps on that page:"
echo -e "   1. Select ${BOLD}External${RESET} user type → click ${BOLD}Create${RESET}."
echo -e "   2. Fill in ${BOLD}App name${RESET} (e.g. 'Finance Monitor') and your email."
echo -e "   3. Click ${BOLD}Save and Continue${RESET} through all sections."
echo -e "   4. On the ${BOLD}Test users${RESET} page, add the Gmail address"
echo -e "      that holds your 'Project-Statements' emails."
echo ""
echo -e "  ${YELLOW}[IMPORTANT]${RESET} Add yourself as an OAuth Test User"
echo -e "  ──────────────────────────────────────────────────────────"
echo -e "  While the consent screen is in Testing mode (the default), Google"
echo -e "  blocks sign-in for any account that has not been explicitly allowlisted"
echo -e "  — including your own. You will see an \"Access blocked\" error if you"
echo -e "  skip this step."
echo ""
echo -e "  ${BOLD}${CYAN}https://console.cloud.google.com/auth/audience?project=${PROJECT_ID}${RESET}"
echo ""
echo -e "   1. Click the ${BOLD}Audience${RESET} tab (or 'Test Users' section)."
echo -e "   2. Under ${BOLD}Test users${RESET}, click ${BOLD}+ ADD USERS${RESET}."
echo -e "   3. Enter your Gmail address and click ${BOLD}Save${RESET}."
echo -e "   4. ${YELLOW}Wait 1–2 minutes${RESET} for the change to propagate before"
echo -e "      running the agent for the first time."
echo ""
echo -e "  After the Consent Screen is configured, create your OAuth 2.0 client:"
echo ""
echo -e "  ${BOLD}${CYAN}https://console.cloud.google.com/apis/credentials?project=${PROJECT_ID}${RESET}"
echo ""
echo -e "  On that page:"
echo -e "   1. Click ${BOLD}+ Create Credentials${RESET} → ${BOLD}OAuth client ID${RESET}."
echo -e "   2. Application type: ${BOLD}Desktop app${RESET}."
echo -e "   3. Name it (e.g. 'Finance Monitor Desktop') → click ${BOLD}Create${RESET}."
echo -e "   4. Click ${BOLD}Download JSON${RESET} and save the file as:"
echo ""
echo -e "      ${BOLD}credentials.json${RESET}  (in the root of this project)"
echo ""


# ── Summary ───────────────────────────────────────────────────────────────────
echo -e "${BOLD}${CYAN}============================================================${RESET}"
echo -e "${BOLD}${GREEN}  Setup complete!${RESET}"
echo -e "${BOLD}${CYAN}============================================================${RESET}"
echo ""
echo -e "  ${BOLD}Project ID  :${RESET} ${PROJECT_ID}"
echo -e "  ${BOLD}APIs enabled:${RESET} gmail, sheets, drive, aiplatform (Vertex AI)"
echo ""
echo -e "  ${BOLD}Next steps:${RESET}"
echo -e "   1. Ensure ${BOLD}credentials.json${RESET} is in the project root."
echo -e "   2. Refer to ${BOLD}README.md${RESET} for the exact, step-by-step setup:"
echo -e "      - Creating the python virtual environment"
echo -e "      - Installing dependencies with ${BOLD}agents-cli install${RESET}"
echo -e "      - Selecting your Gemini auth (Option A: AI Studio Key vs Option B: Vertex AI ADC)"
echo -e "      - Optionally seeding mock test data via ${BOLD}generate_mock_sheet.py${RESET}"
echo -e "      - Launching the agent via ${BOLD}agents-cli playground${RESET}"
echo ""

# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""
Centralized application configuration and constants module.
"""

from __future__ import annotations

import os
from pathlib import Path

# Load local environment variables if python-dotenv is present
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

# ==========================================
# 1. Static Configuration Constants (PEP 8)
# ==========================================

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]

import base64
import json

# Define initial file paths (default to local files)
credentials_path = os.environ.get("CREDENTIALS_FILE", "credentials.json")
token_path = os.environ.get("TOKEN_FILE", "token.json")

# Support dynamic credential/token injection from environment variables (Option B)
credentials_content = os.environ.get("CREDENTIALS_CONTENT")
if credentials_content:
    try:
        # Try base64 decoding first
        decoded = base64.b64decode(credentials_content).decode("utf-8")
        # Validate that it is valid JSON
        json.loads(decoded)
        credentials_json = decoded
    except Exception:
        # Fall back to raw string
        credentials_json = credentials_content
    
    tmp_creds = Path("/tmp/credentials.json")
    try:
        tmp_creds.parent.mkdir(parents=True, exist_ok=True)
        tmp_creds.write_text(credentials_json, encoding="utf-8")
        credentials_path = str(tmp_creds)
        os.environ["CREDENTIALS_FILE"] = credentials_path
        print(f"[CONFIG] Dynamic credentials successfully written to {credentials_path}")
    except Exception as e:
        print(f"[CONFIG] Warning: Could not write dynamic credentials: {e}")

token_content = os.environ.get("TOKEN_CONTENT")
if token_content:
    try:
        # Try base64 decoding first
        decoded = base64.b64decode(token_content).decode("utf-8")
        # Validate that it is valid JSON
        json.loads(decoded)
        token_json = decoded
    except Exception:
        # Fall back to raw string
        token_json = token_content
    
    tmp_token = Path("/tmp/token.json")
    try:
        tmp_token.parent.mkdir(parents=True, exist_ok=True)
        tmp_token.write_text(token_json, encoding="utf-8")
        token_path = str(tmp_token)
        os.environ["TOKEN_FILE"] = token_path
        print(f"[CONFIG] Dynamic token successfully written to {token_path}")
    except Exception as e:
        print(f"[CONFIG] Warning: Could not write dynamic token: {e}")

CREDENTIALS_FILE = credentials_path
TOKEN_FILE = token_path
GEMINI_MODEL = "gemini-2.5-flash"

GMAIL_QUERY = "label:Project-Statements is:unread"
GMAIL_MCP_URL = "https://gmailmcp.googleapis.com/mcp/v1"

FOLDER_NAME = "Agentic Credit Card Finance Monitor"
INSIGHTS_TAB = "Insights_Log"

MONTH_NAMES = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]

HEADER_ROW = [
    "Due Date",
    "Company",
    "Card Name",
    "Last 4 Digits",
    "Balance ($)",
    "Running Total ($)",
    "Gmail Message-ID",
]
INSIGHTS_HEADER = [
    "Timestamp",
    "Time Period Compared",
    "Category",
    "Observation",
    "Severity",
]

SKILLS_BASE_DIR = Path(__file__).parent / "skills"


# ==========================================
# 2. Dynamic Environment Configurations
# ==========================================


def get_gemini_api_key() -> str | None:
    """Dynamically retrieve the Gemini API key from environment variables."""
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")


def get_logs_bucket_name() -> str | None:
    """Dynamically retrieve the OTEL/ADK logging GCS bucket name."""
    return os.environ.get("LOGS_BUCKET_NAME")


def get_allow_origins() -> list[str] | None:
    """Dynamically retrieve the ALLOW_ORIGINS list."""
    origins = os.environ.get("ALLOW_ORIGINS")
    if origins:
        return origins.split(",")
    return None


def init_gcp_environment() -> None:
    """Configure Google GenAI client Vertex AI/AI Studio routing environment variables."""
    import google.auth

    api_key = get_gemini_api_key()
    if not api_key:
        try:
            _, project_id = google.auth.default()
            os.environ["GOOGLE_CLOUD_PROJECT"] = project_id
            os.environ["GOOGLE_CLOUD_LOCATION"] = "global"
            os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "True"
        except Exception:
            os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "False"
    else:
        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "False"
        if "GEMINI_API_KEY" in os.environ and "GOOGLE_API_KEY" not in os.environ:
            os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]

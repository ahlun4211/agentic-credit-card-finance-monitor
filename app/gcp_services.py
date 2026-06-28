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
GCP and Gemini API services and authorization module.
"""

from __future__ import annotations

import os
from pathlib import Path

from google import genai
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]

CREDENTIALS_FILE = "credentials.json"
TOKEN_FILE = "token.json"
GEMINI_MODEL = "gemini-2.5-flash"

# Lazy-initialized service clients
_creds = None
_gmail_service = None
_drive_service = None
_sheets_service = None
_gemini_client = None


def get_credentials() -> Credentials:
    """Return valid OAuth 2.0 credentials, refreshing or re-authorising as needed."""
    global _creds
    if _creds is not None:
        return _creds

    creds: Credentials | None = None
    if Path(TOKEN_FILE).exists():
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    has_modify_scope = False
    if creds and creds.scopes:
        has_modify_scope = any(
            s in creds.scopes
            for s in [
                "https://www.googleapis.com/auth/gmail.modify",
                "https://mail.google.com/",
            ]
        )

    if not creds or not creds.valid or not has_modify_scope:
        if creds and creds.expired and creds.refresh_token and has_modify_scope:
            try:
                creds.refresh(Request())
            except Exception as exc:
                print(f"[AUTH] Token refresh failed ({exc}); initiating new flow.")
                creds = None
        else:
            creds = None

        if not creds:
            if not Path(CREDENTIALS_FILE).exists():
                raise FileNotFoundError(
                    f"'{CREDENTIALS_FILE}' not found. Download it from Google Cloud Console "
                    "(OAuth 2.0 Desktop client) and place it in the working directory."
                )
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        Path(TOKEN_FILE).write_text(creds.to_json())
        print("[AUTH] Token saved to", TOKEN_FILE)

    _creds = creds
    return creds


def get_gmail_service():
    """Return a lazy-initialized Gmail service client."""
    global _gmail_service
    if _gmail_service is None:
        _gmail_service = build("gmail", "v1", credentials=get_credentials())
    return _gmail_service


def get_drive_service():
    """Return a lazy-initialized Google Drive service client."""
    global _drive_service
    if _drive_service is None:
        _drive_service = build("drive", "v3", credentials=get_credentials())
    return _drive_service


def get_sheets_service():
    """Return a lazy-initialized Google Sheets service client."""
    global _sheets_service
    if _sheets_service is None:
        _sheets_service = build("sheets", "v4", credentials=get_credentials())
    return _sheets_service


def get_gemini_client():
    """Return a lazy-initialized Gemini API client."""
    global _gemini_client
    if _gemini_client is None:
        api_key = os.environ.get("GEMINI_API_KEY", "")
        _gemini_client = genai.Client(api_key=api_key)
    return _gemini_client

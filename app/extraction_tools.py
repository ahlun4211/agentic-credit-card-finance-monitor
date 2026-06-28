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
Pydantic schemas and LLM/Gemini extraction utilities.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from google import genai
from google.genai import types as genai_types
from pydantic import BaseModel, Field, field_validator

from . import config

GEMINI_MODEL = config.GEMINI_MODEL


class StatementRecord(BaseModel):
    """Parsed credit card statement extracted from an email body."""

    company: str = Field(..., description="Issuing company / bank name")
    card_name: str = Field(..., description="Name of the credit card product")
    last_four: str = Field(..., description="Last 4 digits of the card number")
    due_date: str = Field(..., description="Payment due date in YYYY-MM-DD format")
    balance: float = Field(..., description="Current statement balance as a float")

    @field_validator("last_four")
    @classmethod
    def validate_last_four(cls, v: str) -> str:
        digits = re.sub(r"\D", "", v)
        if len(digits) != 4:
            raise ValueError(f"last_four must be exactly 4 digits, got: '{v}'")
        return digits

    @field_validator("due_date")
    @classmethod
    def validate_due_date(cls, v: str) -> str:
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%B %d, %Y", "%b %d, %Y", "%d-%b-%Y"):
            try:
                return datetime.strptime(v.strip(), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
        raise ValueError(f"Unrecognised due_date format: '{v}'")

    @field_validator("balance", mode="before")
    @classmethod
    def coerce_balance(cls, v: Any) -> float:
        if isinstance(v, str):
            v = re.sub(r"[$,\s]", "", v)
        return float(v)


def extract_statement_with_gemini(
    client: genai.Client,
    email_subject: str,
    email_body: str,
) -> StatementRecord | None:
    """Use Gemini to parse a single email into a StatementRecord."""
    schema = {
        "type": "object",
        "properties": {
            "company": {"type": "string"},
            "card_name": {"type": "string"},
            "last_four": {"type": "string"},
            "due_date": {"type": "string"},
            "balance": {"type": "number"},
        },
        "required": ["company", "card_name", "last_four", "due_date", "balance"],
    }

    system_prompt = (
        "You are a financial data extraction specialist. "
        "Extract credit card statement data from the provided email text. "
        "Return ONLY valid JSON matching the schema with no additional text. "
        "For due_date, always output in YYYY-MM-DD format. "
        "For balance, output only the numeric value (no currency symbols). "
        "For last_four, output only the 4-digit card number suffix. "
        "If any required field cannot be found, output null for that field."
    )

    user_prompt = f"Subject: {email_subject}\n\nEmail Body:\n{email_body[:8000]}"

    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=user_prompt,
            config=genai_types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.0,
            ),
        )

        raw_json = response.text.strip()
        data = json.loads(raw_json)

        required_fields = ["company", "card_name", "last_four", "due_date", "balance"]
        for field in required_fields:
            if data.get(field) is None or data.get(field) == "":
                print(f"[GEMINI] Null field '{field}' in extraction; skipping email.")
                return None

        return StatementRecord(**data)

    except (json.JSONDecodeError, ValueError) as exc:
        print(f"[GEMINI] Extraction parse error: {exc}")
        return None
    except Exception as exc:
        print(f"[GEMINI] API error during extraction: {exc}")
        return None

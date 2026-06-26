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

import os
import google.auth

from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import Gemini
from google.genai import types

from . import tools

# Determine whether to use Vertex AI or Gemini API (AI Studio)
api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")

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


root_agent = Agent(
    name="finance_monitor",
    model=Gemini(
        model="gemini-2.0-flash",
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction="""You are a personal credit card finance monitor.

You have two primary capabilities:

1. PROCESS EMAILS — When the user asks you to read emails, check
   for new statements, or process Gmail, call process_new_statements.

2. ANALYZE DATA — When the user asks you to analyze spending,
   detect anomalies, compare year-over-year, or find issues,
   call analyze_financial_data with the relevant years.

After each tool call, summarise what was found in plain English.
Never make up financial figures — only report what the tools return.""",
    tools=[
        tools.process_new_statements,
        tools.analyze_financial_data,
        tools.get_spreadsheet_summary,
        tools.mark_emails_read,
    ],
)

app = App(
    root_agent=root_agent,
    name="app",
)

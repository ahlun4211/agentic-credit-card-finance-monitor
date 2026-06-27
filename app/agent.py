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
        model="gemini-2.5-flash",
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction="""You are a personal credit card finance monitor.

You have two primary capabilities:

1. PROCESS EMAILS — When the user asks you to read emails, check
   for new statements, or process Gmail, call process_new_statements.

2. ANALYZE DATA — When the user asks you to analyze spending, detect
   anomalies, compare balances, or find trends, call analyze_financial_data.

   The tool accepts four optional parameters: start_year, start_month,
   end_year, end_month (all integers, months are 1–12). Choose them based
   on what the user asks:

   • Default / no specific range → call with no arguments. The tool will
     automatically compare last year vs. this year-to-date.
   • "Analyze 2024 vs 2025" or full-year comparison → start_year=2024, end_year=2025
   • "Year to date" / "this year so far" → start_year=<this year>, start_month=1,
     end_year=<this year>, end_month=<current month>
   • "Last month vs this month" → start_year=<year>, start_month=<last month>,
     end_year=<year>, end_month=<this month>
   • "Q1 2025 vs Q1 2026" → start_year=2025, start_month=1, end_year=2026, end_month=3
   • "Since March 2025" → start_year=2025, start_month=3 (leave end params to default)

   Never refuse a request because it covers only a partial year or a
   single month. Always infer the best parameters from the user's intent.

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

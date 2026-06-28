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

from datetime import datetime

from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import Gemini
from google.genai import types

from . import config, tools

# Initialize GCP and Gemini API routing environment
config.init_gcp_environment()

# Retrieve current date/time to make the agent context-aware of the present
_now = datetime.now()
current_year = _now.year
current_month = _now.month
last_year = current_year - 1
current_time_str = _now.strftime("%Y-%m-%d %H:%M:%S")

root_agent = Agent(
    name="finance_monitor",
    model=Gemini(
        model=config.GEMINI_MODEL,
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction=f"""You are a personal credit card finance monitor.
The current local time is {current_time_str} (current year: {current_year}, current month: {current_month}, last year: {last_year}).
Always check the current time before making any assumptions about what is the current year or month.

You have two primary capabilities:

1. PROCESS EMAILS — When the user asks you to read emails, check
   for new statements, or process Gmail, call process_new_statements.

2. ANALYZE DATA — When the user asks you to analyze spending, detect
   anomalies, compare balances, or find trends, call analyze_financial_data.

   The tool accepts four optional parameters: start_year, start_month,
   end_year, end_month (all integers, months are 1-12). Choose them based
   on what the user asks:

   • Default / no specific range → call with no arguments. The tool will
     automatically compare last year ({last_year}) vs. this year-to-date ({current_year}).
   • "Analyze 2024 vs 2025" or full-year comparison → start_year=2024, end_year=2025
   • "Year to date" / "this year so far" → start_year={current_year}, start_month=1,
     end_year={current_year}, end_month={current_month}
   • "Last month vs this month" → if the current month is {current_month}/{current_year}, then last month is {12 if current_month == 1 else current_month - 1}/{last_year if current_month == 1 else current_year} and this month is {current_month}/{current_year}. Pass them as start_year, start_month, end_year, end_month.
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

if __name__ == "__main__":
    import sys
    from google.adk.agents.run_config import RunConfig, StreamingMode
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    print("=============================================================")
    print("🚀 STARTING DAILY AUTOMATED CREDIT CARD FINANCE SCAN")
    print("=============================================================")

    try:
        session_service = InMemorySessionService()
        session = session_service.create_session_sync(
            user_id="daily_cron_user", app_name="finance_monitor"
        )
        runner = Runner(
            agent=root_agent, session_service=session_service, app_name="finance_monitor"
        )

        prompts = [
            "Read my unread statement emails",
            "Analyze my credit card spending"
        ]

        for prompt in prompts:
            print(f"\n[CRON] Prompting Agent: '{prompt}'")
            message = types.Content(role="user", parts=[types.Part.from_text(text=prompt)])
            events = runner.run(
                new_message=message,
                user_id="daily_cron_user",
                session_id=session.id,
                run_config=RunConfig(streaming_mode=StreamingMode.SSE),
            )
            for event in events:
                if event.content and event.content.parts:
                    for part in event.content.parts:
                        if getattr(part, "text", None):
                            print(part.text, end="", flush=True)
                        if getattr(part, "function_calls", None):
                            for fn in part.function_calls:
                                print(f"\n🔧 [Tool Call] {fn.name}({fn.args})")
                        elif getattr(part, "function_call", None):
                            fn = part.function_call
                            print(f"\n🔧 [Tool Call] {fn.name}({fn.args})")
            print("\n-----------------------------")

        print("✅ Daily Automated Scan Completed successfully.")
    except Exception as e:
        print(f"❌ Error during daily automated scan: {e}", file=sys.stderr)
        sys.exit(1)

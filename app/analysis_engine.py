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
Spending analysis and financial anomaly/insight engine module.
"""

from __future__ import annotations

import importlib.util
import time
from datetime import datetime
from pathlib import Path

from google.genai import types as genai_types

from .gcp_services import (
    GEMINI_MODEL,
)
from .spreadsheet_tools import (
    FOLDER_NAME,
    INSIGHTS_TAB,
    MONTH_NAMES,
)

# ---------------------------------------------------------------------------
# Agent Skills Loader
# ---------------------------------------------------------------------------
SKILLS_BASE_DIR = Path(__file__).parent.parent / ".agents" / "skills"


def _load_skill_module(skill_name: str):
    """Load and return the module at .agents/skills/<skill_name>/scripts/skill.py."""
    skill_path = SKILLS_BASE_DIR / skill_name / "scripts" / "skill.py"
    if not skill_path.exists():
        raise FileNotFoundError(
            f"[SKILLS] Skill script not found: {skill_path}\n"
            f"         Ensure .agents/skills/{skill_name}/scripts/skill.py exists."
        )
    spec = importlib.util.spec_from_file_location(skill_name, skill_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Load skill modules once at import time
_skill_historical = _load_skill_module("analyze-historical-trends")
_skill_anomaly = _load_skill_module("log-financial-anomaly")

fetch_historical_data_impl = _skill_historical.fetch_historical_data_impl
log_insight_to_sheet_impl = _skill_anomaly.log_insight_to_sheet_impl
_get_existing_insights = _skill_anomaly._get_existing_insights


def analyze_financial_data(
    start_year: int | None = None,
    start_month: int | None = None,
    end_year: int | None = None,
    end_month: int | None = None,
) -> dict:
    """Fetch monthly balance data and identify spending spikes, debt creep, or missing statements.

    Supports four analysis modes based on the parameters provided:
    - **Default (no args)**: compares last calendar year vs. the current year-to-date,
      then drills into last month vs. this month.
    - **Full-year comparison**: pass start_year and end_year (e.g. 2024 → 2025).
    - **Year-to-date**: pass only start_year and end_year with no month bounds.
    - **Month-to-month or custom range**: pass start_year + start_month and/or
      end_year + end_month to scope the analysis to specific months.

    Args:
        start_year:  First year of the analysis window (default: last calendar year).
        start_month: First month (1-12) of the window (default: January, or current month for YTD).
        end_year:    Last year of the analysis window (default: current year).
        end_month:   Last month (1-12) of the window (default: current calendar month).

    Returns:
        dict: A summary of the anomalies detected and logged.
    """
    now = datetime.now()
    current_year = now.year
    current_month = now.month
    last_year = current_year - 1
    sheet_name = f"Monthly_Finances_{current_year}"

    # Apply defaults so every path has concrete values.
    resolved_start_year = start_year if start_year is not None else last_year
    resolved_end_year = end_year if end_year is not None else current_year
    resolved_start_month = start_month if start_month is not None else 1
    resolved_end_month = end_month if end_month is not None else current_month

    years_needed = list(range(resolved_start_year, resolved_end_year + 1))

    # Human-readable description of the window being analysed.
    start_label = f"{MONTH_NAMES[resolved_start_month - 1]} {resolved_start_year}"
    end_label = f"{MONTH_NAMES[resolved_end_month - 1]} {resolved_end_year}"
    range_label = (
        f"{start_label} → {end_label}" if start_label != end_label else start_label
    )

    import app.tools

    sheets_service = app.tools.get_sheets_service()
    drive_service = app.tools.get_drive_service()
    gemini_client = app.tools.get_gemini_client()

    folder_id = app.tools.get_or_create_folder(drive_service, FOLDER_NAME)
    spreadsheet_id = app.tools.get_or_create_spreadsheet(
        drive_service, sheets_service, sheet_name, folder_id
    )
    app.tools._format_all_existing_tabs(sheets_service, spreadsheet_id)
    existing_tabs = app.tools.get_sheet_metadata(sheets_service, spreadsheet_id)

    insights_sheet_id = app.tools.ensure_sheet_tab(
        sheets_service, spreadsheet_id, INSIGHTS_TAB, existing_tabs
    )
    app.tools.setup_insights_tab(
        sheets_service, spreadsheet_id, insights_sheet_id, INSIGHTS_TAB
    )

    fetch_tool = genai_types.Tool(
        function_declarations=[
            genai_types.FunctionDeclaration(
                name="fetch_historical_data",
                description=(
                    "Retrieve aggregated monthly credit card balance data for one or more years. "
                    "Returns a nested dict: year → month → list of float balances."
                ),
                parameters=genai_types.Schema(
                    type=genai_types.Type.OBJECT,
                    properties={
                        "years": genai_types.Schema(
                            type=genai_types.Type.ARRAY,
                            items=genai_types.Schema(type=genai_types.Type.INTEGER),
                            description="List of calendar years to retrieve, e.g. [2025, 2026].",
                        )
                    },
                    required=["years"],
                ),
            )
        ]
    )

    log_tool = genai_types.Tool(
        function_declarations=[
            genai_types.FunctionDeclaration(
                name="log_insight_to_sheet",
                description="Log a financial insight or anomaly to the Insights_Log tab.",
                parameters=genai_types.Schema(
                    type=genai_types.Type.OBJECT,
                    properties={
                        "category": genai_types.Schema(
                            type=genai_types.Type.STRING,
                            description=(
                                "Insight category. One of: 'SpendingSpike', 'DebtCreep', "
                                "'MissingStatement', 'General'."
                            ),
                        ),
                        "observation": genai_types.Schema(
                            type=genai_types.Type.STRING,
                            description="Human-readable description of the anomaly or insight.",
                        ),
                        "severity": genai_types.Schema(
                            type=genai_types.Type.STRING,
                            description="Severity level: 'Low', 'Medium', or 'High'.",
                        ),
                        "time_period_compared": genai_types.Schema(
                            type=genai_types.Type.STRING,
                            description="The specific time period being compared or analyzed (e.g. '2025 vs 2026', 'Jan 2025 vs Feb 2025').",
                        ),
                    },
                    required=["category", "observation", "severity"],
                ),
            )
        ]
    )

    system_prompt = (
        "You are a senior financial analyst AI. Your task is to analyse credit card spending data "
        "and identify anomalies. You have two tools:\n"
        "1. fetch_historical_data(years): retrieves monthly balance data for the given years.\n"
        "2. log_insight_to_sheet(category, observation, severity, time_period_compared): logs insights.\n\n"
        f"Analysis window: {range_label}\n"
        f"Years to fetch: {years_needed}\n"
        f"Months in scope: {MONTH_NAMES[resolved_start_month - 1]} through "
        f"{MONTH_NAMES[resolved_end_month - 1]} (only within the boundary years; "
        f"intermediate years use all 12 months).\n\n"
        "Perform the following steps:\n"
        f"a) Call fetch_historical_data with years={years_needed}.\n"
        "b) Filter the returned data to only the months inside the analysis window.\n"
        "c) Identify spending spikes (>20% month-over-month OR year-over-year increase).\n"
        "d) Identify debt creep (consistent upward trend across 3+ consecutive months).\n"
        "e) Identify missing statements: Check every month and year within the analysis window "
        f"({range_label}). If a month is absent from the fetched results or has an empty list of "
        "balances, but adjacent or surrounding months or years have data, flag it as a 'MissingStatement' "
        "and log it using log_insight_to_sheet. If an entire requested year's spreadsheet is missing or "
        "returned as empty, explicitly log a 'MissingStatement' for that year.\n"
        "f) Log ALL identified issues using log_insight_to_sheet — be specific with amounts, percentages, and "
        "ensure to populate 'time_period_compared' with the comparison range (e.g. 'Jan 2025 vs Feb 2025').\n"
        "g) Log a 'General' summary insight when done, mentioning the date range analysed.\n"
        "Use multiple tool calls as needed. Reason carefully before each log."
    )

    contents: list[genai_types.Content] = [
        genai_types.Content(
            role="user",
            parts=[genai_types.Part(text=system_prompt)],
        )
    ]

    max_iterations = 20
    iteration = 0
    logged_insights = []

    while iteration < max_iterations:
        iteration += 1
        try:
            response = gemini_client.models.generate_content(
                model=GEMINI_MODEL,
                contents=contents,
                config=genai_types.GenerateContentConfig(
                    tools=[fetch_tool, log_tool],
                    tool_config=genai_types.ToolConfig(
                        function_calling_config=genai_types.FunctionCallingConfig(
                            mode=genai_types.FunctionCallingConfigMode.AUTO,
                        )
                    ),
                    temperature=0.2,
                ),
            )
        except Exception as exc:
            print(f"[ANALYTICS] Gemini API error: {exc}")
            return {"status": "error", "message": f"Gemini API error: {exc}"}

        candidate = response.candidates[0] if response.candidates else None
        if not candidate or not candidate.content or not candidate.content.parts:
            print("[ANALYTICS] Gemini returned an empty response or was blocked.")
            break

        parts = candidate.content.parts
        contents.append(genai_types.Content(role="model", parts=parts))

        function_calls = [
            part.function_call
            for part in parts
            if hasattr(part, "function_call") and part.function_call
        ]

        if not function_calls:
            break

        tool_response_parts: list[genai_types.Part] = []
        for fc in function_calls:
            fn_name = fc.name
            fn_args = dict(fc.args) if fc.args else {}

            if fn_name == "fetch_historical_data":
                years_arg = fn_args.get("years", years_needed)
                tool_result = app.tools.fetch_historical_data_impl(
                    sheets_service, drive_service, folder_id, years_arg
                )
            elif fn_name == "log_insight_to_sheet":
                time_period_val = fn_args.get("time_period_compared") or range_label
                tool_result = app.tools.log_insight_to_sheet_impl(
                    sheets_service,
                    spreadsheet_id,
                    INSIGHTS_TAB,
                    fn_args.get("category", "General"),
                    fn_args.get("observation", ""),
                    fn_args.get("severity", "Low"),
                    time_period_val,
                )
                if tool_result.get("status") == "logged":
                    logged_insights.append(
                        {
                            "category": fn_args.get("category"),
                            "observation": fn_args.get("observation"),
                            "severity": fn_args.get("severity"),
                            "time_period_compared": time_period_val,
                        }
                    )
            else:
                tool_result = {"error": f"Unknown tool '{fn_name}'"}

            tool_response_parts.append(
                genai_types.Part(
                    function_response=genai_types.FunctionResponse(
                        name=fn_name,
                        response={"result": tool_result},
                    )
                )
            )

        contents.append(genai_types.Content(role="user", parts=tool_response_parts))
        time.sleep(0.5)

    return {
        "status": "success",
        "message": (
            f"Analysis complete for {range_label}. "
            f"Logged {len(logged_insights)} new insight(s)."
        ),
        "range_analyzed": range_label,
        "logged_insights": logged_insights,
    }

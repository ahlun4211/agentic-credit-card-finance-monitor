---
name: analyze-historical-trends
description: >
  Use this skill when the agent needs to "fetch historical data",
  "analyse spending trends", "compare year-over-year balances",
  "retrieve prior year summaries", or "detect debt creep across months".
  Provides fetch_historical_data_impl — a deterministic Sheets + Drive
  reader that aggregates monthly credit card balances by year.
---

# Skill: Analyze Historical Trends

## Purpose
Pulls aggregated monthly credit card balance data from one or more
`Monthly_Finances_YYYY` Google Sheets spreadsheets stored inside the
agent's Drive folder. The agent calls this skill before generating any
Year-over-Year or Month-over-Month anomaly insights.

## Entry Point
`scripts/skill.py` → `fetch_historical_data_impl(sheets_service, drive_service, folder_id, years)`

## Returns
```python
{
  2025: {"January": [450.0, 320.0], "February": [510.0]},
  2026: {"January": [980.0]},
}
```
A dict keyed `year → month_name → list[float]` of balance values
read from column E (rows 3+) of each monthly tab.

## Behaviour Notes
- If no spreadsheet exists for a given year, that year maps to `{}`.
- Non-numeric or missing cells are silently skipped.
- HTTP errors on individual month tabs are swallowed (tab may not exist yet).
- HTTP errors on the Drive search surface as `{}` for that year.

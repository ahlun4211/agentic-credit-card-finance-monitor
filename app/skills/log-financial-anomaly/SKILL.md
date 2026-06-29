---
name: log-financial-anomaly
description: >
  Use this skill when the agent needs to "log an insight", "record an anomaly",
  "write a spending spike", "flag debt creep", "note a missing statement",
  or "append an observation to the Insights_Log tab". Provides
  log_insight_to_sheet_impl — a deduplication-safe Sheets writer that
  prevents the same anomaly from being logged repeatedly across agent runs.
---

# Skill: Log Financial Anomaly

## Purpose
Appends a categorised insight row to the `Insights_Log` tab of the active
spreadsheet. Before writing, a deduplication check reads the existing
`(category, observation)` pairs and silently skips rows that are already
present, preventing duplicate anomaly entries across successive agent runs.

## Entry Point
`scripts/skill.py` → `log_insight_to_sheet_impl(sheets_service, spreadsheet_id, tab_name, category, observation, severity)`

## Returns
```python
{"status": "logged",    "timestamp": "2026-06-26T18:00:00"}  # new row written
{"status": "duplicate", "category": "...", "observation": "..."}  # already exists
{"status": "error",     "detail": "..."}   # HTTP error during append
```

## Behaviour Notes
- Dedup is whitespace-insensitive (`.strip()` applied to both sides).
- If the dedup read itself fails (HTTP error), the function fails-open
- and proceeds with the append — a duplicate is preferable to a lost insight.
- Severity should be one of: `"High"`, `"Medium"`, `"Low"`.

## Helper
`_get_existing_insights(sheets_service, spreadsheet_id, tab_name)` — reads
columns B and C (category + observation) from row 2 downwards and returns
a `set[tuple[str, str]]`. Used internally by `log_insight_to_sheet_impl`.

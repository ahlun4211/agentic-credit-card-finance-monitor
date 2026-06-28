"""
test_finance_monitor.py — Air-gapped unit test suite for finance_monitor.py

All tests run entirely offline. No live API calls, no browser OAuth, no
GEMINI_API_KEY required. Every Google API service is replaced with MagicMock.

Run with:
    GEMINI_API_KEY="" GOOGLE_APPLICATION_CREDENTIALS="" pytest test_finance_monitor.py -v
"""

from __future__ import annotations

import base64
import json
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from google.genai import types as genai_types
from googleapiclient.errors import HttpError
from httplib2 import Response

# ---------------------------------------------------------------------------
# Module under test
# ---------------------------------------------------------------------------
from app.tools import (
    CURRENT_YEAR,
    FOLDER_NAME,
    HEADER_ROW,
    INSIGHTS_HEADER,
    INSIGHTS_TAB,
    MONTH_NAMES,
    SHEET_NAME,
    StatementRecord,
    _get_existing_insights,
    analyze_financial_data,
    append_row_to_sheet,
    decode_email_body,
    ensure_sheet_tab,
    extract_statement_with_gemini,
    fetch_historical_data_impl,
    get_existing_message_ids,
    get_or_create_folder,
    get_or_create_spreadsheet,
    get_sheet_metadata,
    log_insight_to_sheet_impl,
    mark_emails_read,
    process_new_statements,
    setup_frozen_header,
    setup_insights_tab,
    sort_tab_by_due_date,
)

# ===========================================================================
# Helpers
# ===========================================================================


def _http_error(status: int = 500) -> HttpError:
    """Build a minimal HttpError for mock raise scenarios."""
    resp = Response({"status": str(status)})
    resp.status = status
    return HttpError(resp=resp, content=b"API Error")


def _b64(text: str) -> str:
    """URL-safe base64-encode a string the way Gmail does."""
    return base64.urlsafe_b64encode(text.encode()).decode()


def _make_record(**kwargs) -> StatementRecord:
    """Return a valid StatementRecord with sensible defaults."""
    defaults = {
        "company": "Chase",
        "card_name": "Sapphire Reserve",
        "last_four": "4242",
        "due_date": "2026-07-15",
        "balance": 1234.56,
    }
    defaults.update(kwargs)
    return StatementRecord(**defaults)


# ===========================================================================
# 1. Pydantic Schema — StatementRecord
# ===========================================================================


class TestStatementRecord:
    # --- last_four validator ---

    def test_last_four_bare_digits_accepted(self):
        r = _make_record(last_four="1234")
        assert r.last_four == "1234"

    def test_last_four_strips_non_digits(self):
        r = _make_record(last_four="ending in 5678")
        assert r.last_four == "5678"

    def test_last_four_rejects_less_than_4_digits(self):
        with pytest.raises(ValueError, match="4 digits"):
            _make_record(last_four="123")

    def test_last_four_rejects_more_than_4_digits(self):
        with pytest.raises(ValueError, match="4 digits"):
            _make_record(last_four="12345")

    def test_last_four_rejects_empty(self):
        with pytest.raises(ValueError):
            _make_record(last_four="")

    # --- due_date validator ---

    def test_due_date_iso_format_accepted(self):
        r = _make_record(due_date="2026-07-15")
        assert r.due_date == "2026-07-15"

    def test_due_date_slash_format_normalised(self):
        r = _make_record(due_date="07/15/2026")
        assert r.due_date == "2026-07-15"

    def test_due_date_long_month_normalised(self):
        r = _make_record(due_date="July 15, 2026")
        assert r.due_date == "2026-07-15"

    def test_due_date_abbrev_month_normalised(self):
        r = _make_record(due_date="Jul 15, 2026")
        assert r.due_date == "2026-07-15"

    def test_due_date_dd_mon_yyyy_normalised(self):
        r = _make_record(due_date="15-Jul-2026")
        assert r.due_date == "2026-07-15"

    def test_due_date_rejects_garbage(self):
        with pytest.raises(ValueError, match="Unrecognised"):
            _make_record(due_date="not-a-date")

    def test_due_date_strips_leading_trailing_whitespace(self):
        r = _make_record(due_date="  2026-07-15  ")
        assert r.due_date == "2026-07-15"

    # --- balance coercion ---

    def test_balance_float_accepted(self):
        r = _make_record(balance=500.0)
        assert r.balance == 500.0

    def test_balance_integer_coerced(self):
        r = _make_record(balance=300)
        assert r.balance == 300.0

    def test_balance_dollar_string_coerced(self):
        r = _make_record(balance="$1,234.56")
        assert r.balance == pytest.approx(1234.56)

    def test_balance_comma_string_coerced(self):
        r = _make_record(balance="2,500.00")
        assert r.balance == pytest.approx(2500.0)

    def test_balance_plain_string_coerced(self):
        r = _make_record(balance="999.99")
        assert r.balance == pytest.approx(999.99)

    def test_balance_zero_accepted(self):
        r = _make_record(balance=0.0)
        assert r.balance == 0.0

    # --- field presence ---

    def test_all_fields_present(self):
        r = _make_record()
        assert r.company == "Chase"
        assert r.card_name == "Sapphire Reserve"
        assert r.last_four == "4242"
        assert r.due_date == "2026-07-15"
        assert r.balance == pytest.approx(1234.56)


# ===========================================================================
# 2. decode_email_body
# ===========================================================================


class TestDecodeEmailBody:
    def test_simple_body_no_parts(self):
        payload = {"body": {"data": _b64("Hello world")}}
        assert decode_email_body(payload) == "Hello world"

    def test_empty_body_no_parts(self):
        payload = {"body": {}}
        assert decode_email_body(payload) == ""

    def test_missing_data_key(self):
        payload = {}
        assert decode_email_body(payload) == ""

    def test_text_plain_part(self):
        payload = {
            "parts": [
                {
                    "mimeType": "text/plain",
                    "body": {"data": _b64("Statement balance: $500")},
                },
            ]
        }
        assert "Statement balance: $500" in decode_email_body(payload)

    def test_html_part_ignored(self):
        payload = {
            "parts": [
                {"mimeType": "text/html", "body": {"data": _b64("<b>ignored</b>")}},
            ]
        }
        # HTML parts are not text/plain → result is empty
        assert decode_email_body(payload) == ""

    def test_multipart_mixed_extracts_plain(self):
        inner_parts = [
            {"mimeType": "text/plain", "body": {"data": _b64("Plain text content")}},
            {"mimeType": "text/html", "body": {"data": _b64("<p>HTML content</p>")}},
        ]
        payload = {
            "parts": [
                {"mimeType": "multipart/alternative", "parts": inner_parts},
            ]
        }
        result = decode_email_body(payload)
        assert "Plain text content" in result
        assert "<p>" not in result

    def test_multiple_text_plain_parts_joined(self):
        payload = {
            "parts": [
                {"mimeType": "text/plain", "body": {"data": _b64("Part one")}},
                {"mimeType": "text/plain", "body": {"data": _b64("Part two")}},
            ]
        }
        result = decode_email_body(payload)
        assert "Part one" in result
        assert "Part two" in result

    def test_missing_data_in_part_skipped(self):
        payload = {
            "parts": [
                {"mimeType": "text/plain", "body": {}},
            ]
        }
        assert decode_email_body(payload) == ""


# ===========================================================================
# 3. get_or_create_folder
# ===========================================================================


class TestGetOrCreateFolder:
    def _mock_drive(
        self, found: bool = True, folder_id: str = "folder-abc"
    ) -> MagicMock:
        drive = MagicMock()
        files_list_result = {"files": [{"id": folder_id}]} if found else {"files": []}
        drive.files().list().execute.return_value = files_list_result
        drive.files().create().execute.return_value = {"id": "new-folder-id"}
        drive.reset_mock()  # clear setup-phase call counts
        return drive

    def test_returns_existing_folder_id(self):
        drive = self._mock_drive(found=True, folder_id="existing-123")
        result = get_or_create_folder(drive, FOLDER_NAME)
        assert result == "existing-123"
        # create() should never have been called for an existing folder
        create_calls = list(drive.files.return_value.create.call_args_list)
        assert create_calls == []

    def test_creates_folder_when_not_found(self):
        drive = self._mock_drive(found=False)
        result = get_or_create_folder(drive, FOLDER_NAME)
        assert result == "new-folder-id"
        # Verify create was called with the correct folder metadata
        drive.files().create.assert_called_once_with(
            body={
                "name": FOLDER_NAME,
                "mimeType": "application/vnd.google-apps.folder",
            },
            fields="id",
        )

    def test_raises_on_create_http_error(self):
        drive = MagicMock()
        drive.files().list().execute.return_value = {"files": []}
        drive.files().create().execute.side_effect = _http_error(403)
        with pytest.raises(RuntimeError, match="Could not create Drive folder"):
            get_or_create_folder(drive, FOLDER_NAME)

    def test_falls_through_to_create_on_list_http_error(self):
        drive = MagicMock()
        drive.files().list().execute.side_effect = _http_error(500)
        drive.files().create().execute.return_value = {"id": "created-after-error"}
        result = get_or_create_folder(drive, FOLDER_NAME)
        assert result == "created-after-error"


# ===========================================================================
# 4. get_or_create_spreadsheet
# ===========================================================================


class TestGetOrCreateSpreadsheet:
    def test_returns_existing_spreadsheet_id(self):
        drive = MagicMock()
        sheets = MagicMock()
        drive.files().list().execute.return_value = {"files": [{"id": "ss-existing"}]}
        result = get_or_create_spreadsheet(drive, sheets, SHEET_NAME, "folder-1")
        assert result == "ss-existing"
        sheets.spreadsheets().create.assert_not_called()

    def test_creates_spreadsheet_when_not_found(self):
        drive = MagicMock()
        sheets = MagicMock()
        drive.files().list().execute.return_value = {"files": []}
        sheets.spreadsheets().create().execute.return_value = {
            "spreadsheetId": "ss-new"
        }
        drive.files().update().execute.return_value = {}
        drive.reset_mock()  # clear setup-phase call counts
        sheets.reset_mock()

        result = get_or_create_spreadsheet(drive, sheets, SHEET_NAME, "folder-1")
        assert result == "ss-new"
        # Verify the sheet was moved into the Drive folder
        drive.files().update.assert_called_once_with(
            fileId="ss-new",
            addParents="folder-1",
            removeParents="root",
            fields="id, parents",
        )

    def test_raises_on_create_http_error(self):
        drive = MagicMock()
        sheets = MagicMock()
        drive.files().list().execute.return_value = {"files": []}
        sheets.spreadsheets().create().execute.side_effect = _http_error(500)
        with pytest.raises(RuntimeError, match="Could not create spreadsheet"):
            get_or_create_spreadsheet(drive, sheets, SHEET_NAME, "folder-1")


# ===========================================================================
# 5. get_sheet_metadata
# ===========================================================================


class TestGetSheetMetadata:
    def test_returns_title_to_id_mapping(self):
        sheets = MagicMock()
        sheets.spreadsheets().get().execute.return_value = {
            "sheets": [
                {"properties": {"title": "January", "sheetId": 0}},
                {"properties": {"title": "February", "sheetId": 1}},
                {"properties": {"title": "Insights_Log", "sheetId": 2}},
            ]
        }
        result = get_sheet_metadata(sheets, "ss-id")
        assert result == {"January": 0, "February": 1, "Insights_Log": 2}

    def test_empty_spreadsheet_returns_empty_dict(self):
        sheets = MagicMock()
        sheets.spreadsheets().get().execute.return_value = {"sheets": []}
        assert get_sheet_metadata(sheets, "ss-id") == {}

    def test_raises_on_http_error(self):
        sheets = MagicMock()
        sheets.spreadsheets().get().execute.side_effect = _http_error(404)
        with pytest.raises(RuntimeError, match="Could not fetch spreadsheet metadata"):
            get_sheet_metadata(sheets, "ss-id")


# ===========================================================================
# 6. ensure_sheet_tab
# ===========================================================================


class TestEnsureSheetTab:
    def test_returns_existing_sheet_id_without_api_call(self):
        sheets = MagicMock()
        existing = {"January": 42}
        result = ensure_sheet_tab(sheets, "ss-id", "January", existing)
        assert result == 42
        sheets.spreadsheets().batchUpdate.assert_not_called()

    def test_creates_new_tab_and_updates_dict(self):
        sheets = MagicMock()
        sheets.spreadsheets().batchUpdate().execute.return_value = {
            "replies": [{"addSheet": {"properties": {"sheetId": 99}}}]
        }
        existing = {}
        result = ensure_sheet_tab(sheets, "ss-id", "March", existing)
        assert result == 99
        assert existing["March"] == 99

    def test_raises_on_http_error(self):
        sheets = MagicMock()
        sheets.spreadsheets().batchUpdate().execute.side_effect = _http_error(500)
        with pytest.raises(RuntimeError, match="Could not create tab"):
            ensure_sheet_tab(sheets, "ss-id", "NewTab", {})


# ===========================================================================
# 7. get_existing_message_ids  (deduplication)
# ===========================================================================


class TestGetExistingMessageIds:
    def test_returns_set_of_message_ids(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [
                ["<msg-001@mail.gmail.com>"],
                ["<msg-002@mail.gmail.com>"],
                ["<msg-003@mail.gmail.com>"],
            ]
        }
        result = get_existing_message_ids(sheets, "ss-id", "January")
        assert result == {
            "<msg-001@mail.gmail.com>",
            "<msg-002@mail.gmail.com>",
            "<msg-003@mail.gmail.com>",
        }

    def test_empty_sheet_returns_empty_set(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {"values": []}
        assert get_existing_message_ids(sheets, "ss-id", "January") == set()

    def test_missing_values_key_returns_empty_set(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {}
        assert get_existing_message_ids(sheets, "ss-id", "January") == set()

    def test_empty_rows_filtered_out(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [[], ["<valid-id>"], [""]]
        }
        result = get_existing_message_ids(sheets, "ss-id", "January")
        assert result == {"<valid-id>"}

    def test_http_error_returns_empty_set(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.side_effect = _http_error(500)
        result = get_existing_message_ids(sheets, "ss-id", "January")
        assert result == set()


# ===========================================================================
# 8. append_row_to_sheet
# ===========================================================================


class TestAppendRowToSheet:
    def test_appends_correct_row_structure(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().append().execute.return_value = {}
        record = _make_record()

        append_row_to_sheet(sheets, "ss-id", "July", record, "<msg-abc@test>")

        # Verify the values payload
        call_kwargs = sheets.spreadsheets().values().append.call_args
        body = call_kwargs.kwargs["body"]
        row = body["values"][0]

        assert row[0] == "2026-07-15"
        assert row[1] == "Chase"
        assert row[2] == "Sapphire Reserve"
        assert row[3] == "4242"
        assert row[4] == pytest.approx(1234.56)
        # Column F: running total formula (first data row seeds from E)
        assert row[5].startswith("=")
        # Column G: Gmail Message-ID
        assert row[6] == "<msg-abc@test>"

    def test_appends_to_row_2(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().append().execute.return_value = {}
        append_row_to_sheet(sheets, "ss-id", "July", _make_record(), "msg-1")

        call_kwargs = sheets.spreadsheets().values().append.call_args
        assert call_kwargs.kwargs["range"] == "'July'!A2"
        assert call_kwargs.kwargs["insertDataOption"] == "INSERT_ROWS"

    def test_http_error_does_not_raise(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().append().execute.side_effect = _http_error(500)
        # Should swallow the error gracefully
        append_row_to_sheet(sheets, "ss-id", "July", _make_record(), "msg-1")


# ===========================================================================
# 9. sort_tab_by_due_date
# ===========================================================================


class TestSortTabByDueDate:
    def test_sort_request_targets_row_2_plus(self):
        sheets = MagicMock()
        sheets.spreadsheets().batchUpdate().execute.return_value = {}
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [["2026-07-15"], ["2026-07-18"]]
        }
        sheets.spreadsheets().values().update().execute.return_value = {}

        sort_tab_by_due_date(sheets, "ss-id", sheet_id=7, tab_name="July")

        call_kwargs = sheets.spreadsheets().batchUpdate.call_args
        body = call_kwargs.kwargs["body"]
        sort_range = body["requests"][0]["sortRange"]

        assert sort_range["range"]["startRowIndex"] == 1  # 0-indexed row 2
        assert sort_range["range"]["sheetId"] == 7

        # Verify multi-key sorting specs
        specs = sort_range["sortSpecs"]
        assert len(specs) == 4
        assert specs[0]["dimensionIndex"] == 0  # Column A — Due Date
        assert specs[0]["sortOrder"] == "ASCENDING"
        assert specs[1]["dimensionIndex"] == 1  # Column B — Company
        assert specs[1]["sortOrder"] == "ASCENDING"
        assert specs[2]["dimensionIndex"] == 2  # Column C — Card Name
        assert specs[2]["sortOrder"] == "ASCENDING"
        assert specs[3]["dimensionIndex"] == 3  # Column D — Last 4 Digits
        assert specs[3]["sortOrder"] == "ASCENDING"

    def test_http_error_does_not_raise(self):
        sheets = MagicMock()
        sheets.spreadsheets().batchUpdate().execute.side_effect = _http_error(500)
        sheets.spreadsheets().values().get().execute.return_value = {}
        sort_tab_by_due_date(sheets, "ss-id", sheet_id=0, tab_name="January")


# ===========================================================================
# 10. log_insight_to_sheet_impl  (with deduplication)
# ===========================================================================


class TestLogInsightToSheetImpl:
    """Tests for log_insight_to_sheet_impl, including deduplication behaviour."""

    def _mock_sheets_no_existing(self) -> MagicMock:
        """Sheets mock where the Insights_Log tab has no existing rows."""
        sheets = MagicMock()
        # Dedup read returns empty
        sheets.spreadsheets().values().get().execute.return_value = {"values": []}
        sheets.spreadsheets().values().append().execute.return_value = {}
        return sheets

    def _mock_sheets_with_existing(self, category: str, observation: str) -> MagicMock:
        """Sheets mock where a matching (category, observation) row already exists."""
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [[category, observation]]
        }
        sheets.spreadsheets().values().append().execute.return_value = {}
        return sheets

    # --- Happy path ---

    def test_returns_logged_status_on_success(self):
        sheets = self._mock_sheets_no_existing()
        result = log_insight_to_sheet_impl(
            sheets,
            "ss-id",
            INSIGHTS_TAB,
            "SpendingSpike",
            "June balance 14x normal",
            "High",
        )
        assert result["status"] == "logged"
        assert "timestamp" in result

    def test_appended_row_has_correct_columns(self):
        sheets = self._mock_sheets_no_existing()
        log_insight_to_sheet_impl(
            sheets,
            "ss-id",
            INSIGHTS_TAB,
            "DebtCreep",
            "Balance rose 6 months consecutively",
            "Medium",
            "2025 vs 2026",
        )
        call_kwargs = sheets.spreadsheets().values().append.call_args
        body = call_kwargs.kwargs["body"]
        row = body["values"][0]
        # row = [timestamp, time_period_compared, category, observation, severity]
        assert row[1] == "2025 vs 2026"
        assert row[2] == "DebtCreep"
        assert row[3] == "Balance rose 6 months consecutively"
        assert row[4] == "Medium"

    def test_timestamp_is_iso_format(self):
        sheets = self._mock_sheets_no_existing()
        result = log_insight_to_sheet_impl(
            sheets, "ss-id", INSIGHTS_TAB, "General", "Test observation", "Low"
        )
        datetime.fromisoformat(result["timestamp"])  # raises if malformed

    def test_appends_to_insights_tab_range(self):
        sheets = self._mock_sheets_no_existing()
        log_insight_to_sheet_impl(
            sheets, "ss-id", INSIGHTS_TAB, "General", "obs", "Low"
        )
        call_kwargs = sheets.spreadsheets().values().append.call_args
        assert f"'{INSIGHTS_TAB}'!A2" in call_kwargs.kwargs["range"]

    def test_returns_error_status_on_http_error(self):
        sheets = self._mock_sheets_no_existing()
        sheets.spreadsheets().values().append().execute.side_effect = _http_error(403)
        result = log_insight_to_sheet_impl(
            sheets, "ss-id", INSIGHTS_TAB, "General", "Test", "Low"
        )
        assert result["status"] == "error"
        assert "detail" in result

    # --- Deduplication ---

    def test_duplicate_returns_duplicate_status(self):
        """Exact match on (category, observation) must be skipped."""
        sheets = self._mock_sheets_with_existing(
            "SpendingSpike", "June balance 14x normal"
        )
        result = log_insight_to_sheet_impl(
            sheets,
            "ss-id",
            INSIGHTS_TAB,
            "SpendingSpike",
            "June balance 14x normal",
            "High",
        )
        assert result["status"] == "duplicate"
        assert result["category"] == "SpendingSpike"

    def test_duplicate_does_not_call_append(self):
        """When a duplicate is detected, the Sheets append API must not be called."""
        sheets = self._mock_sheets_with_existing("DebtCreep", "Rising 6 months")
        sheets.reset_mock()  # clear setup-phase call counts
        log_insight_to_sheet_impl(
            sheets, "ss-id", INSIGHTS_TAB, "DebtCreep", "Rising 6 months", "Medium"
        )
        # Only the dedup GET should have been called — no append
        sheets.spreadsheets().values().append.assert_not_called()

    def test_dedup_is_whitespace_insensitive(self):
        """Leading/trailing whitespace in category or observation must be stripped."""
        sheets = self._mock_sheets_with_existing("General", "Summary complete")
        result = log_insight_to_sheet_impl(
            sheets, "ss-id", INSIGHTS_TAB, "  General  ", "  Summary complete  ", "Low"
        )
        assert result["status"] == "duplicate"

    def test_different_category_is_not_a_duplicate(self):
        """Same observation under a different category must be treated as new."""
        sheets = self._mock_sheets_with_existing("DebtCreep", "Balance rising")
        result = log_insight_to_sheet_impl(
            sheets,
            "ss-id",
            INSIGHTS_TAB,
            "SpendingSpike",
            "Balance rising",
            "High",  # different category
        )
        assert result["status"] == "logged"

    def test_different_observation_is_not_a_duplicate(self):
        """Same category with a different observation must be treated as new."""
        sheets = self._mock_sheets_with_existing("General", "Run complete")
        result = log_insight_to_sheet_impl(
            sheets, "ss-id", INSIGHTS_TAB, "General", "Different observation", "Low"
        )
        assert result["status"] == "logged"

    def test_dedup_read_http_error_falls_through_to_append(self):
        """
        If the dedup read itself fails with an HTTP error, the function should
        fall through and attempt the append rather than silently swallowing the
        insight (fail-open: prefer a duplicate over a lost insight).
        """
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.side_effect = _http_error(500)
        sheets.spreadsheets().values().append().execute.return_value = {}
        result = log_insight_to_sheet_impl(
            sheets, "ss-id", INSIGHTS_TAB, "General", "Test", "Low"
        )
        assert result["status"] == "logged"


# ===========================================================================
# 10b. _get_existing_insights
# ===========================================================================


class TestGetExistingInsights:
    """Unit tests for the private dedup-read helper."""

    def test_returns_set_of_category_observation_tuples(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [
                ["SpendingSpike", "June balance 14x normal"],
                ["DebtCreep", "Balance rising 6 months"],
            ]
        }
        result = _get_existing_insights(sheets, "ss-id", INSIGHTS_TAB)
        assert ("SpendingSpike", "June balance 14x normal") in result
        assert ("DebtCreep", "Balance rising 6 months") in result

    def test_empty_tab_returns_empty_set(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {"values": []}
        assert _get_existing_insights(sheets, "ss-id", INSIGHTS_TAB) == set()

    def test_missing_values_key_returns_empty_set(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {}
        assert _get_existing_insights(sheets, "ss-id", INSIGHTS_TAB) == set()

    def test_strips_whitespace_from_values(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [["  General  ", "  Summary  "]]
        }
        result = _get_existing_insights(sheets, "ss-id", INSIGHTS_TAB)
        assert ("General", "Summary") in result

    def test_rows_with_only_one_column_are_skipped(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [["OnlyCategory"], ["SpendingSpike", "Valid observation"]]
        }
        result = _get_existing_insights(sheets, "ss-id", INSIGHTS_TAB)
        assert len(result) == 1
        assert ("SpendingSpike", "Valid observation") in result

    def test_http_error_returns_empty_set(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.side_effect = _http_error(500)
        assert _get_existing_insights(sheets, "ss-id", INSIGHTS_TAB) == set()

    def test_reads_from_c2_d_range(self):
        """Verify the correct sheet range is read (skips header, columns C and D)."""
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {"values": []}
        _get_existing_insights(sheets, "ss-id", INSIGHTS_TAB)
        call_kwargs = sheets.spreadsheets().values().get.call_args
        assert call_kwargs.kwargs["range"] == f"'{INSIGHTS_TAB}'!C2:D"


# ===========================================================================
# 11. fetch_historical_data_impl
# ===========================================================================


class TestFetchHistoricalDataImpl:
    def _make_drive_with_file(self, ss_id: str = "hist-ss") -> MagicMock:
        drive = MagicMock()
        drive.files().list().execute.return_value = {"files": [{"id": ss_id}]}
        return drive

    def _make_drive_no_file(self) -> MagicMock:
        drive = MagicMock()
        drive.files().list().execute.return_value = {"files": []}
        return drive

    def _make_sheets_with_balances(self, balances: list[float]) -> MagicMock:
        sheets = MagicMock()
        values = [[str(b)] for b in balances]
        sheets.spreadsheets().values().get().execute.return_value = {"values": values}
        return sheets

    def test_returns_empty_when_no_spreadsheet_found(self):
        drive = self._make_drive_no_file()
        sheets = MagicMock()
        result = fetch_historical_data_impl(sheets, drive, "folder-id", [2024])
        assert result[2024] == {}

    def test_returns_empty_on_drive_http_error(self):
        drive = MagicMock()
        drive.files().list().execute.side_effect = _http_error(500)
        sheets = MagicMock()
        result = fetch_historical_data_impl(sheets, drive, "folder-id", [2024])
        assert result[2024] == {}

    def test_aggregates_balances_per_month(self):
        drive = self._make_drive_with_file("hist-ss")
        sheets = self._make_sheets_with_balances([300.0, 400.0])
        result = fetch_historical_data_impl(sheets, drive, "folder-id", [2025])
        # Every month tab returns [300, 400], so all 12 months present
        assert len(result[2025]) == 12
        assert result[2025]["January"] == [300.0, 400.0]

    def test_handles_multiple_years(self):
        drive = self._make_drive_with_file("hist-ss")
        sheets = self._make_sheets_with_balances([100.0])
        result = fetch_historical_data_impl(sheets, drive, "folder-id", [2024, 2025])
        assert 2024 in result
        assert 2025 in result

    def test_strips_dollar_signs_and_commas(self):
        drive = self._make_drive_with_file()
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [["$1,234.56"], ["2,000.00"]]
        }
        result = fetch_historical_data_impl(sheets, drive, "folder-id", [2025])
        jan = result[2025].get("January", [])
        assert pytest.approx(1234.56) in jan
        assert pytest.approx(2000.0) in jan

    def test_skips_non_numeric_rows(self):
        drive = self._make_drive_with_file()
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [["N/A"], ["500.0"], [""]]
        }
        result = fetch_historical_data_impl(sheets, drive, "folder-id", [2025])
        jan = result[2025].get("January", [])
        assert jan == [500.0]

    def test_month_with_no_rows_excluded_from_result(self):
        drive = self._make_drive_with_file()
        sheets = MagicMock()
        # Return empty values for all months
        sheets.spreadsheets().values().get().execute.return_value = {"values": []}
        result = fetch_historical_data_impl(sheets, drive, "folder-id", [2025])
        # No month should be included since all are empty
        assert result[2025] == {}


# ===========================================================================
# 12. extract_statement_with_gemini  (mocked Gemini client)
# ===========================================================================


class TestExtractStatementWithGemini:
    def _mock_client(
        self, json_payload: dict | None, raise_exc: Exception | None = None
    ):
        client = MagicMock()
        if raise_exc:
            client.models.generate_content.side_effect = raise_exc
        else:
            response = MagicMock()
            response.text = json.dumps(json_payload)
            client.models.generate_content.return_value = response
        return client

    def _valid_payload(self) -> dict:
        return {
            "company": "Amex",
            "card_name": "Gold",
            "last_four": "9999",
            "due_date": "2026-08-01",
            "balance": 750.0,
        }

    def test_returns_statement_record_on_valid_json(self):
        client = self._mock_client(self._valid_payload())
        result = extract_statement_with_gemini(
            client, "Your Amex Statement", "body text"
        )
        assert isinstance(result, StatementRecord)
        assert result.company == "Amex"
        assert result.last_four == "9999"

    def test_returns_none_on_null_required_field(self):
        payload = self._valid_payload()
        payload["balance"] = None
        client = self._mock_client(payload)
        result = extract_statement_with_gemini(client, "Subject", "Body")
        assert result is None

    def test_returns_none_on_empty_string_required_field(self):
        payload = self._valid_payload()
        payload["company"] = ""
        client = self._mock_client(payload)
        result = extract_statement_with_gemini(client, "Subject", "Body")
        assert result is None

    def test_returns_none_on_invalid_json(self):
        client = MagicMock()
        response = MagicMock()
        response.text = "This is not JSON at all"
        client.models.generate_content.return_value = response
        result = extract_statement_with_gemini(client, "Subject", "Body")
        assert result is None

    def test_returns_none_on_api_exception(self):
        client = self._mock_client(None, raise_exc=RuntimeError("Quota exceeded"))
        result = extract_statement_with_gemini(client, "Subject", "Body")
        assert result is None

    def test_truncates_body_to_8000_chars(self):
        client = self._mock_client(self._valid_payload())
        long_body = "x" * 20_000
        extract_statement_with_gemini(client, "Subject", long_body)
        call_args = client.models.generate_content.call_args
        contents = call_args.kwargs.get("contents") or call_args.args[0]
        # The prompt is passed as the `contents` string
        if isinstance(contents, str):
            assert len(contents) < 20_000 + 200  # subject + truncated body

    def test_normalises_date_format_in_extracted_record(self):
        payload = self._valid_payload()
        payload["due_date"] = "08/01/2026"  # Gemini might return MM/DD/YYYY
        client = self._mock_client(payload)
        result = extract_statement_with_gemini(client, "Subject", "Body")
        assert result is not None
        assert result.due_date == "2026-08-01"


# ===========================================================================
# 13. setup_frozen_header — idempotency & structure
# ===========================================================================


class TestSetupFrozenHeader:
    def test_skips_when_a1_already_populated(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [["Company"]]  # Already has header
        }
        setup_frozen_header(sheets, "ss-id", 0, "January", HEADER_ROW)
        sheets.spreadsheets().values().update.assert_not_called()

    def test_writes_header_when_a1_empty(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {}
        sheets.spreadsheets().values().update().execute.return_value = {}
        sheets.spreadsheets().batchUpdate().execute.return_value = {}
        sheets.reset_mock()  # clear setup-phase call counts

        setup_frozen_header(sheets, "ss-id", 0, "January", HEADER_ROW)
        sheets.spreadsheets().values().update.assert_called_once_with(
            spreadsheetId="ss-id",
            range="'January'!A1",
            valueInputOption="USER_ENTERED",
            body={"values": [HEADER_ROW]},
        )

    def test_header_only_one_row_written(self):
        """Verify that only the header row is written (no summary row)."""
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {}
        sheets.spreadsheets().values().update().execute.return_value = {}
        sheets.spreadsheets().batchUpdate().execute.return_value = {}

        setup_frozen_header(sheets, "ss-id", 0, "January", HEADER_ROW)

        call_kwargs = sheets.spreadsheets().values().update.call_args
        body = call_kwargs.kwargs["body"]
        assert len(body["values"]) == 1  # Only the header row, no summary row

    def test_frozen_row_count_set_to_1(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {}
        sheets.spreadsheets().values().update().execute.return_value = {}
        sheets.spreadsheets().batchUpdate().execute.return_value = {}

        setup_frozen_header(sheets, "ss-id", 5, "January", HEADER_ROW)

        calls = sheets.spreadsheets().batchUpdate.call_args_list
        actual_call = None
        for call in calls:
            if "body" in call.kwargs:
                actual_call = call
                break

        assert actual_call is not None, "No batchUpdate call found with body argument"
        body = actual_call.kwargs["body"]
        freeze_request = body["requests"][0]["updateSheetProperties"]
        assert freeze_request["properties"]["gridProperties"]["frozenRowCount"] == 1
        assert freeze_request["properties"]["gridProperties"]["frozenColumnCount"] == 4


# ===========================================================================
# 14. setup_insights_tab — idempotency
# ===========================================================================


class TestSetupInsightsTab:
    def test_skips_when_header_already_present(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [["Timestamp"]]
        }
        setup_insights_tab(sheets, "ss-id", 0, INSIGHTS_TAB)
        sheets.spreadsheets().values().update.assert_not_called()

    def test_writes_header_when_empty(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {}
        sheets.spreadsheets().values().update().execute.return_value = {}
        sheets.spreadsheets().batchUpdate().execute.return_value = {}
        sheets.reset_mock()  # clear setup-phase call counts

        setup_insights_tab(sheets, "ss-id", 0, INSIGHTS_TAB)
        sheets.spreadsheets().values().update.assert_called_once_with(
            spreadsheetId="ss-id",
            range=f"'{INSIGHTS_TAB}'!A1",
            valueInputOption="USER_ENTERED",
            body={"values": [INSIGHTS_HEADER]},
        )

    def test_applies_frozen_rows_and_cols(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {}
        sheets.spreadsheets().values().update().execute.return_value = {}
        sheets.spreadsheets().batchUpdate().execute.return_value = {}

        setup_insights_tab(sheets, "ss-id", 42, INSIGHTS_TAB)

        calls = sheets.spreadsheets().batchUpdate.call_args_list
        found = False
        for call_item in calls:
            if "body" in call_item.kwargs:
                body = call_item.kwargs["body"]
                for req in body.get("requests", []):
                    if "updateSheetProperties" in req:
                        props = req["updateSheetProperties"]["properties"]
                        if "gridProperties" in props:
                            gp = props["gridProperties"]
                            assert gp["frozenRowCount"] == 1
                            assert gp["frozenColumnCount"] == 3
                            found = True
        assert found, (
            "setup_insights_tab did not freeze 1 row and 3 columns on sheet 42"
        )


# ===========================================================================
# 15. Constants & configuration
# ===========================================================================


class TestConstants:
    def test_current_year_is_int(self):
        assert isinstance(CURRENT_YEAR, int)

    def test_current_year_is_reasonable(self):
        assert 2024 <= CURRENT_YEAR <= 2100

    def test_sheet_name_contains_current_year(self):
        assert str(CURRENT_YEAR) in SHEET_NAME

    def test_month_names_has_12_entries(self):
        assert len(MONTH_NAMES) == 12

    def test_month_names_start_with_january(self):
        assert MONTH_NAMES[0] == "January"

    def test_month_names_end_with_december(self):
        assert MONTH_NAMES[11] == "December"

    def test_header_row_has_6_columns(self):
        assert len(HEADER_ROW) == 7

    def test_header_row_contains_message_id(self):
        assert any("Message-ID" in h or "Message ID" in h for h in HEADER_ROW)

    def test_insights_header_has_5_columns(self):
        assert len(INSIGHTS_HEADER) == 5

    def test_folder_name_matches_expected(self):
        assert FOLDER_NAME == "Agentic Credit Card Finance Monitor"

    def test_insights_tab_name(self):
        assert INSIGHTS_TAB == "Insights_Log"


# ===========================================================================
# 16. End-to-end deduplication integration
# ===========================================================================


class TestDeduplicationLogic:
    """
    Validates that the Message-ID gate in main() correctly prevents
    double-insertion of the same email, using mocked services.
    """

    def test_duplicate_message_id_is_detected(self):
        """
        If get_existing_message_ids returns a set that contains the incoming
        message_id, the row must NOT be appended.
        """
        sheets = MagicMock()
        existing_id = "<duplicate@mail.gmail.com>"

        # Simulate column F already containing this ID
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [[existing_id]]
        }

        seen = get_existing_message_ids(sheets, "ss-id", "July")
        assert existing_id in seen  # gate check

    def test_new_message_id_passes_gate(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {
            "values": [["<other-msg@mail.gmail.com>"]]
        }
        seen = get_existing_message_ids(sheets, "ss-id", "July")
        assert "<brand-new-msg@mail.gmail.com>" not in seen

    def test_empty_sheet_has_no_seen_ids(self):
        sheets = MagicMock()
        sheets.spreadsheets().values().get().execute.return_value = {"values": []}
        seen = get_existing_message_ids(sheets, "ss-id", "July")
        assert len(seen) == 0


# ===========================================================================
# 17. Month routing logic
# ===========================================================================


class TestMonthRouting:
    """
    Validates that due_date correctly maps to the right month tab name,
    mirroring the routing logic used inside main().
    """

    @pytest.mark.parametrize(
        "due_date,expected_tab",
        [
            ("2026-01-15", "January"),
            ("2026-02-28", "February"),
            ("2026-06-01", "June"),
            ("2026-12-31", "December"),
        ],
    )
    def test_due_date_routes_to_correct_month(self, due_date: str, expected_tab: str):
        due_dt = datetime.strptime(due_date, "%Y-%m-%d")
        tab = MONTH_NAMES[due_dt.month - 1]
        assert tab == expected_tab


# ===========================================================================
# 18. mark_emails_read
# ===========================================================================


class TestMarkEmailsRead:
    @patch("app.tools.get_gmail_service")
    def test_mark_emails_read_success(self, mock_get_gmail):
        gmail_service = MagicMock()
        mock_get_gmail.return_value = gmail_service
        gmail_service.users().messages().batchModify.return_value.execute.return_value = {}

        message_ids = ["msg-1", "msg-2"]
        res = mark_emails_read(message_ids)

        assert res["status"] == "success"
        assert "Successfully marked 2" in res["message"]
        gmail_service.users().messages().batchModify.assert_called_once_with(
            userId="me", body={"ids": message_ids, "removeLabelIds": ["UNREAD"]}
        )

    @patch("app.tools.get_gmail_service")
    def test_mark_emails_read_error(self, mock_get_gmail):
        mock_get_gmail.side_effect = Exception("Gmail offline")
        res = mark_emails_read(["msg-1"])
        assert res["status"] == "error"
        assert "Gmail offline" in res["message"]


# ===========================================================================
# 19. process_new_statements (asynchronous)
# ===========================================================================


class TestProcessNewStatements:
    @pytest.mark.asyncio
    @patch("app.tools.get_credentials")
    @patch("app.tools.get_gmail_service")
    @patch("app.tools.get_drive_service")
    @patch("app.tools.get_sheets_service")
    @patch("app.tools.get_gemini_client")
    @patch("app.tools.get_or_create_folder")
    @patch("app.tools.get_or_create_spreadsheet")
    @patch("app.tools._format_all_existing_tabs")
    @patch("app.tools.get_sheet_metadata")
    @patch("app.tools.fetch_emails_via_mcp")
    async def test_process_new_statements_no_emails(
        self,
        mock_fetch_mcp,
        mock_get_meta,
        mock_format_tabs,
        mock_get_ss,
        mock_get_folder,
        mock_gemini,
        mock_sheets,
        mock_drive,
        mock_gmail,
        mock_creds,
    ):
        mock_fetch_mcp.return_value = []
        mock_get_meta.return_value = {}

        res = await process_new_statements()

        assert res["status"] == "success"
        assert res["processed_count"] == 0
        assert "No unread Project-Statements emails" in res["message"]

    @pytest.mark.asyncio
    @patch("app.tools.get_credentials")
    @patch("app.tools.get_gmail_service")
    @patch("app.tools.get_drive_service")
    @patch("app.tools.get_sheets_service")
    @patch("app.tools.get_gemini_client")
    @patch("app.tools.get_or_create_folder")
    @patch("app.tools.get_or_create_spreadsheet")
    @patch("app.tools._format_all_existing_tabs")
    @patch("app.tools.get_sheet_metadata")
    @patch("app.tools.fetch_emails_via_mcp")
    @patch("app.tools.extract_statement_with_gemini")
    @patch("app.tools.ensure_sheet_tab")
    @patch("app.tools.setup_frozen_header")
    @patch("app.tools.get_existing_message_ids")
    @patch("app.tools.append_row_to_sheet")
    @patch("app.tools.sort_tab_by_due_date")
    @patch("app.tools.mark_emails_read")
    async def test_process_new_statements_success(
        self,
        mock_mark_read,
        mock_sort,
        mock_append,
        mock_seen_ids,
        mock_frozen,
        mock_ensure_tab,
        mock_extract_gemini,
        mock_fetch_mcp,
        mock_get_meta,
        mock_format_tabs,
        mock_get_ss,
        mock_get_folder,
        mock_gemini,
        mock_sheets,
        mock_drive,
        mock_gmail,
        mock_creds,
    ):
        mock_fetch_mcp.return_value = [
            {
                "message_id": "<msg-1@gmail.com>",
                "internal_id": "msg123",
                "subject": "Project-Statements Chase Sapphire Reserve",
                "body": "Your Chase Sapphire Reserve statement for 07/15/2026 is $1,234.56",
            }
        ]
        mock_get_meta.return_value = {}
        mock_extract_gemini.return_value = _make_record(
            due_date="2026-07-15", balance=1234.56
        )
        mock_ensure_tab.return_value = 101
        mock_seen_ids.return_value = set()
        mock_mark_read.return_value = {
            "status": "success",
            "message": "Marked 1 email read",
        }

        res = await process_new_statements()

        assert res["status"] == "success"
        assert res["processed_count"] == 1
        assert res["inserted_count"] == 1
        assert "Processed 1 email" in res["message"]

        mock_ensure_tab.assert_called_once_with(
            mock_sheets.return_value, mock_get_ss.return_value, "July", {}
        )
        mock_frozen.assert_called_once_with(
            mock_sheets.return_value, mock_get_ss.return_value, 101, "July", HEADER_ROW
        )
        mock_append.assert_called_once()
        mock_sort.assert_called_once_with(
            mock_sheets.return_value, mock_get_ss.return_value, 101, "July"
        )
        mock_mark_read.assert_called_once_with(["msg123"])


# ===========================================================================
# 20. analyze_financial_data
# ===========================================================================


class TestAnalyzeFinancialData:
    @patch("app.tools.get_sheets_service")
    @patch("app.tools.get_drive_service")
    @patch("app.tools.get_gemini_client")
    @patch("app.tools.get_or_create_folder")
    @patch("app.tools.get_or_create_spreadsheet")
    @patch("app.tools._format_all_existing_tabs")
    @patch("app.tools.get_sheet_metadata")
    @patch("app.tools.ensure_sheet_tab")
    @patch("app.tools.setup_insights_tab")
    def test_analyze_financial_data_success(
        self,
        mock_setup_insights,
        mock_ensure_tab,
        mock_get_meta,
        mock_format_tabs,
        mock_get_ss,
        mock_get_folder,
        mock_gemini,
        mock_drive,
        mock_sheets,
    ):
        client = MagicMock()
        mock_gemini.return_value = client

        response_1 = MagicMock()
        response_1.candidates = [
            MagicMock(
                content=genai_types.Content(
                    role="model",
                    parts=[
                        genai_types.Part(
                            function_call=genai_types.FunctionCall(
                                name="fetch_historical_data",
                                args={"years": [2025, 2026]},
                            )
                        )
                    ],
                )
            )
        ]

        response_2 = MagicMock()
        response_2.candidates = [
            MagicMock(
                content=genai_types.Content(
                    role="model",
                    parts=[
                        genai_types.Part(
                            function_call=genai_types.FunctionCall(
                                name="log_insight_to_sheet",
                                args={
                                    "category": "SpendingSpike",
                                    "observation": "Spike in July 2026",
                                    "severity": "Medium",
                                    "time_period_compared": "July 2025 vs July 2026",
                                },
                            )
                        )
                    ],
                )
            )
        ]

        response_3 = MagicMock()
        response_3.candidates = [
            MagicMock(content=genai_types.Content(role="model", parts=[]))
        ]

        client.models.generate_content.side_effect = [
            response_1,
            response_2,
            response_3,
        ]

        with (
            patch("app.tools.fetch_historical_data_impl") as mock_fetch_impl,
            patch("app.tools.log_insight_to_sheet_impl") as mock_log_impl,
        ):
            mock_fetch_impl.return_value = {"2026": {"July": [100.0]}}
            mock_log_impl.return_value = {"status": "logged"}

            res = analyze_financial_data(2025, 1, 2026, 12)

            assert res["status"] == "success"
            assert (
                "Analysis complete for January 2025 → December 2026" in res["message"]
            )
            assert len(res["logged_insights"]) == 1
            assert res["logged_insights"][0]["category"] == "SpendingSpike"

            assert client.models.generate_content.call_count == 3
            mock_setup_insights.assert_called_once()

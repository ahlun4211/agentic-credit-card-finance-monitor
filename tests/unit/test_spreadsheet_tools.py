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
Unit tests for app/spreadsheet_tools.py.
Uses unittest.mock to mock Google Drive and Google Sheets APIs.
"""

from unittest.mock import MagicMock

from app.spreadsheet_tools import (
    ensure_sheet_tab,
    get_existing_message_ids,
    get_or_create_folder,
    get_sheet_metadata,
)


def test_get_or_create_folder_existing() -> None:
    """Test get_or_create_folder when the folder already exists."""
    drive_service = MagicMock()

    # Mock drive_service.files().list().execute()
    mock_list = MagicMock()
    mock_list.execute.return_value = {
        "files": [{"id": "folder_123", "name": "Agentic Credit Card Finance Monitor"}]
    }
    drive_service.files.return_value.list.return_value = mock_list

    folder_id = get_or_create_folder(
        drive_service, "Agentic Credit Card Finance Monitor"
    )
    assert folder_id == "folder_123"
    drive_service.files.return_value.list.assert_called_once()


def test_get_or_create_folder_new() -> None:
    """Test get_or_create_folder when the folder does not exist and is created."""
    drive_service = MagicMock()

    # Mock list returning empty
    mock_list = MagicMock()
    mock_list.execute.return_value = {"files": []}
    drive_service.files.return_value.list.return_value = mock_list

    # Mock create returning new folder id
    mock_create = MagicMock()
    mock_create.execute.return_value = {"id": "new_folder_789"}
    drive_service.files.return_value.create.return_value = mock_create

    folder_id = get_or_create_folder(
        drive_service, "Agentic Credit Card Finance Monitor"
    )
    assert folder_id == "new_folder_789"
    drive_service.files.return_value.create.assert_called_once_with(
        body={
            "name": "Agentic Credit Card Finance Monitor",
            "mimeType": "application/vnd.google-apps.folder",
        },
        fields="id",
    )


def test_get_sheet_metadata() -> None:
    """Test get_sheet_metadata retrieves correctly formatted tab names and sheet IDs."""
    sheets_service = MagicMock()
    mock_get = MagicMock()
    mock_get.execute.return_value = {
        "sheets": [
            {"properties": {"title": "Summary", "sheetId": 0}},
            {"properties": {"title": "January", "sheetId": 111}},
        ]
    }
    sheets_service.spreadsheets.return_value.get.return_value = mock_get

    metadata = get_sheet_metadata(sheets_service, "spreadsheet_id_abc")
    assert metadata == {"Summary": 0, "January": 111}
    sheets_service.spreadsheets.return_value.get.assert_called_once_with(
        spreadsheetId="spreadsheet_id_abc"
    )


def test_ensure_sheet_tab_exists() -> None:
    """Test ensure_sheet_tab returns immediately if the tab is already in existing_tabs."""
    sheets_service = MagicMock()
    existing_tabs = {"January": 111, "February": 222}

    sheet_id = ensure_sheet_tab(sheets_service, "ss_id", "January", existing_tabs)
    assert sheet_id == 111
    # Verify no batchUpdate was called
    sheets_service.spreadsheets.return_value.batchUpdate.assert_not_called()


def test_ensure_sheet_tab_creates_new() -> None:
    """Test ensure_sheet_tab triggers batchUpdate to create a tab if not present."""
    sheets_service = MagicMock()
    existing_tabs = {"January": 111}

    mock_batch = MagicMock()
    mock_batch.execute.return_value = {
        "replies": [{"addSheet": {"properties": {"sheetId": 222}}}]
    }
    sheets_service.spreadsheets.return_value.batchUpdate.return_value = mock_batch

    sheet_id = ensure_sheet_tab(sheets_service, "ss_id", "February", existing_tabs)
    assert sheet_id == 222
    assert "February" in existing_tabs
    assert existing_tabs["February"] == 222
    sheets_service.spreadsheets.return_value.batchUpdate.assert_called_once()


def test_get_existing_message_ids() -> None:
    """Test get_existing_message_ids fetches stored message IDs correctly."""
    sheets_service = MagicMock()
    mock_get = MagicMock()
    mock_get.execute.return_value = {
        "values": [["msg_1"], ["msg_2"], [None], ["msg_3"]]
    }
    sheets_service.spreadsheets.return_value.values.return_value.get.return_value = (
        mock_get
    )

    msg_ids = get_existing_message_ids(sheets_service, "ss_id", "January")
    assert msg_ids == {"msg_1", "msg_2", "msg_3"}

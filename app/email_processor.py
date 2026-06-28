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
Email processing, recursive decoding, and Gmail query tools (MCP & Direct).
"""

from __future__ import annotations

import base64

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.errors import HttpError
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

GMAIL_QUERY = "label:Project-Statements is:unread"
GMAIL_MCP_URL = "https://gmailmcp.googleapis.com/mcp/v1"


def decode_email_body(payload: dict) -> str:
    """Recursively decode a Gmail message payload into plain text."""
    parts = payload.get("parts", [])
    if not parts:
        data = payload.get("body", {}).get("data", "")
        return (
            base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
            if data
            else ""
        )

    text_parts: list[str] = []
    for part in parts:
        mime = part.get("mimeType", "")
        if mime == "text/plain":
            data = part.get("body", {}).get("data", "")
            if data:
                text_parts.append(
                    base64.urlsafe_b64decode(data + "==").decode(
                        "utf-8", errors="replace"
                    )
                )
        elif mime.startswith("multipart/"):
            text_parts.append(decode_email_body(part))

    return "\n".join(text_parts)


async def fetch_emails_via_mcp(gmail_service, creds: Credentials) -> list[dict]:
    """
    Fetch unread Project-Statements emails via Google's official remote Gmail MCP
    server (gmailmcp.googleapis.com) using the streamable-HTTP transport.
    """
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception as exc:
            print(f"[MCP] Could not refresh token before MCP call: {exc}")

    auth_headers = {"Authorization": f"Bearer {creds.token}"}

    try:
        async with streamablehttp_client(
            url=GMAIL_MCP_URL,
            headers=auth_headers,
        ) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()

                list_result = await session.call_tool(
                    "search_emails",
                    {"query": GMAIL_QUERY, "maxResults": 50},
                )
                raw_messages = (
                    list_result.content if hasattr(list_result, "content") else []
                )

                emails: list[dict] = []
                for msg_stub in raw_messages:
                    msg_id = (
                        msg_stub.get("id")
                        or msg_stub.get("messageId")
                        or msg_stub.get("message_id", "")
                    )
                    if not msg_id:
                        continue

                    try:
                        detail_result = await session.call_tool(
                            "get_email",
                            {"messageId": msg_id},
                        )
                        detail = (
                            detail_result.content[0] if detail_result.content else {}
                        )
                    except Exception as detail_exc:
                        print(
                            f"[MCP] Could not fetch detail for {msg_id}: {detail_exc}"
                        )
                        detail = {}

                    emails.append(
                        {
                            "message_id": msg_id,
                            "subject": detail.get("subject", ""),
                            "body": detail.get("body", "") or detail.get("snippet", ""),
                        }
                    )

                print(
                    f"[MCP] Fetched {len(emails)} email(s) via gmailmcp.googleapis.com."
                )
                return emails

    except Exception as exc:
        print(
            f"[MCP] Official Gmail MCP endpoint unavailable ({exc}).\n"
            f"      Falling back to direct Gmail REST API."
        )
        return _fetch_emails_direct(gmail_service)


def _fetch_emails_direct(gmail_service) -> list[dict]:
    """Direct Gmail REST API fallback for fetching unread Project-Statements emails."""
    emails: list[dict] = []
    try:
        response = (
            gmail_service.users()
            .messages()
            .list(userId="me", q=GMAIL_QUERY, maxResults=50)
            .execute()
        )
        messages = response.get("messages", [])

        for stub in messages:
            internal_id = stub["id"]  # Gmail internal ID — needed for batchModify
            try:
                full_msg = (
                    gmail_service.users()
                    .messages()
                    .get(userId="me", id=internal_id, format="full")
                    .execute()
                )
                headers = {
                    h["name"].lower(): h["value"]
                    for h in full_msg.get("payload", {}).get("headers", [])
                }
                body = decode_email_body(full_msg.get("payload", {}))
                emails.append(
                    {
                        # message_id stored in the sheet: use RFC Message-ID header for
                        # deduplication (stable across re-fetches); fall back to internal ID.
                        "message_id": headers.get("message-id", internal_id),
                        # internal_id is the Gmail thread/message ID required by the
                        # batchModify API to mark the message as read.
                        "internal_id": internal_id,
                        "subject": headers.get("subject", ""),
                        "body": body,
                    }
                )
            except HttpError as inner_exc:
                print(f"[GMAIL] Could not fetch message {internal_id}: {inner_exc}")

    except HttpError as exc:
        print(f"[GMAIL] List messages failed: {exc}")
        raise exc

    print(f"[GMAIL] Fetched {len(emails)} emails via direct API.")
    return emails


def mark_emails_read(message_ids: list[str]) -> dict:
    """Mark a list of Gmail message IDs as read by removing the UNREAD label.

    Args:
        message_ids: A list of Gmail internal message ID strings.

    Returns:
        dict: A status dict.
    """
    try:
        import app.tools

        gmail_service = app.tools.get_gmail_service()
        gmail_service.users().messages().batchModify(
            userId="me", body={"ids": message_ids, "removeLabelIds": ["UNREAD"]}
        ).execute()
        return {
            "status": "success",
            "message": f"Successfully marked {len(message_ids)} email(s) as read.",
        }
    except Exception as exc:
        return {"status": "error", "message": str(exc)}

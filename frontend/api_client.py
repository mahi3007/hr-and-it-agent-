"""Server-side HTTP & SSE client for the Streamlit UI.

JWT tokens and BACKEND_URL stay strictly server-side inside Streamlit session state.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx


class HelpdeskAPIClient:
    def __init__(self, base_url: str, token: str | None = None, timeout: float = 90.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def login(self, employee_id: str, password: str) -> dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{self.base_url}/api/v1/auth/login",
                json={"employee_id": employee_id, "password": password},
            )
            resp.raise_for_status()
            return resp.json()

    def logout(self) -> None:
        if not self.token:
            return
        try:
            with httpx.Client(timeout=10.0) as client:
                client.post(f"{self.base_url}/api/v1/auth/logout", headers=self._headers())
        except Exception:
            pass

    def get_ready(self) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(f"{self.base_url}/ready")
                return resp.json()
        except Exception as exc:
            return {"status": "unreachable", "error": str(exc)}

    def get_profile(self) -> dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(f"{self.base_url}/api/v1/employees/me", headers=self._headers())
            resp.raise_for_status()
            return resp.json()

    def get_leave_balance(self, year: int = 2026) -> dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/api/v1/employees/me/leave-balance",
                params={"year": year},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def get_leave_history(self, limit: int = 25) -> list[dict[str, Any]]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/api/v1/employees/me/leave-history",
                params={"limit": limit},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json().get("items", [])

    def list_tickets(self, limit: int = 25) -> list[dict[str, Any]]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/api/v1/tickets",
                params={"limit": limit},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json().get("items", [])

    def refresh_ticket_status(self, ticket_id: str) -> dict[str, Any]:
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(
                f"{self.base_url}/api/v1/tickets/{ticket_id}/status",
                params={"refresh": "true"},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def confirm_ticket_draft(self, draft_id: str, note: str = "") -> dict[str, Any]:
        with httpx.Client(timeout=25.0) as client:
            resp = client.post(
                f"{self.base_url}/api/v1/tickets/drafts/{draft_id}/confirm",
                json={"note": note} if note else {},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def cancel_ticket_draft(self, draft_id: str) -> None:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{self.base_url}/api/v1/tickets/drafts/{draft_id}/cancel",
                headers=self._headers(),
            )
            resp.raise_for_status()

    def list_documents(self, category: str | None = None, include_all_statuses: bool = False) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"include_all_statuses": include_all_statuses}
        if category and category != "All":
            params["category"] = category
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/api/v1/documents",
                params=params,
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json().get("items", [])

    def ingest_document(
        self,
        *,
        file_bytes: bytes,
        filename: str,
        content_type: str,
        title: str,
        category: str,
        version: str,
        effective_date: str,
        audience: str,
    ) -> dict[str, Any]:
        with httpx.Client(timeout=120.0) as client:
            resp = client.post(
                f"{self.base_url}/api/v1/documents/ingest",
                files={"file": (filename, file_bytes, content_type)},
                data={
                    "title": title,
                    "category": category,
                    "version": version,
                    "effective_date": effective_date,
                    "audience": audience,
                },
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def publish_document(self, doc_id: str) -> dict[str, Any]:
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(
                f"{self.base_url}/api/v1/documents/{doc_id}/publish",
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def get_audit_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/api/v1/documents/audit-logs",
                params={"limit": limit},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json().get("items", [])

    # --- Admin Portal API methods ---
    def get_admin_overview(self) -> dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(f"{self.base_url}/api/v1/admin/overview", headers=self._headers())
            resp.raise_for_status()
            return resp.json()

    def list_admin_users(self, year: int = 2026) -> list[dict[str, Any]]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/api/v1/admin/users",
                params={"year": year},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json().get("items", [])

    def list_admin_tickets(
        self,
        *,
        category: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if category and category != "All":
            params["category"] = category
        if status and status != "All":
            params["status"] = status
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/api/v1/admin/tickets",
                params=params,
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json().get("items", [])

    def update_admin_ticket_status(self, ticket_id: str, new_status: str, note: str = "") -> dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{self.base_url}/api/v1/admin/tickets/{ticket_id}/status",
                json={"status": new_status, "note": note or None},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def get_admin_audit_logs(
        self,
        *,
        event_type: str = "all",
        employee_id: str = "",
        limit: int = 150,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if event_type and event_type != "all":
            params["event_type"] = event_type
        if employee_id.strip():
            params["employee_id"] = employee_id.strip()
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/api/v1/admin/audit-logs",
                params=params,
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json().get("items", [])

    def delete_document(self, doc_id: str) -> dict[str, Any]:
        with httpx.Client(timeout=30.0) as client:
            resp = client.delete(
                f"{self.base_url}/api/v1/admin/documents/{doc_id}",
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def transcribe_audio(self, audio_bytes: bytes, filename: str = "recording.wav", content_type: str = "audio/wav") -> dict[str, Any]:
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(
                f"{self.base_url}/api/v1/voice/transcribe",
                files={"audio": (filename, audio_bytes, content_type)},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def speak_message(self, message_id: str) -> tuple[bytes, str]:
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(
                f"{self.base_url}/api/v1/voice/speak",
                json={"message_id": message_id},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.content, resp.headers.get("content-type", "audio/mpeg")

    def stream_chat(
        self,
        *,
        message: str | None = None,
        thread_id: str | None = None,
        input_mode: str = "text",
        resume: dict[str, Any] | None = None,
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """Consume genuine SSE events from POST /api/v1/chat/stream."""
        payload: dict[str, Any] = {"input_mode": input_mode}
        if thread_id:
            payload["thread_id"] = thread_id
        if resume is not None:
            payload["resume"] = resume
        else:
            payload["message"] = message

        with httpx.Client(timeout=httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0)) as client:
            with client.stream(
                "POST",
                f"{self.base_url}/api/v1/chat/stream",
                json=payload,
                headers=self._headers(),
            ) as resp:
                resp.raise_for_status()
                event_name = "message"
                data_lines: list[str] = []
                for line in resp.iter_lines():
                    if line == "":
                        if data_lines:
                            raw = "\n".join(data_lines)
                            try:
                                parsed = json.loads(raw)
                            except json.JSONDecodeError:
                                parsed = {"raw": raw}
                            yield event_name, parsed if isinstance(parsed, dict) else {"value": parsed}
                            event_name = "message"
                            data_lines = []
                        continue
                    if line.startswith(":"):
                        continue
                    if line.startswith("event:"):
                        event_name = line.split(":", 1)[1].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line.split(":", 1)[1].strip())

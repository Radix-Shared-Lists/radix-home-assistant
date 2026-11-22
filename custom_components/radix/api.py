"""A small async client for the Radix REST API, authenticated with a personal access token."""
from __future__ import annotations

import json
from typing import Any

import aiohttp

_TIMEOUT = aiohttp.ClientTimeout(total=15)
# 403 codes that mean "this token cannot do this": re-authenticating with a lists:rw token fixes them.
_AUTH_CODES = {"scope-required", "personal-token-not-allowed"}


class RadixError(Exception):
    """Any failure talking to Radix."""


class RadixAuthError(RadixError):
    """The token was refused (401), or lacks the scope (403)."""


class RadixConnectionError(RadixError):
    """Radix could not be reached."""


class RadixApiError(RadixError):
    """Radix answered with a problem; `code` is its problem code when it sent one."""

    def __init__(self, status: int, code: str | None) -> None:
        super().__init__(f"HTTP {status} {code or ''}".strip())
        self.status = status
        self.code = code


class RadixClient:
    def __init__(self, session: aiohttp.ClientSession, url: str, token: str) -> None:
        self._session = session
        self._base = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    async def _request(self, method: str, path: str, body: Any = None) -> Any:
        headers = dict(self._headers)
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body)
        try:
            async with self._session.request(method, f"{self._base}{path}", data=data, headers=headers, timeout=_TIMEOUT) as resp:
                text = await resp.text()
                status = resp.status
        except (aiohttp.ClientError, TimeoutError) as err:
            raise RadixConnectionError(str(err)) from err
        parsed = True
        try:
            payload = json.loads(text) if text else None
        except ValueError:
            payload, parsed = None, False
        if status == 401:
            raise RadixAuthError("token refused")
        if status >= 400:
            code = payload.get("code") if isinstance(payload, dict) else None
            if status == 403 and code in _AUTH_CODES:
                raise RadixAuthError(code)
            raise RadixApiError(status, code)
        if not parsed:
            # A 2xx that is not JSON: a proxy or an app shell answered, not Radix.
            raise RadixConnectionError("unexpected response")
        return payload

    async def me(self) -> dict[str, Any]:
        payload = await self._request("GET", "/api/me")
        if not (isinstance(payload, dict) and isinstance(payload.get("userId"), str)
                and isinstance(payload.get("displayName"), str)):
            raise RadixConnectionError("unexpected response")
        return payload

    async def account(self) -> dict[str, Any]:
        return await self._request("GET", "/api/account")

    async def lists(self) -> list[dict[str, Any]]:
        return await self._request("GET", "/api/lists")

    async def list_detail(self, list_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/api/lists/{list_id}")

    async def add_items(self, list_id: str, texts: list[str], source: str, ids: list[str] | None = None) -> list[dict[str, Any]]:
        """`ids`: one client-made id per text. Radix returns an id it already holds as that item instead of adding it again."""
        body: dict[str, Any] = {"texts": texts, "source": source}
        if ids is not None:
            body["ids"] = ids
        return await self._request("POST", f"/api/lists/{list_id}/items", body)

    async def update_item(self, item_id: str, **fields: Any) -> dict[str, Any]:
        """fields: name, checked."""
        return await self._request("PATCH", f"/api/items/{item_id}", fields)

    async def delete_item(self, item_id: str) -> None:
        await self._request("DELETE", f"/api/items/{item_id}")

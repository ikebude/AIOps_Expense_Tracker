"""Refuse request bodies that are larger than an endpoint could ever need.

A pure ASGI middleware, so it also counts bodies sent without a Content-Length header.
Every request is small JSON except a statement import and a receipt photo, which get larger limits.
"""

from __future__ import annotations

import json
from typing import Any, Awaitable, Callable, Dict

from fastapi import HTTPException

Scope = Dict[str, Any]
Message = Dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]



class _TooLarge(HTTPException):
    """An HTTPException, so FastAPI's body parsing passes it on as a 413 instead of a 400."""

    def __init__(self) -> None:
        super().__init__(status_code=413, detail="Request body is too large.")


class BodySizeLimit:
    def __init__(
        self,
        app: Callable[..., Awaitable[None]],
        max_bytes: int = 1_000_000,
        limits: Dict[str, int] | None = None,
    ) -> None:
        self.app = app
        self.default_max = max_bytes
        self.limits = dict(limits or {})

    def _exempt(self, scope: Scope) -> bool:
        return False

    async def _refuse(self, send: Send) -> None:
        body = json.dumps({"detail": "Request body is too large."}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self._exempt(scope):
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        limit = self.limits.get(path, self.default_max)
        for key, value in scope.get("headers", []):
            if key == b"content-length":
                if not value.isdigit() or int(value) > limit:
                    await self._refuse(send)
                    return
        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _TooLarge()
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message.get("type") == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _TooLarge:
            if not started:
                await self._refuse(send)

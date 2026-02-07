"""JSON-RPC 2.0 client for Signal CLI HTTP server.

Provides async functions for communicating with signal-cli via its
JSON-RPC HTTP interface, plus SSE event streaming with automatic
reconnection.  Matches the TypeScript ``rpc.ts`` implementation.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlencode

import aiohttp

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_MS = 10_000


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------


@dataclass
class SignalRpcOptions:
    """Options for Signal RPC requests."""

    base_url: str
    timeout_ms: int = DEFAULT_TIMEOUT_MS


@dataclass
class SignalCheckResult:
    """Result of a Signal health check."""

    ok: bool
    status: int | None = None
    error: str | None = None


@dataclass
class SignalSseEvent:
    """Signal SSE event structure."""

    event: str | None = None
    data: str | None = None
    id: str | None = None


class SignalRpcException(Exception):
    """Exception raised for Signal RPC errors."""

    def __init__(
        self,
        message: str,
        code: int | None = None,
        data: object = None,
    ):
        super().__init__(message)
        self.code = code
        self.data = data


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------


def normalize_base_url(url: str) -> str:
    """Normalize a base URL for Signal CLI HTTP server.

    Adds ``http://`` if no scheme is present and strips trailing slashes.
    Raises ``ValueError`` for empty input.
    """
    trimmed = url.strip()
    if not trimmed:
        raise ValueError("Signal base URL is required")
    if re.match(r"^https?://", trimmed, re.IGNORECASE):
        return trimmed.rstrip("/")
    return f"http://{trimmed}".rstrip("/")


# ---------------------------------------------------------------------------
# Core RPC
# ---------------------------------------------------------------------------


async def signal_rpc_request(
    method: str,
    params: dict[str, object] | None,
    opts: SignalRpcOptions,
) -> object:
    """Make a JSON-RPC 2.0 request to the Signal CLI HTTP server."""
    base_url = normalize_base_url(opts.base_url)
    request_id = str(uuid.uuid4())
    body = json.dumps(
        {"jsonrpc": "2.0", "method": method, "params": params, "id": request_id}
    )

    timeout = aiohttp.ClientTimeout(total=opts.timeout_ms / 1000)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            f"{base_url}/api/v1/rpc",
            data=body,
            headers={"Content-Type": "application/json"},
        ) as response:
            if response.status == 201:
                return None

            text = await response.text()
            if not text:
                raise SignalRpcException(
                    f"Signal RPC empty response (status {response.status})"
                )

            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                raise SignalRpcException(
                    f"Signal RPC invalid JSON response (status {response.status})"
                ) from exc

            error = parsed.get("error")
            if error:
                code = error.get("code", "unknown")
                msg = error.get("message", "Signal RPC error")
                raise SignalRpcException(
                    f"Signal RPC {code}: {msg}",
                    code=error.get("code"),
                    data=error.get("data"),
                )

            return parsed.get("result")


# ---------------------------------------------------------------------------
# Convenience wrappers
# ---------------------------------------------------------------------------


async def signal_check(
    base_url: str,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> SignalCheckResult:
    """Check if the Signal CLI HTTP server is available."""
    normalized = normalize_base_url(base_url)
    timeout = aiohttp.ClientTimeout(total=timeout_ms / 1000)

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{normalized}/api/v1/check") as response:
                if not response.ok:
                    return SignalCheckResult(
                        ok=False,
                        status=response.status,
                        error=f"HTTP {response.status}",
                    )
                return SignalCheckResult(ok=True, status=response.status, error=None)
    except Exception as err:
        return SignalCheckResult(ok=False, status=None, error=str(err))


async def signal_get_version(opts: SignalRpcOptions) -> object:
    """Get the current Signal CLI version."""
    return await signal_rpc_request("version", None, opts)


async def signal_list_accounts(
    opts: SignalRpcOptions,
) -> object:
    """List all registered Signal accounts."""
    return await signal_rpc_request("listAccounts", None, opts)


async def signal_list_contacts(
    account: str,
    opts: SignalRpcOptions,
) -> object:
    """Get contacts for a Signal account."""
    return await signal_rpc_request("listContacts", {"account": account}, opts)


async def signal_list_groups(
    account: str,
    opts: SignalRpcOptions,
) -> object:
    """Get groups for a Signal account."""
    return await signal_rpc_request("listGroups", {"account": account}, opts)


async def signal_send(
    params: dict[str, object],
    opts: SignalRpcOptions,
) -> dict[str, object]:
    """Send a message to a recipient or group."""
    result = await signal_rpc_request("send", params, opts)
    return result if result is not None else {}


async def signal_send_reaction(
    params: dict[str, object],
    opts: SignalRpcOptions,
) -> None:
    """Send a reaction to a message."""
    await signal_rpc_request("sendReaction", params, opts)


async def signal_send_read_receipt(
    params: dict[str, object],
    opts: SignalRpcOptions,
) -> None:
    """Send a read receipt."""
    await signal_rpc_request("sendReadReceipt", params, opts)


async def signal_send_typing(
    params: dict[str, object],
    opts: SignalRpcOptions,
) -> None:
    """Send a typing indicator."""
    await signal_rpc_request("sendTyping", params, opts)


# ---------------------------------------------------------------------------
# Event data parsing
# ---------------------------------------------------------------------------


def parse_signal_event_data(data: str | None) -> object:
    """Parse an SSE data field as JSON.  Returns ``None`` on failure."""
    if not data:
        return None
    try:
        return json.loads(data)
    except (json.JSONDecodeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# SSE event streaming
# ---------------------------------------------------------------------------


async def _stream_signal_events(
    base_url: str,
    account: str | None,
    running: Callable[[], bool],
    on_event: Callable[[SignalSseEvent], None],
) -> None:
    """Stream SSE events from the Signal CLI HTTP server."""
    normalized = normalize_base_url(base_url)
    url = f"{normalized}/api/v1/events"
    if account:
        url = f"{url}?{urlencode({'account': account})}"

    async with aiohttp.ClientSession() as session:
        async with session.get(
            url, headers={"Accept": "text/event-stream"}
        ) as response:
            if response.status >= 400 or response.content is None:
                raise ConnectionError(
                    f"Signal SSE failed ({response.status} {response.reason or 'error'})"
                )

            buffer = ""
            current_event = SignalSseEvent()

            async for chunk_bytes in response.content.iter_any():
                if not running():
                    return

                buffer += chunk_bytes.decode("utf-8", errors="replace")

                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.rstrip("\r")

                    # Empty line → end of event
                    if line == "":
                        if (
                            current_event.data is not None
                            or current_event.event is not None
                            or current_event.id is not None
                        ):
                            on_event(
                                SignalSseEvent(
                                    event=current_event.event,
                                    data=current_event.data,
                                    id=current_event.id,
                                )
                            )
                            current_event = SignalSseEvent()
                        continue

                    # Comment line
                    if line.startswith(":"):
                        continue

                    # Parse "field: value"
                    colon_idx = line.find(":")
                    if colon_idx == -1:
                        continue

                    field_name = line[:colon_idx].strip()
                    value = line[colon_idx + 1 :]
                    if value.startswith(" "):
                        value = value[1:]

                    if field_name == "event":
                        current_event.event = value
                    elif field_name == "data":
                        if current_event.data is not None:
                            current_event.data = f"{current_event.data}\n{value}"
                        else:
                            current_event.data = value
                    elif field_name == "id":
                        current_event.id = value

            # Flush remaining event
            if (
                current_event.data is not None
                or current_event.event is not None
                or current_event.id is not None
            ):
                on_event(
                    SignalSseEvent(
                        event=current_event.event,
                        data=current_event.data,
                        id=current_event.id,
                    )
                )


class SignalEventStream:
    """SSE event stream with automatic reconnection and exponential backoff."""

    def __init__(
        self,
        *,
        base_url: str,
        account: str | None = None,
        on_event: Callable[[SignalSseEvent], None],
        on_error: Callable[[Exception], None] | None = None,
        on_connect: Callable[[], None] | None = None,
        on_disconnect: Callable[[], None] | None = None,
        reconnect_delay_ms: int = 1000,
        max_reconnect_delay_ms: int = 30000,
    ):
        self._base_url = base_url
        self._account = account
        self._on_event = on_event
        self._on_error = on_error
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._reconnect_delay_ms = reconnect_delay_ms
        self._max_reconnect_delay_ms = max_reconnect_delay_ms
        self._running = False
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Start the event stream (idempotent)."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._connect_loop())

    def stop(self) -> None:
        """Stop the event stream."""
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None

    def is_running(self) -> bool:
        """Return whether the stream is active."""
        return self._running

    async def _connect_loop(self) -> None:
        delay = self._reconnect_delay_ms

        while self._running:
            try:
                if self._on_connect:
                    self._on_connect()
                delay = self._reconnect_delay_ms

                await _stream_signal_events(
                    self._base_url,
                    self._account,
                    lambda: self._running,
                    self._on_event,
                )
            except asyncio.CancelledError:
                return
            except Exception as err:
                if self._on_error:
                    self._on_error(err)
            finally:
                if self._on_disconnect:
                    self._on_disconnect()

            if self._running:
                await asyncio.sleep(delay / 1000)
                delay = min(delay * 2, self._max_reconnect_delay_ms)


def create_signal_event_stream(
    *,
    base_url: str,
    account: str | None = None,
    on_event: Callable[[SignalSseEvent], None],
    on_error: Callable[[Exception], None] | None = None,
    on_connect: Callable[[], None] | None = None,
    on_disconnect: Callable[[], None] | None = None,
    reconnect_delay_ms: int = 1000,
    max_reconnect_delay_ms: int = 30000,
) -> SignalEventStream:
    """Create an SSE event stream with reconnection logic."""
    return SignalEventStream(
        base_url=base_url,
        account=account,
        on_event=on_event,
        on_error=on_error,
        on_connect=on_connect,
        on_disconnect=on_disconnect,
        reconnect_delay_ms=reconnect_delay_ms,
        max_reconnect_delay_ms=max_reconnect_delay_ms,
    )

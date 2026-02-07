"""Tests for Signal JSON-RPC 2.0 client.

Covers:
- normalize_base_url (protocol handling, trailing slashes, empty)
- signal_rpc_request (POST format, 201 handling, error handling, empty response)
- signal_check (success, HTTP error, network error)
- All convenience RPC wrappers (version, accounts, contacts, groups, send, etc.)
- parse_signal_event_data (valid JSON, invalid JSON, edge cases)
- create_signal_event_stream (interface, running state, idempotent start)
"""

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from elizaos_plugin_signal.rpc import (
    SignalCheckResult,
    SignalRpcException,
    SignalRpcOptions,
    SignalSseEvent,
    create_signal_event_stream,
    normalize_base_url,
    parse_signal_event_data,
    signal_check,
    signal_get_version,
    signal_list_accounts,
    signal_list_contacts,
    signal_list_groups,
    signal_rpc_request,
    signal_send,
    signal_send_reaction,
    signal_send_read_receipt,
    signal_send_typing,
)


# ---------------------------------------------------------------------------
# Mock helpers
# ---------------------------------------------------------------------------

BASE = "http://localhost:8080"


def _rpc_opts(base_url: str = BASE) -> SignalRpcOptions:
    return SignalRpcOptions(base_url=base_url)


def _mock_response(*, status: int = 200, text: str = "", ok: bool = True) -> MagicMock:
    """Build a mock aiohttp response (usable as async context manager)."""
    resp = MagicMock()
    resp.status = status
    resp.ok = ok
    resp.reason = "OK"
    resp.text = AsyncMock(return_value=text)
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)
    return resp


def _mock_session(response: MagicMock) -> MagicMock:
    """Build a mock aiohttp.ClientSession wrapping *response*."""
    session = MagicMock()
    session.post = MagicMock(return_value=response)
    session.get = MagicMock(return_value=response)
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    return session


def _json_rpc_result(result: Any, id_: str = "1") -> str:
    return json.dumps({"jsonrpc": "2.0", "result": result, "id": id_})


def _json_rpc_error(code: int, message: str, id_: str = "1") -> str:
    return json.dumps({"jsonrpc": "2.0", "error": {"code": code, "message": message}, "id": id_})


# ---------------------------------------------------------------------------
# Fixture: auto-patch aiohttp.ClientSession for every test that needs it
# ---------------------------------------------------------------------------


@pytest.fixture
def aiohttp_mock(monkeypatch):
    """Patch ``aiohttp.ClientSession`` and return mock objects.

    Returns a dict with ``cls``, ``session``, and ``response`` keys.
    Tests should configure ``response.status`` / ``response.text`` etc.
    before calling the function under test.
    """
    resp = _mock_response()
    sess = _mock_session(resp)
    cls = MagicMock(return_value=sess)
    monkeypatch.setattr("elizaos_plugin_signal.rpc.aiohttp.ClientSession", cls)
    return {"cls": cls, "session": sess, "response": resp}


# =========================================================================
# normalize_base_url
# =========================================================================


class TestNormalizeBaseUrl:
    def test_empty_raises(self):
        with pytest.raises(ValueError, match="Signal base URL is required"):
            normalize_base_url("")

    def test_whitespace_raises(self):
        with pytest.raises(ValueError, match="Signal base URL is required"):
            normalize_base_url("   ")

    def test_preserves_http(self):
        assert normalize_base_url("http://localhost:8080") == "http://localhost:8080"

    def test_preserves_https(self):
        assert normalize_base_url("https://signal.example.com") == "https://signal.example.com"

    def test_adds_http_when_missing(self):
        assert normalize_base_url("localhost:8080") == "http://localhost:8080"

    def test_removes_trailing_slashes(self):
        assert normalize_base_url("http://localhost:8080/") == "http://localhost:8080"
        assert normalize_base_url("http://localhost:8080///") == "http://localhost:8080"

    def test_trims_whitespace(self):
        assert normalize_base_url("  http://localhost:8080  ") == "http://localhost:8080"

    def test_case_insensitive_protocol(self):
        assert normalize_base_url("HTTP://localhost:8080") == "HTTP://localhost:8080"
        assert normalize_base_url("HTTPS://localhost:8080") == "HTTPS://localhost:8080"


# =========================================================================
# signal_rpc_request
# =========================================================================


class TestSignalRpcRequest:
    async def test_post_body_format(self, aiohttp_mock):
        aiohttp_mock["response"].status = 200
        aiohttp_mock["response"].text = AsyncMock(
            return_value=_json_rpc_result({"ok": True})
        )

        await signal_rpc_request("testMethod", {"param1": "value1"}, _rpc_opts())

        aiohttp_mock["session"].post.assert_called_once()
        _, kwargs = aiohttp_mock["session"].post.call_args
        body = json.loads(kwargs["data"])
        assert body["jsonrpc"] == "2.0"
        assert body["method"] == "testMethod"
        assert body["params"] == {"param1": "value1"}
        assert "id" in body

    async def test_returns_none_for_201(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        result = await signal_rpc_request("send", {}, _rpc_opts())
        assert result is None

    async def test_returns_result(self, aiohttp_mock):
        aiohttp_mock["response"].status = 200
        aiohttp_mock["response"].text = AsyncMock(
            return_value=_json_rpc_result({"version": "1.0.0"})
        )
        result = await signal_rpc_request("version", None, _rpc_opts())
        assert result == {"version": "1.0.0"}

    async def test_empty_response_raises(self, aiohttp_mock):
        aiohttp_mock["response"].status = 200
        aiohttp_mock["response"].text = AsyncMock(return_value="")
        with pytest.raises(SignalRpcException, match="empty response"):
            await signal_rpc_request("test", None, _rpc_opts())

    async def test_rpc_error_raises(self, aiohttp_mock):
        aiohttp_mock["response"].status = 200
        aiohttp_mock["response"].text = AsyncMock(
            return_value=_json_rpc_error(-32600, "Invalid Request")
        )
        with pytest.raises(SignalRpcException, match="Signal RPC -32600: Invalid Request"):
            await signal_rpc_request("test", None, _rpc_opts())

    async def test_post_url(self, aiohttp_mock):
        aiohttp_mock["response"].status = 200
        aiohttp_mock["response"].text = AsyncMock(
            return_value=_json_rpc_result(True)
        )
        await signal_rpc_request("m", None, _rpc_opts())
        url = aiohttp_mock["session"].post.call_args[0][0]
        assert url == "http://localhost:8080/api/v1/rpc"


# =========================================================================
# signal_check
# =========================================================================


class TestSignalCheck:
    async def test_ok_true(self, aiohttp_mock):
        aiohttp_mock["response"].ok = True
        aiohttp_mock["response"].status = 200
        result = await signal_check(BASE)
        assert result.ok is True
        assert result.status == 200
        assert result.error is None

    async def test_non_ok_status(self, aiohttp_mock):
        aiohttp_mock["response"].ok = False
        aiohttp_mock["response"].status = 503
        result = await signal_check(BASE)
        assert result.ok is False
        assert result.status == 503
        assert result.error == "HTTP 503"

    async def test_network_error(self, aiohttp_mock):
        aiohttp_mock["session"].get = MagicMock(
            side_effect=Exception("Network error")
        )
        result = await signal_check(BASE)
        assert result.ok is False
        assert result.status is None
        assert result.error == "Network error"

    async def test_get_endpoint(self, aiohttp_mock):
        aiohttp_mock["response"].ok = True
        aiohttp_mock["response"].status = 200
        await signal_check(BASE)
        url = aiohttp_mock["session"].get.call_args[0][0]
        assert url == "http://localhost:8080/api/v1/check"


# =========================================================================
# parse_signal_event_data
# =========================================================================


class TestParseSignalEventData:
    def test_none_returns_none(self):
        assert parse_signal_event_data(None) is None

    def test_empty_string_returns_none(self):
        assert parse_signal_event_data("") is None

    def test_valid_json(self):
        data = json.dumps({"type": "message", "text": "Hello"})
        assert parse_signal_event_data(data) == {"type": "message", "text": "Hello"}

    def test_invalid_json(self):
        assert parse_signal_event_data("not json") is None
        assert parse_signal_event_data("{invalid}") is None

    def test_arrays(self):
        assert parse_signal_event_data(json.dumps([1, 2, 3])) == [1, 2, 3]

    def test_nested_objects(self):
        data = json.dumps({"outer": {"inner": {"value": 42}}})
        assert parse_signal_event_data(data) == {"outer": {"inner": {"value": 42}}}

    def test_url_with_colons(self):
        data = json.dumps({"url": "https://example.com:8080/path"})
        assert parse_signal_event_data(data) == {"url": "https://example.com:8080/path"}

    def test_unicode(self):
        data = json.dumps({"text": "Hello \U0001f44b World \U0001f30d"})
        assert parse_signal_event_data(data) == {"text": "Hello \U0001f44b World \U0001f30d"}

    def test_large_numbers(self):
        data = json.dumps({"timestamp": 1704067200000})
        assert parse_signal_event_data(data) == {"timestamp": 1704067200000}


# =========================================================================
# create_signal_event_stream
# =========================================================================


class TestCreateSignalEventStream:
    def test_interface(self):
        stream = create_signal_event_stream(base_url=BASE, on_event=lambda e: None)
        assert callable(stream.start)
        assert callable(stream.stop)
        assert callable(stream.is_running)

    def test_not_running_initially(self):
        stream = create_signal_event_stream(base_url=BASE, on_event=lambda e: None)
        assert stream.is_running() is False

    async def test_running_after_start(self, aiohttp_mock):
        # start() spawns a task that will try to connect
        stream = create_signal_event_stream(base_url=BASE, on_event=lambda e: None)
        stream.start()
        assert stream.is_running() is True
        stream.stop()
        assert stream.is_running() is False

    async def test_start_is_idempotent(self, aiohttp_mock):
        stream = create_signal_event_stream(base_url=BASE, on_event=lambda e: None)
        stream.start()
        stream.start()  # second call ignored
        assert stream.is_running() is True
        stream.stop()


# =========================================================================
# signalGetVersion
# =========================================================================


class TestSignalGetVersion:
    async def test_calls_version_method(self, aiohttp_mock):
        aiohttp_mock["response"].status = 200
        aiohttp_mock["response"].text = AsyncMock(
            return_value=_json_rpc_result({"version": "0.12.0"})
        )
        result = await signal_get_version(_rpc_opts())
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["method"] == "version"
        assert result == {"version": "0.12.0"}


# =========================================================================
# signalListAccounts
# =========================================================================


class TestSignalListAccounts:
    async def test_calls_list_accounts_method(self, aiohttp_mock):
        accounts = [
            {"number": "+1234567890", "uuid": "abc-123"},
            {"number": "+0987654321", "uuid": "def-456"},
        ]
        aiohttp_mock["response"].status = 200
        aiohttp_mock["response"].text = AsyncMock(
            return_value=_json_rpc_result(accounts)
        )
        result = await signal_list_accounts(_rpc_opts())
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["method"] == "listAccounts"
        assert result == accounts


# =========================================================================
# signalListContacts
# =========================================================================


class TestSignalListContacts:
    async def test_passes_account_param(self, aiohttp_mock):
        contacts = [{"number": "+111", "name": "Alice"}]
        aiohttp_mock["response"].status = 200
        aiohttp_mock["response"].text = AsyncMock(
            return_value=_json_rpc_result(contacts)
        )
        result = await signal_list_contacts("+1234567890", _rpc_opts())
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["method"] == "listContacts"
        assert body["params"] == {"account": "+1234567890"}
        assert result == contacts


# =========================================================================
# signalListGroups
# =========================================================================


class TestSignalListGroups:
    async def test_passes_account_param(self, aiohttp_mock):
        groups = [{"id": "g1", "name": "Family"}]
        aiohttp_mock["response"].status = 200
        aiohttp_mock["response"].text = AsyncMock(
            return_value=_json_rpc_result(groups)
        )
        result = await signal_list_groups("+1234567890", _rpc_opts())
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["method"] == "listGroups"
        assert body["params"] == {"account": "+1234567890"}
        assert result == groups


# =========================================================================
# signalSend
# =========================================================================


class TestSignalSend:
    async def test_send_to_recipient(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        await signal_send(
            {"account": "+1234567890", "recipients": ["+0987654321"], "message": "Hello!"},
            _rpc_opts(),
        )
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["method"] == "send"
        assert body["params"]["recipients"] == ["+0987654321"]

    async def test_send_to_group(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        await signal_send(
            {"account": "+1234567890", "groupId": "group123", "message": "Hi group!"},
            _rpc_opts(),
        )
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["params"]["groupId"] == "group123"

    async def test_send_with_attachments(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        await signal_send(
            {
                "account": "+1234567890",
                "recipients": ["+0987654321"],
                "message": "Check this!",
                "attachments": ["/path/to/image.jpg"],
            },
            _rpc_opts(),
        )
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["params"]["attachments"] == ["/path/to/image.jpg"]


# =========================================================================
# signalSendReaction
# =========================================================================


class TestSignalSendReaction:
    async def test_reaction_params(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        await signal_send_reaction(
            {
                "account": "+1234567890",
                "recipient": "+0987654321",
                "emoji": "\U0001f44d",
                "targetAuthor": "+0987654321",
                "targetTimestamp": 1704067200000,
            },
            _rpc_opts(),
        )
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["method"] == "sendReaction"
        assert body["params"]["emoji"] == "\U0001f44d"

    async def test_reaction_removal(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        await signal_send_reaction(
            {
                "account": "+1234567890",
                "recipient": "+0987654321",
                "emoji": "",
                "targetAuthor": "+0987654321",
                "targetTimestamp": 1704067200000,
                "remove": True,
            },
            _rpc_opts(),
        )
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["params"]["remove"] is True


# =========================================================================
# signalSendTyping
# =========================================================================


class TestSignalSendTyping:
    async def test_typing_start(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        await signal_send_typing(
            {"account": "+1234567890", "recipient": "+0987654321"}, _rpc_opts()
        )
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["method"] == "sendTyping"
        assert body["params"]["recipient"] == "+0987654321"

    async def test_typing_stop(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        await signal_send_typing(
            {"account": "+1234567890", "recipient": "+0987654321", "stop": True},
            _rpc_opts(),
        )
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["params"]["stop"] is True

    async def test_typing_to_group(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        await signal_send_typing(
            {"account": "+1234567890", "groupId": "group123"}, _rpc_opts()
        )
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["params"]["groupId"] == "group123"


# =========================================================================
# signalSendReadReceipt
# =========================================================================


class TestSignalSendReadReceipt:
    async def test_receipt_params(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        await signal_send_read_receipt(
            {
                "account": "+1234567890",
                "recipient": "+0987654321",
                "targetTimestamp": 1704067200000,
            },
            _rpc_opts(),
        )
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["method"] == "sendReadReceipt"
        assert body["params"]["targetTimestamp"] == 1704067200000

    async def test_different_timestamp(self, aiohttp_mock):
        aiohttp_mock["response"].status = 201
        await signal_send_read_receipt(
            {
                "account": "+1234567890",
                "recipient": "+0987654321",
                "targetTimestamp": 1704067300000,
            },
            _rpc_opts(),
        )
        body = json.loads(aiohttp_mock["session"].post.call_args[1]["data"])
        assert body["params"]["targetTimestamp"] == 1704067300000

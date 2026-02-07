"""Tests for Signal multi-account management.

Covers:
- normalize_account_id edge cases
- get_multi_account_config from character settings
- list_signal_account_ids (default, named, sorted, empty-key filtering)
- resolve_default_signal_account_id
- resolve_signal_account (merged config, base URL, env settings, enabled flags)
- list_enabled_signal_accounts
- is_multi_account_enabled
"""

from typing import Optional

import pytest

from elizaos_plugin_signal.accounts import (
    DEFAULT_ACCOUNT_ID,
    ResolvedSignalAccount,
    SignalMultiAccountConfig,
    get_multi_account_config,
    is_multi_account_enabled,
    list_enabled_signal_accounts,
    list_signal_account_ids,
    normalize_account_id,
    resolve_default_signal_account_id,
    resolve_signal_account,
)


# ---------------------------------------------------------------------------
# Minimal mock runtime
# ---------------------------------------------------------------------------


class _Runtime:
    """Lightweight runtime mock for account tests."""

    def __init__(
        self,
        *,
        character: object = None,
        settings: Optional[dict[str, str]] = None,
    ):
        self.character = character
        self._settings = settings or {}

    def get_setting(self, key: str) -> Optional[str]:
        return self._settings.get(key)


class _Obj:
    """Generic attribute holder for building nested objects."""

    def __init__(self, **kwargs: object):
        for k, v in kwargs.items():
            setattr(self, k, v)


def _make_runtime(
    signal_config: Optional[dict] = None,
    settings: Optional[dict[str, str]] = None,
) -> _Runtime:
    """Build a mock runtime from a raw signal config dict."""
    if signal_config is not None:
        character = _Obj(settings={"signal": signal_config})
    else:
        character = _Obj(settings={})
    return _Runtime(character=character, settings=settings)


# =========================================================================
# normalize_account_id
# =========================================================================


class TestNormalizeAccountId:
    def test_none_returns_default(self):
        assert normalize_account_id(None) == DEFAULT_ACCOUNT_ID

    def test_undefined_returns_default(self):
        assert normalize_account_id(None) == DEFAULT_ACCOUNT_ID

    def test_empty_string_returns_default(self):
        assert normalize_account_id("") == DEFAULT_ACCOUNT_ID

    def test_whitespace_returns_default(self):
        assert normalize_account_id("   ") == DEFAULT_ACCOUNT_ID

    def test_normalizes_to_lowercase(self):
        assert normalize_account_id("MyAccount") == "myaccount"

    def test_trims_whitespace(self):
        assert normalize_account_id("  account  ") == "account"

    def test_non_string_returns_default(self):
        assert normalize_account_id(123) == DEFAULT_ACCOUNT_ID  # type: ignore[arg-type]


# =========================================================================
# get_multi_account_config
# =========================================================================


class TestGetMultiAccountConfig:
    def test_empty_when_no_character(self):
        runtime = _Runtime()
        config = get_multi_account_config(runtime)
        assert config.enabled is None
        assert config.account is None
        assert config.accounts is None

    def test_returns_config_from_character(self):
        runtime = _make_runtime(
            signal_config={
                "enabled": True,
                "account": "+1234567890",
                "httpUrl": "http://localhost:8080",
                "accounts": {"personal": {"account": "+1987654321"}},
            }
        )
        config = get_multi_account_config(runtime)
        assert config.enabled is True
        assert config.account == "+1234567890"
        assert config.http_url == "http://localhost:8080"
        assert config.accounts is not None
        assert "personal" in config.accounts


# =========================================================================
# list_signal_account_ids
# =========================================================================


class TestListSignalAccountIds:
    def test_default_when_no_accounts(self):
        runtime = _make_runtime()
        assert list_signal_account_ids(runtime) == [DEFAULT_ACCOUNT_ID]

    def test_includes_named_accounts(self):
        runtime = _make_runtime(
            signal_config={
                "accounts": {
                    "personal": {"account": "+1234567890"},
                    "work": {"account": "+1987654321"},
                }
            }
        )
        ids = list_signal_account_ids(runtime)
        assert "personal" in ids
        assert "work" in ids

    def test_sorted_order(self):
        runtime = _make_runtime(
            signal_config={"accounts": {"zebra": {}, "alpha": {}, "mango": {}}}
        )
        assert list_signal_account_ids(runtime) == ["alpha", "mango", "zebra"]

    def test_filters_empty_keys(self):
        runtime = _make_runtime(
            signal_config={"accounts": {"": {}, "valid": {}}}
        )
        ids = list_signal_account_ids(runtime)
        assert "" not in ids
        assert "valid" in ids


# =========================================================================
# resolve_default_signal_account_id
# =========================================================================


class TestResolveDefaultSignalAccountId:
    def test_returns_default_when_present(self):
        runtime = _make_runtime(signal_config={"account": "+1234567890"})
        assert resolve_default_signal_account_id(runtime) == DEFAULT_ACCOUNT_ID

    def test_returns_first_when_no_default(self):
        runtime = _make_runtime(
            signal_config={"accounts": {"alpha": {}, "beta": {}}}
        )
        assert resolve_default_signal_account_id(runtime) == "alpha"


# =========================================================================
# resolve_signal_account
# =========================================================================


class TestResolveSignalAccount:
    def test_merged_configuration(self):
        runtime = _make_runtime(
            signal_config={
                "enabled": True,
                "httpUrl": "http://localhost:8080",
                "accounts": {
                    "personal": {
                        "name": "Personal Phone",
                        "account": "+1234567890",
                        "httpUrl": "http://localhost:9090",
                    }
                },
            }
        )
        account = resolve_signal_account(runtime, "personal")
        assert account.account_id == "personal"
        assert account.enabled is True
        assert account.name == "Personal Phone"
        assert account.account == "+1234567890"
        assert account.base_url == "http://localhost:9090"
        assert account.configured is True

    def test_default_base_url(self):
        runtime = _make_runtime(
            signal_config={"accounts": {"personal": {"account": "+1234567890"}}}
        )
        account = resolve_signal_account(runtime, "personal")
        assert account.base_url == "http://127.0.0.1:8080"

    def test_base_url_from_host_and_port(self):
        runtime = _make_runtime(
            signal_config={
                "accounts": {
                    "personal": {
                        "account": "+1234567890",
                        "httpHost": "192.168.1.100",
                        "httpPort": 9999,
                    }
                }
            }
        )
        account = resolve_signal_account(runtime, "personal")
        assert account.base_url == "http://192.168.1.100:9999"

    def test_normalizes_account_id(self):
        runtime = _make_runtime()
        account = resolve_signal_account(runtime, "  MyAccount  ")
        assert account.account_id == "myaccount"

    def test_null_gives_default(self):
        runtime = _make_runtime()
        account = resolve_signal_account(runtime, None)
        assert account.account_id == DEFAULT_ACCOUNT_ID

    def test_disabled_when_base_disabled(self):
        runtime = _make_runtime(
            signal_config={
                "enabled": False,
                "accounts": {"personal": {"enabled": True}},
            }
        )
        account = resolve_signal_account(runtime, "personal")
        assert account.enabled is False

    def test_disabled_when_account_disabled(self):
        runtime = _make_runtime(
            signal_config={
                "enabled": True,
                "accounts": {"personal": {"enabled": False}},
            }
        )
        account = resolve_signal_account(runtime, "personal")
        assert account.enabled is False

    def test_env_settings_merged(self):
        runtime = _make_runtime(
            settings={
                "SIGNAL_ACCOUNT_NUMBER": "+1111111111",
                "SIGNAL_HTTP_URL": "http://env-host:8080",
            }
        )
        account = resolve_signal_account(runtime, None)
        assert account.account == "+1111111111"
        assert account.base_url == "http://env-host:8080"

    def test_should_ignore_group_messages_from_env(self):
        runtime = _make_runtime(
            settings={"SIGNAL_SHOULD_IGNORE_GROUP_MESSAGES": "true"}
        )
        account = resolve_signal_account(runtime, None)
        assert account.config.should_ignore_group_messages is True

    def test_trailing_slashes_stripped(self):
        runtime = _make_runtime(
            signal_config={"httpUrl": "http://localhost:8080///"}
        )
        account = resolve_signal_account(runtime, None)
        assert account.base_url == "http://localhost:8080"

    def test_configured_from_account_field(self):
        runtime = _make_runtime(
            signal_config={"accounts": {"t": {"account": "+1234567890"}}}
        )
        assert resolve_signal_account(runtime, "t").configured is True

    def test_configured_from_http_url(self):
        runtime = _make_runtime(
            signal_config={"accounts": {"t": {"httpUrl": "http://localhost:8080"}}}
        )
        assert resolve_signal_account(runtime, "t").configured is True

    def test_configured_from_auto_start(self):
        runtime = _make_runtime(
            signal_config={"accounts": {"t": {"autoStart": True}}}
        )
        assert resolve_signal_account(runtime, "t").configured is True


# =========================================================================
# list_enabled_signal_accounts
# =========================================================================


class TestListEnabledSignalAccounts:
    def test_only_enabled_and_configured(self):
        runtime = _make_runtime(
            signal_config={
                "accounts": {
                    "enabled1": {"enabled": True, "account": "+1234567890"},
                    "disabled": {"enabled": False, "account": "+1987654321"},
                    "unconfigured": {"enabled": True},
                }
            }
        )
        accounts = list_enabled_signal_accounts(runtime)
        assert len(accounts) == 1
        assert accounts[0].account_id == "enabled1"

    def test_empty_when_none_enabled(self):
        runtime = _make_runtime(signal_config={"enabled": False})
        assert len(list_enabled_signal_accounts(runtime)) == 0


# =========================================================================
# is_multi_account_enabled
# =========================================================================


class TestIsMultiAccountEnabled:
    def test_false_for_single_account(self):
        runtime = _make_runtime(signal_config={"account": "+1234567890"})
        assert is_multi_account_enabled(runtime) is False

    def test_true_for_multiple_enabled(self):
        runtime = _make_runtime(
            signal_config={
                "accounts": {
                    "personal": {"enabled": True, "account": "+1234567890"},
                    "work": {"enabled": True, "account": "+1987654321"},
                }
            }
        )
        assert is_multi_account_enabled(runtime) is True

    def test_false_when_only_one_enabled(self):
        runtime = _make_runtime(
            signal_config={
                "accounts": {
                    "enabled1": {"enabled": True, "account": "+1234567890"},
                    "disabled": {"enabled": False, "account": "+1987654321"},
                }
            }
        )
        assert is_multi_account_enabled(runtime) is False

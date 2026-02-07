"""Multi-account management for the Signal plugin.

Provides configuration merging, account resolution, and multi-account
support matching the TypeScript ``accounts.ts`` implementation.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

DEFAULT_ACCOUNT_ID = "default"


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------


@dataclass
class SignalDmConfig:
    """DM-specific configuration."""

    enabled: bool | None = None
    policy: str | None = None  # "open" | "disabled" | "allowlist" | "pairing"
    allow_from: list[str | int] | None = None


@dataclass
class SignalGroupConfig:
    """Group-specific configuration."""

    enabled: bool | None = None
    policy: str | None = None  # "open" | "disabled" | "allowlist"
    require_mention: bool | None = None
    allow_from: list[str | int] | None = None


@dataclass
class SignalAccountConfig:
    """Configuration for a single Signal account within multi-account management.

    This is the per-account config used by the multi-account system,
    matching the TypeScript ``SignalAccountConfig`` from ``accounts.ts``.
    """

    name: str | None = None
    enabled: bool | None = None
    account: str | None = None
    http_url: str | None = None
    http_host: str | None = None
    http_port: int | None = None
    cli_path: str | None = None
    auto_start: bool | None = None
    text_chunk_limit: int | None = None
    history_limit: int | None = None
    reaction_notifications: str | None = None
    reaction_allowlist: list[str | int] | None = None
    dm: SignalDmConfig | None = None
    group: SignalGroupConfig | None = None
    should_ignore_group_messages: bool | None = None
    allowed_groups: list[str] | None = None
    blocked_numbers: list[str] | None = None


@dataclass
class SignalMultiAccountConfig:
    """Multi-account Signal configuration structure."""

    enabled: bool | None = None
    account: str | None = None
    http_url: str | None = None
    accounts: dict[str, SignalAccountConfig] | None = None


@dataclass
class ResolvedSignalAccount:
    """Resolved Signal account with all configuration merged."""

    account_id: str
    enabled: bool
    name: str | None
    account: str | None
    base_url: str
    configured: bool
    config: SignalAccountConfig


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _safe_get(obj: object, *keys: str) -> object:
    """Get a value from a dict or object, trying multiple key names."""
    if obj is None:
        return None
    for key in keys:
        if isinstance(obj, dict):
            if key in obj:
                return obj[key]
        else:
            val = getattr(obj, key, None)
            if val is not None:
                return val
    return None


def _raw_to_account_config(raw: object) -> SignalAccountConfig:
    """Convert a raw config (dict or object) to SignalAccountConfig."""
    if raw is None:
        return SignalAccountConfig()
    if isinstance(raw, SignalAccountConfig):
        return raw

    dm = (
        SignalDmConfig(
            enabled=_safe_get(dm_raw, "enabled"),
            policy=_safe_get(dm_raw, "policy"),
            allow_from=_safe_get(dm_raw, "allowFrom", "allow_from"),
        )
        if (dm_raw := _safe_get(raw, "dm")) is not None
        else None
    )

    group = (
        SignalGroupConfig(
            enabled=_safe_get(group_raw, "enabled"),
            policy=_safe_get(group_raw, "policy"),
            require_mention=_safe_get(group_raw, "requireMention", "require_mention"),
            allow_from=_safe_get(group_raw, "allowFrom", "allow_from"),
        )
        if (group_raw := _safe_get(raw, "group")) is not None
        else None
    )

    return SignalAccountConfig(
        name=_safe_get(raw, "name"),
        enabled=_safe_get(raw, "enabled"),
        account=_safe_get(raw, "account"),
        http_url=_safe_get(raw, "httpUrl", "http_url"),
        http_host=_safe_get(raw, "httpHost", "http_host"),
        http_port=_safe_get(raw, "httpPort", "http_port"),
        cli_path=_safe_get(raw, "cliPath", "cli_path"),
        auto_start=_safe_get(raw, "autoStart", "auto_start"),
        text_chunk_limit=_safe_get(raw, "textChunkLimit", "text_chunk_limit"),
        history_limit=_safe_get(raw, "historyLimit", "history_limit"),
        reaction_notifications=_safe_get(
            raw, "reactionNotifications", "reaction_notifications"
        ),
        reaction_allowlist=_safe_get(raw, "reactionAllowlist", "reaction_allowlist"),
        dm=dm,
        group=group,
        should_ignore_group_messages=_safe_get(
            raw, "shouldIgnoreGroupMessages", "should_ignore_group_messages"
        ),
        allowed_groups=_safe_get(raw, "allowedGroups", "allowed_groups"),
        blocked_numbers=_safe_get(raw, "blockedNumbers", "blocked_numbers"),
    )


def _get_character_signal(runtime: object) -> object:
    """Extract ``runtime.character.settings.signal``, handling dict or object access."""
    character = getattr(runtime, "character", None)
    if character is None:
        return None

    if isinstance(character, dict):
        settings = character.get("settings")
    else:
        settings = getattr(character, "settings", None)

    if settings is None:
        return None

    if isinstance(settings, dict):
        return settings.get("signal")
    return getattr(settings, "signal", None)


def _filter_defined(config: SignalAccountConfig) -> dict[str, object]:
    """Return a dict of only the non-None fields from a config."""
    return {
        f.name: getattr(config, f.name)
        for f in dataclasses.fields(config)
        if getattr(config, f.name) is not None
    }


def _resolve_base_url(config: SignalAccountConfig) -> str:
    """Resolve the base URL for Signal CLI HTTP server."""
    if config.http_url and config.http_url.strip():
        return config.http_url.strip().rstrip("/")
    host = config.http_host.strip() if config.http_host and config.http_host.strip() else "127.0.0.1"
    port = config.http_port if config.http_port is not None else 8080
    return f"http://{host}:{port}"


def _get_account_config(
    runtime: object, account_id: str
) -> SignalAccountConfig | None:
    """Get the account-specific configuration."""
    config = get_multi_account_config(runtime)
    accounts = config.accounts
    if not accounts or not isinstance(accounts, dict):
        return None
    return accounts.get(account_id)


def _merge_signal_account_config(
    runtime: object, account_id: str
) -> SignalAccountConfig:
    """Merge base configuration with account-specific overrides."""
    multi_config = get_multi_account_config(runtime)

    # Base config: top-level fields from multi config (excluding accounts)
    base_config = SignalAccountConfig(
        enabled=multi_config.enabled,
        account=multi_config.account,
        http_url=multi_config.http_url,
    )

    account_config = _get_account_config(runtime, account_id) or SignalAccountConfig()

    # Environment/runtime settings
    get_setting = getattr(runtime, "get_setting", None) or getattr(
        runtime, "getSetting", None
    )

    if get_setting:
        env_account = get_setting("SIGNAL_ACCOUNT_NUMBER")
        env_http_url = get_setting("SIGNAL_HTTP_URL")
        env_cli_path = get_setting("SIGNAL_CLI_PATH")
        env_ignore_groups = get_setting("SIGNAL_SHOULD_IGNORE_GROUP_MESSAGES")

        env_config = SignalAccountConfig(
            account=env_account or None,
            http_url=env_http_url or None,
            cli_path=env_cli_path or None,
            should_ignore_group_messages=(
                env_ignore_groups.lower() == "true" if env_ignore_groups else False
            ),
        )
    else:
        env_config = SignalAccountConfig()

    # Merge order: env defaults < base config < account config
    merged: dict[str, object] = {}
    merged.update(_filter_defined(env_config))
    merged.update(_filter_defined(base_config))
    merged.update(_filter_defined(account_config))
    return SignalAccountConfig(**merged)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def normalize_account_id(account_id: str | None = None) -> str:
    """Normalize an account ID, returning the default if not provided."""
    if not account_id:
        return DEFAULT_ACCOUNT_ID
    trimmed = account_id.strip().lower()
    return trimmed or DEFAULT_ACCOUNT_ID


def get_multi_account_config(runtime: object) -> SignalMultiAccountConfig:
    """Get the multi-account configuration from runtime settings."""
    character_signal = _get_character_signal(runtime)
    if character_signal is None:
        return SignalMultiAccountConfig()

    accounts_raw = _safe_get(character_signal, "accounts")
    accounts = None
    if accounts_raw and isinstance(accounts_raw, dict):
        accounts = {
            key: _raw_to_account_config(val) for key, val in accounts_raw.items()
        }

    return SignalMultiAccountConfig(
        enabled=_safe_get(character_signal, "enabled"),
        account=_safe_get(character_signal, "account"),
        http_url=_safe_get(character_signal, "httpUrl", "http_url"),
        accounts=accounts,
    )


def list_signal_account_ids(runtime: object) -> list[str]:
    """List all configured account IDs."""
    config = get_multi_account_config(runtime)
    accounts = config.accounts
    if not accounts or not isinstance(accounts, dict):
        return [DEFAULT_ACCOUNT_ID]

    ids = [k for k in accounts if k]
    if not ids:
        return [DEFAULT_ACCOUNT_ID]

    return sorted(ids)


def resolve_default_signal_account_id(runtime: object) -> str:
    """Resolve the default account ID to use."""
    ids = list_signal_account_ids(runtime)
    if DEFAULT_ACCOUNT_ID in ids:
        return DEFAULT_ACCOUNT_ID
    return ids[0] if ids else DEFAULT_ACCOUNT_ID


def resolve_signal_account(
    runtime: object,
    account_id: str | None = None,
) -> ResolvedSignalAccount:
    """Resolve a complete Signal account configuration."""
    normalized_id = normalize_account_id(account_id)
    multi_config = get_multi_account_config(runtime)

    base_enabled = multi_config.enabled is not False
    merged = _merge_signal_account_config(runtime, normalized_id)
    account_enabled = merged.enabled is not False
    enabled = base_enabled and account_enabled

    base_url = _resolve_base_url(merged)

    configured = bool(
        (merged.account and merged.account.strip())
        or (merged.http_url and merged.http_url.strip())
        or (merged.cli_path and merged.cli_path.strip())
        or (merged.http_host and merged.http_host.strip())
        or isinstance(merged.http_port, int)
        or isinstance(merged.auto_start, bool)
    )

    return ResolvedSignalAccount(
        account_id=normalized_id,
        enabled=enabled,
        name=merged.name.strip() if merged.name and merged.name.strip() else None,
        account=merged.account.strip() if merged.account else None,
        base_url=base_url,
        configured=configured,
        config=merged,
    )


def list_enabled_signal_accounts(runtime: object) -> list[ResolvedSignalAccount]:
    """List all enabled Signal accounts."""
    result = []
    for account_id in list_signal_account_ids(runtime):
        account = resolve_signal_account(runtime, account_id)
        if account.enabled and account.configured:
            result.append(account)
    return result


def is_multi_account_enabled(runtime: object) -> bool:
    """Check if multi-account mode is enabled (more than one active account)."""
    return len(list_enabled_signal_accounts(runtime)) > 1

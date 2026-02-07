"""Signal plugin configuration types.

Defines the full configuration schema for the Signal plugin,
matching the TypeScript ``config.ts`` types.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Union

# Type aliases matching TypeScript literal union types
SignalReactionNotificationMode = str  # "off" | "own" | "all" | "allowlist"
SignalReactionLevel = str  # "off" | "ack" | "minimal" | "extensive"
DmPolicy = str  # "open" | "disabled" | "allowlist" | "pairing"
GroupPolicy = str  # "open" | "disabled" | "allowlist"


@dataclass
class SignalActionConfig:
    """Action toggles for message tool capabilities."""

    reactions: Optional[bool] = None


@dataclass
class SignalAccountConfig:
    """Full configuration for a single Signal account.

    This is the comprehensive per-account config matching the TypeScript
    ``SignalAccountConfig`` from ``config.ts``.
    """

    name: Optional[str] = None
    capabilities: Optional[list[str]] = None
    config_writes: Optional[bool] = None
    enabled: Optional[bool] = None
    account: Optional[str] = None
    http_url: Optional[str] = None
    http_host: Optional[str] = None
    http_port: Optional[int] = None
    cli_path: Optional[str] = None
    auto_start: Optional[bool] = None
    startup_timeout_ms: Optional[int] = None
    receive_mode: Optional[str] = None
    ignore_attachments: Optional[bool] = None
    ignore_stories: Optional[bool] = None
    send_read_receipts: Optional[bool] = None
    dm_policy: Optional[str] = None
    allow_from: Optional[list[Union[str, int]]] = None
    group_allow_from: Optional[list[Union[str, int]]] = None
    group_policy: Optional[str] = None
    history_limit: Optional[int] = None
    dm_history_limit: Optional[int] = None
    dms: Optional[dict] = None
    text_chunk_limit: Optional[int] = None
    chunk_mode: Optional[str] = None
    block_streaming: Optional[bool] = None
    block_streaming_coalesce: Optional[dict] = None
    media_max_mb: Optional[int] = None
    reaction_notifications: Optional[str] = None
    reaction_allowlist: Optional[list[Union[str, int]]] = None
    actions: Optional[SignalActionConfig] = None
    reaction_level: Optional[str] = None
    heartbeat: Optional[dict] = None


@dataclass
class SignalConfig(SignalAccountConfig):
    """Main Signal configuration with optional per-account overrides.

    Combines base ``SignalAccountConfig`` fields with a per-account
    ``accounts`` map for multi-account support.  Matches the TypeScript
    ``SignalConfig`` from ``config.ts``.
    """

    accounts: Optional[dict[str, SignalAccountConfig]] = None

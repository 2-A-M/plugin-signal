//! Signal plugin configuration types.
//!
//! Defines the full configuration schema for the Signal plugin,
//! matching the TypeScript `config.ts` types.

use serde::{Deserialize, Serialize};
use std::collections::HashMap;

/// Action toggles for message tool capabilities.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SignalActionConfig {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reactions: Option<bool>,
}

/// Full configuration for a single Signal account.
///
/// This is the comprehensive per-account config matching the TypeScript
/// `SignalAccountConfig` from `config.ts`.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SignalFullAccountConfig {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub capabilities: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub config_writes: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub enabled: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub account: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub http_url: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub http_host: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub http_port: Option<u16>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cli_path: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub auto_start: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub startup_timeout_ms: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub receive_mode: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ignore_attachments: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ignore_stories: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub send_read_receipts: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub dm_policy: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub allow_from: Option<Vec<serde_json::Value>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub group_allow_from: Option<Vec<serde_json::Value>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub group_policy: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub history_limit: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub dm_history_limit: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub dms: Option<HashMap<String, serde_json::Value>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub text_chunk_limit: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub chunk_mode: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub block_streaming: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub block_streaming_coalesce: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub media_max_mb: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reaction_notifications: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reaction_allowlist: Option<Vec<serde_json::Value>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub actions: Option<SignalActionConfig>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reaction_level: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub heartbeat: Option<serde_json::Value>,
}

/// Main Signal configuration with optional per-account overrides.
///
/// Combines base `SignalFullAccountConfig` fields with a per-account
/// `accounts` map for multi-account support.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SignalConfig {
    #[serde(flatten)]
    pub base: SignalFullAccountConfig,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub accounts: Option<HashMap<String, SignalFullAccountConfig>>,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_signal_action_config_defaults() {
        let cfg = SignalActionConfig::default();
        assert!(cfg.reactions.is_none());
    }

    #[test]
    fn test_signal_config_deserializes_from_json() {
        let json = r#"{
            "enabled": true,
            "account": "+1234567890",
            "httpUrl": "http://localhost:8080",
            "accounts": {
                "personal": { "account": "+1987654321" }
            }
        }"#;
        let config: SignalConfig = serde_json::from_str(json).unwrap();
        assert_eq!(config.base.enabled, Some(true));
        assert_eq!(config.base.account.as_deref(), Some("+1234567890"));
        assert!(config.accounts.is_some());
        let accounts = config.accounts.unwrap();
        assert!(accounts.contains_key("personal"));
    }

    #[test]
    fn test_signal_config_round_trip() {
        let config = SignalConfig {
            base: SignalFullAccountConfig {
                enabled: Some(true),
                name: Some("Test".to_string()),
                ..Default::default()
            },
            accounts: None,
        };
        let json = serde_json::to_string(&config).unwrap();
        let parsed: SignalConfig = serde_json::from_str(&json).unwrap();
        assert_eq!(parsed.base.enabled, Some(true));
        assert_eq!(parsed.base.name.as_deref(), Some("Test"));
    }
}

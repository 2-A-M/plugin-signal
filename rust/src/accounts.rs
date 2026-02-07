//! Multi-account management for the Signal plugin.
//!
//! Provides configuration merging, account resolution, and multi-account
//! support matching the TypeScript `accounts.ts` implementation.

use serde::{Deserialize, Serialize};
use std::collections::HashMap;

/// Default account identifier used when no specific account is configured.
pub const DEFAULT_ACCOUNT_ID: &str = "default";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/// DM-specific configuration.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SignalDmConfig {
    pub enabled: Option<bool>,
    pub policy: Option<String>,
    pub allow_from: Option<Vec<serde_json::Value>>,
}

/// Group-specific configuration.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SignalGroupConfig {
    pub enabled: Option<bool>,
    pub policy: Option<String>,
    pub require_mention: Option<bool>,
    pub allow_from: Option<Vec<serde_json::Value>>,
}

/// Configuration for a single Signal account within multi-account management.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AccountConfig {
    pub name: Option<String>,
    pub enabled: Option<bool>,
    pub account: Option<String>,
    pub http_url: Option<String>,
    pub http_host: Option<String>,
    pub http_port: Option<u16>,
    pub cli_path: Option<String>,
    pub auto_start: Option<bool>,
    pub text_chunk_limit: Option<u32>,
    pub history_limit: Option<u32>,
    pub reaction_notifications: Option<String>,
    pub reaction_allowlist: Option<Vec<serde_json::Value>>,
    pub dm: Option<SignalDmConfig>,
    pub group: Option<SignalGroupConfig>,
    pub should_ignore_group_messages: Option<bool>,
    pub allowed_groups: Option<Vec<String>>,
    pub blocked_numbers: Option<Vec<String>>,
}

/// Multi-account Signal configuration structure.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SignalMultiAccountConfig {
    pub enabled: Option<bool>,
    pub account: Option<String>,
    pub http_url: Option<String>,
    pub accounts: Option<HashMap<String, AccountConfig>>,
}

/// Resolved Signal account with all configuration merged.
#[derive(Debug, Clone)]
pub struct ResolvedSignalAccount {
    pub account_id: String,
    pub enabled: bool,
    pub name: Option<String>,
    pub account: Option<String>,
    pub base_url: String,
    pub configured: bool,
    pub config: AccountConfig,
}

// ---------------------------------------------------------------------------
// Runtime trait
// ---------------------------------------------------------------------------

/// Trait for accessing runtime configuration in the Signal plugin.
pub trait SignalRuntime {
    /// Get a runtime setting by key name.
    fn get_setting(&self, key: &str) -> Option<String>;
    /// Get the raw Signal configuration from `character.settings.signal`.
    fn character_signal_config(&self) -> Option<serde_json::Value>;
}

// ---------------------------------------------------------------------------
// Internal helpers
// ---------------------------------------------------------------------------

/// Merge a source config into a target, writing only `Some` fields.
macro_rules! merge_option {
    ($target:expr, $source:expr, $( $field:ident ),+ $(,)?) => {
        $(
            if $source.$field.is_some() {
                $target.$field = $source.$field.clone();
            }
        )+
    };
}

fn merge_account_config(target: &mut AccountConfig, source: &AccountConfig) {
    merge_option!(
        target, source,
        name, enabled, account, http_url, http_host, http_port,
        cli_path, auto_start, text_chunk_limit, history_limit,
        reaction_notifications, reaction_allowlist, dm, group,
        should_ignore_group_messages, allowed_groups, blocked_numbers,
    );
}

fn resolve_base_url(config: &AccountConfig) -> String {
    if let Some(ref url) = config.http_url {
        let trimmed = url.trim();
        if !trimmed.is_empty() {
            return trimmed.trim_end_matches('/').to_string();
        }
    }
    let host = config
        .http_host
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or("127.0.0.1");
    let port = config.http_port.unwrap_or(8080);
    format!("http://{}:{}", host, port)
}

fn parse_multi_account_config(value: &serde_json::Value) -> SignalMultiAccountConfig {
    serde_json::from_value(value.clone()).unwrap_or_default()
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Normalize an account ID, returning the default if not provided.
pub fn normalize_account_id(account_id: Option<&str>) -> String {
    match account_id {
        None => DEFAULT_ACCOUNT_ID.to_string(),
        Some(id) => {
            let trimmed = id.trim().to_lowercase();
            if trimmed.is_empty() {
                DEFAULT_ACCOUNT_ID.to_string()
            } else {
                trimmed
            }
        }
    }
}

/// Get the multi-account configuration from runtime settings.
pub fn get_multi_account_config(runtime: &dyn SignalRuntime) -> SignalMultiAccountConfig {
    match runtime.character_signal_config() {
        Some(value) => parse_multi_account_config(&value),
        None => SignalMultiAccountConfig::default(),
    }
}

/// List all configured account IDs.
pub fn list_signal_account_ids(runtime: &dyn SignalRuntime) -> Vec<String> {
    let config = get_multi_account_config(runtime);
    match config.accounts {
        Some(ref accounts) if !accounts.is_empty() => {
            let mut ids: Vec<String> = accounts.keys().filter(|k| !k.is_empty()).cloned().collect();
            if ids.is_empty() {
                return vec![DEFAULT_ACCOUNT_ID.to_string()];
            }
            ids.sort();
            ids
        }
        _ => vec![DEFAULT_ACCOUNT_ID.to_string()],
    }
}

/// Resolve the default account ID to use.
pub fn resolve_default_signal_account_id(runtime: &dyn SignalRuntime) -> String {
    let ids = list_signal_account_ids(runtime);
    if ids.contains(&DEFAULT_ACCOUNT_ID.to_string()) {
        return DEFAULT_ACCOUNT_ID.to_string();
    }
    ids.into_iter().next().unwrap_or_else(|| DEFAULT_ACCOUNT_ID.to_string())
}

fn get_account_config(runtime: &dyn SignalRuntime, account_id: &str) -> Option<AccountConfig> {
    let config = get_multi_account_config(runtime);
    config.accounts?.get(account_id).cloned()
}

fn merge_signal_account_config(runtime: &dyn SignalRuntime, account_id: &str) -> AccountConfig {
    let multi = get_multi_account_config(runtime);

    // Base config: top-level fields (excluding accounts)
    let mut base = AccountConfig {
        enabled: multi.enabled,
        account: multi.account.clone(),
        http_url: multi.http_url.clone(),
        ..Default::default()
    };

    let account_cfg = get_account_config(runtime, account_id).unwrap_or_default();

    // Environment settings
    let env_account = runtime.get_setting("SIGNAL_ACCOUNT_NUMBER").filter(|s| !s.is_empty());
    let env_http_url = runtime.get_setting("SIGNAL_HTTP_URL").filter(|s| !s.is_empty());
    let env_cli_path = runtime.get_setting("SIGNAL_CLI_PATH").filter(|s| !s.is_empty());
    let env_ignore_groups = runtime.get_setting("SIGNAL_SHOULD_IGNORE_GROUP_MESSAGES");

    let env_cfg = AccountConfig {
        account: env_account,
        http_url: env_http_url,
        cli_path: env_cli_path,
        should_ignore_group_messages: Some(
            env_ignore_groups
                .as_deref()
                .map(|s| s.eq_ignore_ascii_case("true"))
                .unwrap_or(false),
        ),
        ..Default::default()
    };

    // Merge order: env < base < account
    let mut merged = AccountConfig::default();
    merge_account_config(&mut merged, &env_cfg);
    merge_account_config(&mut merged, &base);
    merge_account_config(&mut merged, &account_cfg);
    merged
}

/// Resolve a complete Signal account configuration.
pub fn resolve_signal_account(
    runtime: &dyn SignalRuntime,
    account_id: Option<&str>,
) -> ResolvedSignalAccount {
    let normalized = normalize_account_id(account_id);
    let multi = get_multi_account_config(runtime);

    let base_enabled = multi.enabled != Some(false);
    let merged = merge_signal_account_config(runtime, &normalized);
    let account_enabled = merged.enabled != Some(false);
    let enabled = base_enabled && account_enabled;

    let base_url = resolve_base_url(&merged);

    let configured = merged.account.as_deref().map_or(false, |s| !s.trim().is_empty())
        || merged.http_url.as_deref().map_or(false, |s| !s.trim().is_empty())
        || merged.cli_path.as_deref().map_or(false, |s| !s.trim().is_empty())
        || merged.http_host.as_deref().map_or(false, |s| !s.trim().is_empty())
        || merged.http_port.is_some()
        || merged.auto_start.is_some();

    let name = merged
        .name
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(String::from);

    let account_val = merged.account.as_deref().map(str::trim).map(String::from);

    ResolvedSignalAccount {
        account_id: normalized,
        enabled,
        name,
        account: account_val,
        base_url,
        configured,
        config: merged,
    }
}

/// List all enabled Signal accounts.
pub fn list_enabled_signal_accounts(runtime: &dyn SignalRuntime) -> Vec<ResolvedSignalAccount> {
    list_signal_account_ids(runtime)
        .iter()
        .map(|id| resolve_signal_account(runtime, Some(id)))
        .filter(|a| a.enabled && a.configured)
        .collect()
}

/// Check if multi-account mode is enabled (more than one active account).
pub fn is_multi_account_enabled(runtime: &dyn SignalRuntime) -> bool {
    list_enabled_signal_accounts(runtime).len() > 1
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    struct MockRuntime {
        settings: HashMap<String, String>,
        signal_config: Option<serde_json::Value>,
    }

    impl MockRuntime {
        fn new() -> Self {
            Self {
                settings: HashMap::new(),
                signal_config: None,
            }
        }

        fn with_signal_config(mut self, value: serde_json::Value) -> Self {
            self.signal_config = Some(value);
            self
        }

        fn with_setting(mut self, key: &str, value: &str) -> Self {
            self.settings.insert(key.to_string(), value.to_string());
            self
        }
    }

    impl SignalRuntime for MockRuntime {
        fn get_setting(&self, key: &str) -> Option<String> {
            self.settings.get(key).cloned()
        }
        fn character_signal_config(&self) -> Option<serde_json::Value> {
            self.signal_config.clone()
        }
    }

    // -- normalize_account_id --

    #[test]
    fn test_normalize_none() {
        assert_eq!(normalize_account_id(None), DEFAULT_ACCOUNT_ID);
    }

    #[test]
    fn test_normalize_empty() {
        assert_eq!(normalize_account_id(Some("")), DEFAULT_ACCOUNT_ID);
    }

    #[test]
    fn test_normalize_whitespace() {
        assert_eq!(normalize_account_id(Some("   ")), DEFAULT_ACCOUNT_ID);
    }

    #[test]
    fn test_normalize_lowercase() {
        assert_eq!(normalize_account_id(Some("MyAccount")), "myaccount");
    }

    #[test]
    fn test_normalize_trim() {
        assert_eq!(normalize_account_id(Some("  account  ")), "account");
    }

    // -- get_multi_account_config --

    #[test]
    fn test_multi_config_empty() {
        let rt = MockRuntime::new();
        let cfg = get_multi_account_config(&rt);
        assert!(cfg.enabled.is_none());
        assert!(cfg.account.is_none());
        assert!(cfg.accounts.is_none());
    }

    #[test]
    fn test_multi_config_from_character() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "enabled": true,
            "account": "+1234567890",
            "httpUrl": "http://localhost:8080",
            "accounts": {
                "personal": { "account": "+1987654321" }
            }
        }));
        let cfg = get_multi_account_config(&rt);
        assert_eq!(cfg.enabled, Some(true));
        assert_eq!(cfg.account.as_deref(), Some("+1234567890"));
        assert!(cfg.accounts.unwrap().contains_key("personal"));
    }

    // -- list_signal_account_ids --

    #[test]
    fn test_list_ids_default() {
        let rt = MockRuntime::new();
        assert_eq!(list_signal_account_ids(&rt), vec![DEFAULT_ACCOUNT_ID]);
    }

    #[test]
    fn test_list_ids_named() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "accounts": {
                "personal": { "account": "+1234567890" },
                "work": { "account": "+1987654321" }
            }
        }));
        let ids = list_signal_account_ids(&rt);
        assert!(ids.contains(&"personal".to_string()));
        assert!(ids.contains(&"work".to_string()));
    }

    #[test]
    fn test_list_ids_sorted() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "accounts": { "zebra": {}, "alpha": {}, "mango": {} }
        }));
        assert_eq!(
            list_signal_account_ids(&rt),
            vec!["alpha", "mango", "zebra"]
        );
    }

    // -- resolve_default_signal_account_id --

    #[test]
    fn test_resolve_default_present() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "account": "+1234567890"
        }));
        assert_eq!(resolve_default_signal_account_id(&rt), DEFAULT_ACCOUNT_ID);
    }

    #[test]
    fn test_resolve_default_first() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "accounts": { "alpha": {}, "beta": {} }
        }));
        assert_eq!(resolve_default_signal_account_id(&rt), "alpha");
    }

    // -- resolve_signal_account --

    #[test]
    fn test_resolve_merged() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "enabled": true,
            "httpUrl": "http://localhost:8080",
            "accounts": {
                "personal": {
                    "name": "Personal Phone",
                    "account": "+1234567890",
                    "httpUrl": "http://localhost:9090"
                }
            }
        }));
        let acct = resolve_signal_account(&rt, Some("personal"));
        assert_eq!(acct.account_id, "personal");
        assert!(acct.enabled);
        assert_eq!(acct.name.as_deref(), Some("Personal Phone"));
        assert_eq!(acct.account.as_deref(), Some("+1234567890"));
        assert_eq!(acct.base_url, "http://localhost:9090");
        assert!(acct.configured);
    }

    #[test]
    fn test_resolve_default_base_url() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "accounts": { "personal": { "account": "+1234567890" } }
        }));
        let acct = resolve_signal_account(&rt, Some("personal"));
        assert_eq!(acct.base_url, "http://127.0.0.1:8080");
    }

    #[test]
    fn test_resolve_host_port() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "accounts": {
                "personal": {
                    "account": "+1234567890",
                    "httpHost": "192.168.1.100",
                    "httpPort": 9999
                }
            }
        }));
        let acct = resolve_signal_account(&rt, Some("personal"));
        assert_eq!(acct.base_url, "http://192.168.1.100:9999");
    }

    #[test]
    fn test_resolve_normalizes_id() {
        let rt = MockRuntime::new();
        let acct = resolve_signal_account(&rt, Some("  MyAccount  "));
        assert_eq!(acct.account_id, "myaccount");
    }

    #[test]
    fn test_resolve_null_gives_default() {
        let rt = MockRuntime::new();
        let acct = resolve_signal_account(&rt, None);
        assert_eq!(acct.account_id, DEFAULT_ACCOUNT_ID);
    }

    #[test]
    fn test_resolve_disabled_by_base() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "enabled": false,
            "accounts": { "personal": { "enabled": true } }
        }));
        assert!(!resolve_signal_account(&rt, Some("personal")).enabled);
    }

    #[test]
    fn test_resolve_disabled_by_account() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "enabled": true,
            "accounts": { "personal": { "enabled": false } }
        }));
        assert!(!resolve_signal_account(&rt, Some("personal")).enabled);
    }

    #[test]
    fn test_resolve_env_settings() {
        let rt = MockRuntime::new()
            .with_setting("SIGNAL_ACCOUNT_NUMBER", "+1111111111")
            .with_setting("SIGNAL_HTTP_URL", "http://env-host:8080");
        let acct = resolve_signal_account(&rt, None);
        assert_eq!(acct.account.as_deref(), Some("+1111111111"));
        assert_eq!(acct.base_url, "http://env-host:8080");
    }

    #[test]
    fn test_resolve_ignore_groups_env() {
        let rt = MockRuntime::new()
            .with_setting("SIGNAL_SHOULD_IGNORE_GROUP_MESSAGES", "true");
        let acct = resolve_signal_account(&rt, None);
        assert_eq!(acct.config.should_ignore_group_messages, Some(true));
    }

    #[test]
    fn test_trailing_slashes() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "httpUrl": "http://localhost:8080///"
        }));
        let acct = resolve_signal_account(&rt, None);
        assert_eq!(acct.base_url, "http://localhost:8080");
    }

    // -- list_enabled_signal_accounts --

    #[test]
    fn test_enabled_only_configured() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "accounts": {
                "enabled1": { "enabled": true, "account": "+1234567890" },
                "disabled": { "enabled": false, "account": "+1987654321" },
                "unconfigured": { "enabled": true }
            }
        }));
        let accounts = list_enabled_signal_accounts(&rt);
        assert_eq!(accounts.len(), 1);
        assert_eq!(accounts[0].account_id, "enabled1");
    }

    #[test]
    fn test_enabled_empty_when_all_disabled() {
        let rt = MockRuntime::new().with_signal_config(json!({ "enabled": false }));
        assert!(list_enabled_signal_accounts(&rt).is_empty());
    }

    // -- is_multi_account_enabled --

    #[test]
    fn test_multi_false_single() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "account": "+1234567890"
        }));
        assert!(!is_multi_account_enabled(&rt));
    }

    #[test]
    fn test_multi_true_multiple() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "accounts": {
                "personal": { "enabled": true, "account": "+1234567890" },
                "work": { "enabled": true, "account": "+1987654321" }
            }
        }));
        assert!(is_multi_account_enabled(&rt));
    }

    #[test]
    fn test_multi_false_only_one_enabled() {
        let rt = MockRuntime::new().with_signal_config(json!({
            "accounts": {
                "enabled1": { "enabled": true, "account": "+1234567890" },
                "disabled": { "enabled": false, "account": "+1987654321" }
            }
        }));
        assert!(!is_multi_account_enabled(&rt));
    }
}

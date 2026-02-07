//! JSON-RPC 2.0 client for Signal CLI HTTP server.
//!
//! Provides async functions for communicating with signal-cli via its
//! JSON-RPC HTTP interface, plus SSE event streaming with automatic
//! reconnection.  Matches the TypeScript `rpc.ts` implementation.

use futures_util::StreamExt;
use reqwest::Client;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Duration;
use thiserror::Error;
use tokio::task::JoinHandle;
use url::Url;
use uuid::Uuid;

/// Default request timeout in milliseconds.
const DEFAULT_TIMEOUT_MS: u64 = 10_000;

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

/// Errors that can occur during Signal RPC operations.
#[derive(Debug, Error)]
pub enum SignalRpcError {
    #[error("Signal base URL is required")]
    EmptyBaseUrl,

    #[error("Signal RPC {code}: {message}")]
    Rpc {
        code: String,
        message: String,
        data: Option<serde_json::Value>,
    },

    #[error("Signal RPC empty response (status {status})")]
    EmptyResponse { status: u16 },

    #[error("Signal RPC invalid JSON response (status {status})")]
    InvalidJson { status: u16 },

    #[error("Signal SSE failed ({status} {message})")]
    SseFailed { status: u16, message: String },

    #[error("HTTP error: {0}")]
    Http(#[from] reqwest::Error),

    #[error("JSON error: {0}")]
    Json(#[from] serde_json::Error),

    #[error("URL parse error: {0}")]
    UrlParse(#[from] url::ParseError),
}

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/// Options for Signal RPC requests.
#[derive(Debug, Clone)]
pub struct SignalRpcOptions {
    pub base_url: String,
    pub timeout_ms: u64,
}

impl SignalRpcOptions {
    pub fn new(base_url: impl Into<String>) -> Self {
        Self {
            base_url: base_url.into(),
            timeout_ms: DEFAULT_TIMEOUT_MS,
        }
    }
}

/// Result of a Signal health check.
#[derive(Debug, Clone)]
pub struct SignalCheckResult {
    pub ok: bool,
    pub status: Option<u16>,
    pub error: Option<String>,
}

/// SSE event structure.
#[derive(Debug, Clone, Default)]
pub struct SignalSseEvent {
    pub event: Option<String>,
    pub data: Option<String>,
    pub id: Option<String>,
}

/// JSON-RPC response envelope.
#[derive(Debug, Deserialize)]
struct RpcResponse {
    result: Option<serde_json::Value>,
    error: Option<RpcError>,
}

#[derive(Debug, Deserialize)]
struct RpcError {
    code: Option<serde_json::Value>,
    message: Option<String>,
    data: Option<serde_json::Value>,
}

// ---------------------------------------------------------------------------
// URL helpers
// ---------------------------------------------------------------------------

/// Normalize a base URL for Signal CLI HTTP server.
///
/// Adds `http://` if no scheme is present and strips trailing slashes.
pub fn normalize_base_url(url: &str) -> Result<String, SignalRpcError> {
    let trimmed = url.trim();
    if trimmed.is_empty() {
        return Err(SignalRpcError::EmptyBaseUrl);
    }
    let lower = trimmed.to_ascii_lowercase();
    let with_scheme = if lower.starts_with("http://") || lower.starts_with("https://") {
        trimmed.to_string()
    } else {
        format!("http://{}", trimmed)
    };
    Ok(with_scheme.trim_end_matches('/').to_string())
}

// ---------------------------------------------------------------------------
// Core RPC
// ---------------------------------------------------------------------------

/// Make a JSON-RPC 2.0 request to the Signal CLI HTTP server.
pub async fn signal_rpc_request(
    method: &str,
    params: Option<serde_json::Value>,
    opts: &SignalRpcOptions,
) -> Result<serde_json::Value, SignalRpcError> {
    let base_url = normalize_base_url(&opts.base_url)?;
    let id = Uuid::new_v4().to_string();

    let body = json!({
        "jsonrpc": "2.0",
        "method": method,
        "params": params,
        "id": id,
    });

    let client = Client::builder()
        .timeout(Duration::from_millis(opts.timeout_ms))
        .build()?;

    let res = client
        .post(format!("{}/api/v1/rpc", base_url))
        .header("Content-Type", "application/json")
        .json(&body)
        .send()
        .await?;

    let status = res.status().as_u16();

    // 201 indicates success with no response body
    if status == 201 {
        return Ok(serde_json::Value::Null);
    }

    let text = res.text().await?;
    if text.is_empty() {
        return Err(SignalRpcError::EmptyResponse { status });
    }

    let parsed: RpcResponse = serde_json::from_str(&text).map_err(|_| {
        SignalRpcError::InvalidJson { status }
    })?;

    if let Some(err) = parsed.error {
        let code = err
            .code
            .map(|c| c.to_string())
            .unwrap_or_else(|| "unknown".to_string());
        let msg = err.message.unwrap_or_else(|| "Signal RPC error".to_string());
        return Err(SignalRpcError::Rpc {
            code,
            message: msg,
            data: err.data,
        });
    }

    Ok(parsed.result.unwrap_or(serde_json::Value::Null))
}

// ---------------------------------------------------------------------------
// Convenience wrappers
// ---------------------------------------------------------------------------

/// Check if the Signal CLI HTTP server is available.
pub async fn signal_check(base_url: &str, timeout_ms: Option<u64>) -> SignalCheckResult {
    let timeout = timeout_ms.unwrap_or(DEFAULT_TIMEOUT_MS);
    let normalized = match normalize_base_url(base_url) {
        Ok(u) => u,
        Err(e) => {
            return SignalCheckResult {
                ok: false,
                status: None,
                error: Some(e.to_string()),
            };
        }
    };

    let client = match Client::builder()
        .timeout(Duration::from_millis(timeout))
        .build()
    {
        Ok(c) => c,
        Err(e) => {
            return SignalCheckResult {
                ok: false,
                status: None,
                error: Some(e.to_string()),
            };
        }
    };

    match client.get(format!("{}/api/v1/check", normalized)).send().await {
        Ok(res) => {
            let status = res.status().as_u16();
            if res.status().is_success() {
                SignalCheckResult {
                    ok: true,
                    status: Some(status),
                    error: None,
                }
            } else {
                SignalCheckResult {
                    ok: false,
                    status: Some(status),
                    error: Some(format!("HTTP {}", status)),
                }
            }
        }
        Err(e) => SignalCheckResult {
            ok: false,
            status: None,
            error: Some(e.to_string()),
        },
    }
}

/// Get the current Signal CLI version.
pub async fn signal_get_version(
    opts: &SignalRpcOptions,
) -> Result<serde_json::Value, SignalRpcError> {
    signal_rpc_request("version", None, opts).await
}

/// List all registered Signal accounts.
pub async fn signal_list_accounts(
    opts: &SignalRpcOptions,
) -> Result<serde_json::Value, SignalRpcError> {
    signal_rpc_request("listAccounts", None, opts).await
}

/// Get contacts for a Signal account.
pub async fn signal_list_contacts(
    account: &str,
    opts: &SignalRpcOptions,
) -> Result<serde_json::Value, SignalRpcError> {
    signal_rpc_request("listContacts", Some(json!({ "account": account })), opts).await
}

/// Get groups for a Signal account.
pub async fn signal_list_groups(
    account: &str,
    opts: &SignalRpcOptions,
) -> Result<serde_json::Value, SignalRpcError> {
    signal_rpc_request("listGroups", Some(json!({ "account": account })), opts).await
}

/// Send a message to a recipient or group.
pub async fn signal_send(
    params: serde_json::Value,
    opts: &SignalRpcOptions,
) -> Result<serde_json::Value, SignalRpcError> {
    signal_rpc_request("send", Some(params), opts).await
}

/// Send a reaction to a message.
pub async fn signal_send_reaction(
    params: serde_json::Value,
    opts: &SignalRpcOptions,
) -> Result<serde_json::Value, SignalRpcError> {
    signal_rpc_request("sendReaction", Some(params), opts).await
}

/// Send a read receipt.
pub async fn signal_send_read_receipt(
    params: serde_json::Value,
    opts: &SignalRpcOptions,
) -> Result<serde_json::Value, SignalRpcError> {
    signal_rpc_request("sendReadReceipt", Some(params), opts).await
}

/// Send a typing indicator.
pub async fn signal_send_typing(
    params: serde_json::Value,
    opts: &SignalRpcOptions,
) -> Result<serde_json::Value, SignalRpcError> {
    signal_rpc_request("sendTyping", Some(params), opts).await
}

// ---------------------------------------------------------------------------
// Event data parsing
// ---------------------------------------------------------------------------

/// Parse an SSE data field as JSON. Returns `None` on failure.
pub fn parse_signal_event_data(data: Option<&str>) -> Option<serde_json::Value> {
    let s = data.filter(|d| !d.is_empty())?;
    serde_json::from_str(s).ok()
}

// ---------------------------------------------------------------------------
// SSE event streaming
// ---------------------------------------------------------------------------

/// Stream raw SSE events from the Signal CLI HTTP server.
async fn stream_signal_events(
    client: &Client,
    base_url: &str,
    account: Option<&str>,
    running: &AtomicBool,
    on_event: &(dyn Fn(SignalSseEvent) + Send + Sync),
) -> Result<(), SignalRpcError> {
    let normalized = normalize_base_url(base_url)?;
    let mut url = Url::parse(&format!("{}/api/v1/events", normalized))?;
    if let Some(acct) = account {
        url.query_pairs_mut().append_pair("account", acct);
    }

    let res = client
        .get(url)
        .header("Accept", "text/event-stream")
        .send()
        .await?;

    if !res.status().is_success() {
        return Err(SignalRpcError::SseFailed {
            status: res.status().as_u16(),
            message: res.status().canonical_reason().unwrap_or("error").to_string(),
        });
    }

    let mut stream = res.bytes_stream();
    let mut buffer = String::new();
    let mut current = SseBuilder::default();

    while running.load(Ordering::SeqCst) {
        match stream.next().await {
            Some(Ok(chunk)) => {
                buffer.push_str(&String::from_utf8_lossy(&chunk));

                while let Some(nl) = buffer.find('\n') {
                    let line = buffer[..nl].trim_end_matches('\r').to_string();
                    buffer = buffer[nl + 1..].to_string();

                    if line.is_empty() {
                        if let Some(evt) = current.build() {
                            on_event(evt);
                        }
                        current = SseBuilder::default();
                        continue;
                    }

                    if line.starts_with(':') {
                        continue;
                    }

                    if let Some(colon) = line.find(':') {
                        let field = line[..colon].trim();
                        let mut value = &line[colon + 1..];
                        if value.starts_with(' ') {
                            value = &value[1..];
                        }
                        match field {
                            "event" => current.event = Some(value.to_string()),
                            "data" => match &mut current.data {
                                Some(existing) => {
                                    existing.push('\n');
                                    existing.push_str(value);
                                }
                                None => current.data = Some(value.to_string()),
                            },
                            "id" => current.id = Some(value.to_string()),
                            _ => {}
                        }
                    }
                }
            }
            Some(Err(e)) => return Err(SignalRpcError::Http(e)),
            None => break,
        }
    }

    if let Some(evt) = current.build() {
        on_event(evt);
    }

    Ok(())
}

#[derive(Default)]
struct SseBuilder {
    event: Option<String>,
    data: Option<String>,
    id: Option<String>,
}

impl SseBuilder {
    fn build(&self) -> Option<SignalSseEvent> {
        if self.event.is_none() && self.data.is_none() && self.id.is_none() {
            return None;
        }
        Some(SignalSseEvent {
            event: self.event.clone(),
            data: self.data.clone(),
            id: self.id.clone(),
        })
    }
}

/// Configuration for creating an SSE event stream.
#[derive(Clone)]
pub struct SignalEventStreamConfig {
    pub base_url: String,
    pub account: Option<String>,
    pub on_event: Arc<dyn Fn(SignalSseEvent) + Send + Sync>,
    pub on_error: Option<Arc<dyn Fn(SignalRpcError) + Send + Sync>>,
    pub on_connect: Option<Arc<dyn Fn() + Send + Sync>>,
    pub on_disconnect: Option<Arc<dyn Fn() + Send + Sync>>,
    pub reconnect_delay_ms: u64,
    pub max_reconnect_delay_ms: u64,
}

/// SSE event stream with automatic reconnection and exponential backoff.
pub struct SignalEventStream {
    config: SignalEventStreamConfig,
    running: Arc<AtomicBool>,
    handle: Option<JoinHandle<()>>,
}

impl SignalEventStream {
    /// Create a new event stream (not yet started).
    pub fn new(config: SignalEventStreamConfig) -> Self {
        Self {
            config,
            running: Arc::new(AtomicBool::new(false)),
            handle: None,
        }
    }

    /// Start the event stream (idempotent).
    pub fn start(&mut self) {
        if self.running.load(Ordering::SeqCst) {
            return;
        }
        self.running.store(true, Ordering::SeqCst);

        let running = self.running.clone();
        let config = self.config.clone();

        self.handle = Some(tokio::spawn(async move {
            let client = Client::new();
            let mut delay = config.reconnect_delay_ms;

            while running.load(Ordering::SeqCst) {
                if let Some(ref on_connect) = config.on_connect {
                    on_connect();
                }
                delay = config.reconnect_delay_ms;

                let result = stream_signal_events(
                    &client,
                    &config.base_url,
                    config.account.as_deref(),
                    &running,
                    &*config.on_event,
                )
                .await;

                if let Err(e) = result {
                    if let Some(ref on_error) = config.on_error {
                        on_error(e);
                    }
                }

                if let Some(ref on_disconnect) = config.on_disconnect {
                    on_disconnect();
                }

                if running.load(Ordering::SeqCst) {
                    tokio::time::sleep(Duration::from_millis(delay)).await;
                    delay = std::cmp::min(delay * 2, config.max_reconnect_delay_ms);
                }
            }
        }));
    }

    /// Stop the event stream.
    pub fn stop(&mut self) {
        self.running.store(false, Ordering::SeqCst);
        if let Some(handle) = self.handle.take() {
            handle.abort();
        }
    }

    /// Check if the stream is currently running.
    pub fn is_running(&self) -> bool {
        self.running.load(Ordering::SeqCst)
    }
}

/// Create an SSE event stream with reconnection logic.
pub fn create_signal_event_stream(config: SignalEventStreamConfig) -> SignalEventStream {
    SignalEventStream::new(config)
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    // -- normalize_base_url --

    #[test]
    fn test_empty_url_errors() {
        assert!(normalize_base_url("").is_err());
    }

    #[test]
    fn test_whitespace_url_errors() {
        assert!(normalize_base_url("   ").is_err());
    }

    #[test]
    fn test_preserves_http() {
        assert_eq!(
            normalize_base_url("http://localhost:8080").unwrap(),
            "http://localhost:8080"
        );
    }

    #[test]
    fn test_preserves_https() {
        assert_eq!(
            normalize_base_url("https://signal.example.com").unwrap(),
            "https://signal.example.com"
        );
    }

    #[test]
    fn test_adds_http_scheme() {
        assert_eq!(
            normalize_base_url("localhost:8080").unwrap(),
            "http://localhost:8080"
        );
    }

    #[test]
    fn test_removes_trailing_slashes() {
        assert_eq!(
            normalize_base_url("http://localhost:8080/").unwrap(),
            "http://localhost:8080"
        );
        assert_eq!(
            normalize_base_url("http://localhost:8080///").unwrap(),
            "http://localhost:8080"
        );
    }

    #[test]
    fn test_trims_whitespace() {
        assert_eq!(
            normalize_base_url("  http://localhost:8080  ").unwrap(),
            "http://localhost:8080"
        );
    }

    #[test]
    fn test_case_insensitive_protocol() {
        assert_eq!(
            normalize_base_url("HTTP://localhost:8080").unwrap(),
            "HTTP://localhost:8080"
        );
        assert_eq!(
            normalize_base_url("HTTPS://localhost:8080").unwrap(),
            "HTTPS://localhost:8080"
        );
    }

    // -- parse_signal_event_data --

    #[test]
    fn test_parse_none() {
        assert!(parse_signal_event_data(None).is_none());
    }

    #[test]
    fn test_parse_empty() {
        assert!(parse_signal_event_data(Some("")).is_none());
    }

    #[test]
    fn test_parse_valid_json() {
        let result = parse_signal_event_data(Some(r#"{"type":"message","text":"Hello"}"#));
        let v = result.unwrap();
        assert_eq!(v["type"], "message");
        assert_eq!(v["text"], "Hello");
    }

    #[test]
    fn test_parse_invalid_json() {
        assert!(parse_signal_event_data(Some("not json")).is_none());
        assert!(parse_signal_event_data(Some("{invalid}")).is_none());
    }

    #[test]
    fn test_parse_array() {
        let result = parse_signal_event_data(Some("[1,2,3]"));
        assert_eq!(result.unwrap(), json!([1, 2, 3]));
    }

    #[test]
    fn test_parse_nested() {
        let result = parse_signal_event_data(Some(r#"{"outer":{"inner":{"value":42}}}"#));
        assert_eq!(result.unwrap()["outer"]["inner"]["value"], 42);
    }

    #[test]
    fn test_parse_unicode() {
        let result = parse_signal_event_data(Some(r#"{"text":"Hello \ud83d\udc4b"}"#));
        assert!(result.is_some());
    }

    #[test]
    fn test_parse_large_number() {
        let result = parse_signal_event_data(Some(r#"{"timestamp":1704067200000}"#));
        assert_eq!(result.unwrap()["timestamp"], 1704067200000_i64);
    }

    // -- SignalEventStream interface --

    #[test]
    fn test_stream_not_running_initially() {
        let config = SignalEventStreamConfig {
            base_url: "http://localhost:8080".to_string(),
            account: None,
            on_event: Arc::new(|_| {}),
            on_error: None,
            on_connect: None,
            on_disconnect: None,
            reconnect_delay_ms: 1000,
            max_reconnect_delay_ms: 30000,
        };
        let stream = create_signal_event_stream(config);
        assert!(!stream.is_running());
    }

    #[tokio::test]
    async fn test_stream_running_after_start() {
        let config = SignalEventStreamConfig {
            base_url: "http://localhost:9999".to_string(),
            account: None,
            on_event: Arc::new(|_| {}),
            on_error: None,
            on_connect: None,
            on_disconnect: None,
            reconnect_delay_ms: 1000,
            max_reconnect_delay_ms: 30000,
        };
        let mut stream = create_signal_event_stream(config);
        stream.start();
        assert!(stream.is_running());
        stream.stop();
        assert!(!stream.is_running());
    }

    #[tokio::test]
    async fn test_stream_start_idempotent() {
        let config = SignalEventStreamConfig {
            base_url: "http://localhost:9999".to_string(),
            account: None,
            on_event: Arc::new(|_| {}),
            on_error: None,
            on_connect: None,
            on_disconnect: None,
            reconnect_delay_ms: 1000,
            max_reconnect_delay_ms: 30000,
        };
        let mut stream = create_signal_event_stream(config);
        stream.start();
        stream.start(); // should be no-op
        assert!(stream.is_running());
        stream.stop();
    }
}
